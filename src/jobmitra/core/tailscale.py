"""Private Windows Serve ingress. Require both the proxy and a Jobmitra session."""

import asyncio
import ctypes as c
import json
import re
import socket
import struct
from pathlib import Path

from jobmitra.modules.ats_v2.proposal_windows import SYSTEM, Win32, WindowsStore

from .quick_pilot import EmployeeSession, Lease, reply
from .remote_access import check_boundary

ROOT = Path("C:/Program Files/JobmitraTailscale")
LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
DAEMON = r"C:\Program Files\Tailscale\tailscaled.exe"


def connection_owner(port):
    # Match the established client half of this exact IPv4 loopback connection.
    # MIB_TCPTABLE_OWNER_PID starts with a DWORD count, followed by six-DWORD rows.
    table = c.WinDLL("iphlpapi").GetExtendedTcpTable
    size = c.c_uint32()
    for _ in range(3):
        buf = c.create_string_buffer(size.value) if size.value else None
        result = table(buf, c.byref(size), False, socket.AF_INET, 5, 0)  # TCP_TABLE_OWNER_PID_ALL
        if result == 122:  # ERROR_INSUFFICIENT_BUFFER
            continue
        if result or not buf:
            break
        count = struct.unpack_from("<I", buf)[0]
        rows = struct.iter_unpack("<I4sH2x4sH2xI", buf.raw[4 : 4 + 24 * count])
        local = socket.inet_aton("127.0.0.1")
        (pid,) = [
            pid
            for state, src, sport, dst, dport, pid in rows
            if state == 5
            and src == dst == local
            and socket.ntohs(sport) == port
            and socket.ntohs(dport) == 8010
        ]
        return pid
    raise OSError("Cannot verify Serve connection")


def require_serve(port):
    # A local program can forge the entire HTTP request. Check image and SYSTEM SID
    # on the same process handle. Any missing Windows API or ambiguous row denies.
    api = Win32()
    api.bind(api.k, "OpenProcess", [c.c_uint32, c.c_int, c.c_uint32], c.c_void_p)
    api.bind(
        api.k,
        "QueryFullProcessImageNameW",
        [c.c_void_p, c.c_uint32, c.c_wchar_p, c.c_void_p],
        c.c_int,
    )
    process = api.k.OpenProcess(0x1000, False, connection_owner(port))
    api.check(process)
    try:
        path = c.create_unicode_buffer(512)
        size = c.c_uint32(len(path))
        api.check(api.k.QueryFullProcessImageNameW(process, 0, path, c.byref(size)))
        if path.value.casefold() != DAEMON.casefold():
            raise ValueError
        token = c.c_void_p()
        api.check(api.a.OpenProcessToken(process, 8, c.byref(token)))
        try:
            user = c.create_string_buffer(256)
            api.check(api.a.GetTokenInformation(token, 1, user, len(user), c.byref(size)))
            if api.sid(c.c_void_p.from_buffer(user)) != SYSTEM:
                raise ValueError
        finally:
            api.k.CloseHandle(token)
    finally:
        api.k.CloseHandle(process)


class ServeEmployee(EmployeeSession):
    def __init__(self, app, cfg, mapping):
        self.login_name, email, staff = mapping.split("|")
        super().__init__(app, cfg, email, staff)
        self.origin = cfg.tailscale_origin
        self.mapping = f"{self.login_name}|{self.email}|{self.staff}"
        if self.mapping != mapping or not re.fullmatch(
            r"[a-z0-9][a-z0-9._+-]*@[a-z0-9.-]+\.[a-z]{2,}", self.login_name
        ):
            raise ValueError

    def audit_root(self):
        return ROOT

    def load_lease(self):
        name = self.staff + ".json"
        raw = WindowsStore(key_validator=lambda _: name).read(ROOT, name, 2049)
        if len(raw) > 2048:
            raise ValueError
        data = json.loads(raw)
        if data["mapping"] != self.mapping:
            raise ValueError
        return Lease.from_data(self.origin, data)


class TailscaleIngress:
    def __init__(self, app, cfg):
        self.origin = cfg.tailscale_origin
        if (
            not cfg.tailscale_enabled
            or cfg.quick_pilot_enabled
            or cfg.remote_access_enabled
            or not re.fullmatch(rf"https://{LABEL}\.{LABEL}\.ts\.net", self.origin)
        ):
            raise ValueError
        self.employees = {}
        for mapping in cfg.tailscale_employees.split(","):
            employee = ServeEmployee(app, cfg, mapping)
            if employee.login_name in self.employees or any(
                item.email == employee.email or item.staff == employee.staff
                for item in self.employees.values()
            ):
                raise ValueError
            self.employees[employee.login_name] = employee

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        if scope["type"] != "http":
            return
        try:
            values = check_boundary(scope, 8010, self.origin)
            if (
                scope["server"] != ("127.0.0.1", 8010)
                or scope["client"][0] != "127.0.0.1"
                or values(b"x-forwarded-proto") != ["https"]
                or values(b"x-forwarded-host") != values(b"host")
                or values(b"tailscale-funnel-request")
                or any(k.lower().startswith(b"cf-access-") for k, _ in scope["headers"])
            ):
                raise ValueError
            (login,) = values(b"tailscale-user-login")
            if not login.isascii():
                raise ValueError
            employee = self.employees[login.lower()]
            await asyncio.to_thread(require_serve, scope["client"][1])
        except Exception:
            return await reply(403, "Private employee access required.")(scope, receive, send)
        await employee(scope, receive, send)
