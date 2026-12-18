"""One approved employee and one revocable session. No JWT or LAN impersonation."""

import asyncio
import hashlib
import hmac
import json
import re
import secrets
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import text
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse

from jobmitra.modules.ats_v2.database import begin_read
from jobmitra.modules.ats_v2.proposal_windows import WindowsStore

from .remote_access import _PILOT, check_boundary, forward

ROOT = Path("C:/Program Files/JobmitraQuickPilot")
COOKIE = "__Host-jobmitra-pilot"
HOST = re.compile(r"https://[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.trycloudflare\.com")
HEADERS = {
    "Cache-Control": "private, no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
}


@dataclass(frozen=True, repr=False)
class Lease:
    origin: str
    salt: bytes
    verifier: bytes

    @classmethod
    def load(cls, email):
        store = WindowsStore(key_validator=lambda _: "active.json")
        with store.document(ROOT, "active.json") as handle:
            info = store.api.info(handle)
            written = ((info.write_high << 32) | info.write_low) / 10_000_000 - 11644473600
            if not -2 <= time.time() - written <= 20:
                raise ValueError
            raw = store.api.read(handle, 2049)
            if len(raw) > 2048:
                raise ValueError
            data = json.loads(raw)
        if data["email"] != email or not HOST.fullmatch(data["origin"]):
            raise ValueError
        return cls.from_data(data["origin"], data)

    @classmethod
    def from_data(cls, origin, data):
        salt = bytes.fromhex(data["salt"])
        verifier = bytes.fromhex(data["verifier"])
        if len(salt) != 16 or len(verifier) != 32:
            raise ValueError
        return cls(origin, salt, verifier)

    def valid(self, secret):
        digest = hashlib.pbkdf2_hmac("sha256", secret.encode(), self.salt, 600000)
        return hmac.compare_digest(self.verifier, digest)


def reply(status, detail):
    return JSONResponse({"detail": detail}, status_code=status, headers=HEADERS)


def sign_in():
    nonce = secrets.token_urlsafe(24)
    html = Path(__file__).parents[1] / "templates/v12/pilot-login.html"
    return HTMLResponse(
        html.read_text(encoding="utf8").replace("{{nonce}}", nonce),
        headers={
            **HEADERS,
            "Content-Security-Policy": f"default-src 'none'; script-src 'nonce-{nonce}'; "
            f"style-src 'nonce-{nonce}'; connect-src 'self'; frame-ancestors 'none'; "
            "form-action 'none'; base-uri 'none'",
        },
    )


class EmployeeSession:
    def __init__(self, app, cfg, email, staff):
        self.app = app
        self.email = email.strip().lower()
        self.staff = str(UUID(staff))
        if not (
            cfg.ats_v2_enabled
            and cfg.unified_v12_enabled
            and cfg.office_lan_enabled
            and not cfg.unified_v12_local_direct_editing
            and not cfg.remote_access_enabled
            and cfg.remote_access_port == 8010
            and len(self.email) <= 120
            and re.fullmatch(r"[a-z0-9][a-z0-9._+-]*@[a-z0-9.-]+\.[a-z]{2,}", self.email)
        ):
            raise RuntimeError("Invalid employee pilot configuration")
        self.session = None
        self.attempts = deque()
        self.lock = asyncio.Lock()

    def load_lease(self):
        raise NotImplementedError

    def audit_root(self):
        raise NotImplementedError

    def active(self):
        with self.app.state.ats_v2_engine.connect() as conn:
            begin_read(conn)
            return bool(
                conn.scalar(
                    text("""SELECT 1 FROM v_employee_directory
                        WHERE id=:id AND is_active
                          AND (coalesce(trim(email),'')='' OR lower(trim(email))=:email)
                          AND NOT EXISTS (
                              SELECT 1 FROM v_employee_directory
                              WHERE id<>:id AND lower(trim(email))=:email)"""),
                    {"id": self.staff, "email": self.email},
                )
            )

    def audit(self, operation, status):
        # Route templates only. Never log request targets, query strings, headers or bodies.
        event = dict(
            at=datetime.now(UTC).isoformat(), staff_id=self.staff, action=operation, status=status
        )
        with (self.audit_root() / "audit.jsonl").open("a", encoding="utf8") as stream:
            stream.write(json.dumps(event) + "\n")

    async def login(self, request, lease):
        now = time.monotonic()
        while self.attempts and now - self.attempts[0] > 300:
            self.attempts.popleft()
        if self.lock.locked() or len(self.attempts) >= 5:
            return reply(429, "Wait before trying again.")
        self.attempts.append(now)
        async with self.lock:
            async with asyncio.timeout(10):
                raw = bytearray()
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > 1024:
                        return reply(413, "Invalid request.")
                    raw.extend(chunk)
                form = json.loads(raw)
            secret = form.get("secret") if isinstance(form, dict) else None
            # Match SecureString.Length and HTML minlength/maxlength (UTF-16 units).
            if not isinstance(secret, str) or not 8 <= len(secret.encode("utf-16-le")) // 2 <= 128:
                self.audit("login", 422)
                return reply(422, "Use a Jobmitra passphrase of 8–128 characters.")
            if (
                form["email"].strip().lower() != self.email
                or not await asyncio.to_thread(lease.valid, secret)
                or not await asyncio.to_thread(self.active)
                or lease != await asyncio.to_thread(self.load_lease)
            ):
                self.audit("login", 403)
                return reply(403, "Employee sign-in failed.")
            self.audit("login", 200)
            self.attempts.clear()
            token = secrets.token_urlsafe(32)
            self.session = (lease, token, now + 8 * 3600, now + 1800)
            response = reply(200, "Signed in.")
            response.set_cookie(
                COOKIE, token, max_age=8 * 3600, secure=True, httponly=True, samesite="strict"
            )
            return response

    async def dispatch(self, scope, receive):
        if scope.get("server") != ("127.0.0.1", 8010) or scope["client"][0] != "127.0.0.1":
            raise ValueError
        try:
            lease = await asyncio.to_thread(self.load_lease)
        except Exception:
            self.session = None
            raise
        if self.session and self.session[0] != lease:
            self.session = None
        values = check_boundary(scope, 8010, lease.origin)
        path, method = scope["path"], scope["method"]
        request = Request(scope, receive)
        if method not in {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}:
            return reply(405, "Unsupported method.")
        if path == "/_pilot/login" and method == "POST":
            return await self.login(request, lease)
        if method == "GET" and path == "/_pilot/login":
            if not await asyncio.to_thread(self.active):
                return reply(403, "Employee access unavailable.")
            return sign_in()
        now = time.monotonic()
        session = self.session
        if not (
            session
            and session[0] == lease
            and now < min(session[2:])
            and len(values(b"cookie")) == 1
            and hmac.compare_digest(request.cookies.get(COOKIE, ""), session[1])
        ):
            if method == "GET" and (path == "/" or path.startswith("/workspace-v12")):
                return sign_in()
            return reply(401, "Sign in to Jobmitra.")
        if path.rstrip("/") == "/api/v12/access" and method != "GET":
            if method != "DELETE":
                return reply(403, "Role changes are unavailable.")
            self.session = None
            self.audit("logout", 200)
            response = reply(200, "Signed out.")
            response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict")
            return response
        if not await asyncio.to_thread(self.active):
            self.session = None
            return reply(403, "Employee access unavailable.")
        if not self.session or self.session[1] != session[1]:
            return reply(403, "Employee access unavailable.")
        self.session = (*session[:3], time.monotonic() + 1800)
        if method not in {"GET", "HEAD", "OPTIONS"}:
            self.audit(method, "requested")
        return None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            return await send({"type": "websocket.close", "code": 1008})
        if scope["type"] != "http":
            return
        try:
            response = await self.dispatch(scope, receive)
        except Exception:
            response = reply(403, "Remote employee access unavailable.")
        if response is not None:
            return await response(scope, receive, send)
        await forward(self.app, scope, receive, send, self.email, _PILOT, self.audit)


class Pilot(EmployeeSession):
    def __init__(self, app, cfg):
        if not cfg.quick_pilot_enabled or cfg.tailscale_enabled:
            raise RuntimeError("Quick Pilot unavailable")
        super().__init__(app, cfg, cfg.quick_pilot_email, cfg.quick_pilot_staff_id)

    def load_lease(self):
        return Lease.load(self.email)

    def audit_root(self):
        return ROOT
