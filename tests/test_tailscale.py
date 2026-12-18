"""Disposable LAN/employee tests. No real Tailscale, credentials or production data."""

import hashlib
import json
import secrets
import socket
import struct
from unittest.mock import Mock, patch
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
import test_quick_pilot as quick
from fastapi.testclient import TestClient

from jobmitra.core import quick_pilot, tailscale
from jobmitra.main import create_app

config = quick.config
office_settings = quick.office_settings
store = quick.store
v2 = quick.v2
HOST = "hr.synthetic.ts.net"
ORIGIN = "https://" + HOST
LOGIN = "/_pilot/login"
ACCESS = "/api/v12/access"
IDENTITY = "shared@example.test"
HEADERS = {
    "Host": HOST,
    "Origin": ORIGIN,
    "X-Jobmitra-UI": "1",
    "X-Forwarded-Host": HOST,
    "X-Forwarded-Proto": "https",
    "Tailscale-User-Login": IDENTITY,
}


@pytest.fixture
def enabled(config):
    return config.model_copy(
        update=dict(
            quick_pilot_enabled=False,
            tailscale_enabled=True,
            tailscale_origin=ORIGIN,
            tailscale_employees=f"{IDENTITY}|{quick.EMAIL}|{config.quick_pilot_staff_id}",
        )
    )


def lan(app):
    return TestClient(
        app, base_url=quick.office.BASE, client=(urlsplit(quick.office.BASE).hostname, 50000)
    )


def test_defaults_and_invalid_mapping(office_settings, enabled):
    assert not office_settings.tailscale_enabled
    mapping = enabled.tailscale_employees
    for update in (
        dict(tailscale_enabled=False),
        dict(quick_pilot_enabled=True),
        dict(remote_access_enabled=True),
        dict(remote_access_port=8000),
        dict(tailscale_origin=ORIGIN + ".example"),
        dict(tailscale_origin=""),
        dict(tailscale_employees=""),
        dict(tailscale_employees=mapping + "," + mapping),
        dict(
            tailscale_employees=mapping
            + ",someone@example.test|other@example.test|"
            + enabled.quick_pilot_staff_id
        ),
    ):
        with pytest.raises((ValueError, RuntimeError)):
            tailscale.TailscaleIngress(Mock(), enabled.model_copy(update=update))
    for cfg in (office_settings, enabled.model_copy(update=dict(quick_pilot_enabled=True))):
        with (
            patch("jobmitra.main.build_engine", return_value=Mock()),
            lan(create_app(cfg)) as client,
        ):
            assert client.get(ACCESS).json()["office_lan"]
            with socket.socket() as probe:
                assert probe.connect_ex(("127.0.0.1", 8010)) != 0


def test_serve_and_office(enabled, tmp_path, monkeypatch):
    secret = secrets.token_urlsafe(20)
    salt = secrets.token_bytes(16)
    payload = dict(email=quick.EMAIL, secret=secret)
    record = json.dumps(
        dict(
            mapping=enabled.tailscale_employees,
            salt=salt.hex(),
            verifier=hashlib.pbkdf2_hmac("sha256", secret.encode(), salt, 600000).hex(),
        )
    ).encode()
    second = f"second@example.test|second@example.test|{uuid4()}"
    enabled.tailscale_employees += "," + second
    monkeypatch.setattr(tailscale, "ROOT", tmp_path)
    app = create_app(enabled)
    with (
        patch("jobmitra.main.build_engine", return_value=Mock()),
        patch.object(tailscale, "WindowsStore") as vault,
        patch.object(tailscale, "require_serve", side_effect=OSError) as peer,
        patch.object(quick_pilot, "time") as clock,
        lan(app) as local,
        httpx.Client(base_url="http://127.0.0.1:8010", headers=HEADERS, trust_env=False) as remote,
    ):
        clock.monotonic.return_value = 1
        vault.return_value.read.return_value = record
        assert local.get(ACCESS).json()["office_lan"]
        assert local.get(ACCESS, headers={"Host": "100.90.102.20:18000"}).status_code == 403
        assert local.get(ACCESS, headers=HEADERS).status_code == 403
        assert remote.post(LOGIN, json=payload).status_code == 403
        vault.assert_not_called()
        peer.side_effect = None
        assert remote.get(ACCESS).status_code == 401
        assert remote.get("/").status_code == 200
        for bad in (
            {"Tailscale-User-Login": "unknown@example.test"},
            {"Tailscale-Funnel-Request": "?1"},
            {"Origin": "https://another.example"},
            {"Host": "localhost:8010"},
            {"Cf-Access-Authenticated-User-Email": quick.EMAIL},
            {"X-Jobmitra-UI": "0"},
            {"X-Forwarded-Proto": "http"},
            {"X-Forwarded-Host": "other.example"},
            [("Tailscale-User-Login", IDENTITY)] * 2,
        ):
            assert remote.post(LOGIN, json=payload, headers=bad).status_code == 403
        assert remote.post(LOGIN, json=dict(payload, secret="wrong-secret")).status_code == 403

        def signin():
            response = remote.post(LOGIN, json=payload)
            assert response.status_code == 200
            assert all(
                part in response.headers["set-cookie"].lower()
                for part in ("secure", "httponly", "samesite=strict", "path=/")
            )
            remote.headers["Cookie"] = (
                quick_pilot.COOKIE + "=" + response.cookies[quick_pilot.COOKIE]
            )

        signin()
        assert remote.get(ACCESS).json() == dict(
            editing=True, role="OPERATOR_TOKEN", remote_employee=True, actor_name=quick.EMAIL
        )
        assert remote.get("/workspace-v12/jobs").status_code == 200
        assert remote.post(ACCESS, json={}).status_code == 403
        assert (
            remote.get(ACCESS, headers={"Tailscale-User-Login": "second@example.test"}).status_code
            == 403
        )
        peer.side_effect = OSError
        assert remote.get(ACCESS).status_code == 403
        peer.side_effect = None
        assert remote.delete(ACCESS).status_code == 200
        assert remote.get(ACCESS).status_code == 401
        signin()
        clock.monotonic.return_value += 1801
        assert remote.get(ACCESS).status_code == 401
        signin()
        for _ in range(16):
            clock.monotonic.return_value += 1700
            assert remote.get(ACCESS).status_code == 200
        clock.monotonic.return_value += 1600
        assert remote.get(ACCESS).status_code == 401
        signin()
        vault.return_value.read.side_effect = OSError
        assert remote.get(ACCESS).status_code == 403
        vault.return_value.read.side_effect = None
        assert remote.get(ACCESS).status_code == 401
        assert local.get(ACCESS).json()["office_lan"]
        audit = (tmp_path / "audit.jsonl").read_text()
        assert '"logout"' in audit and secret not in audit and enabled.quick_pilot_staff_id in audit


def test_require_exact_client_socket(monkeypatch):
    local = socket.inet_aton("127.0.0.1")

    def row(src, dst, pid):
        return struct.pack("<I4sI4sII", 5, local, socket.htons(src), local, socket.htons(dst), pid)

    entries = [row(8010, 54215, 100), row(54215, 8010, 200), row(54215, 8000, 300)]

    def table(buf, size, *args):
        content = struct.pack("<I", len(entries)) + b"".join(entries)
        if buf is None:
            size._obj.value = len(content)
            return 122
        buf.raw = content
        return 0

    monkeypatch.setattr(
        tailscale.c, "WinDLL", lambda _: Mock(GetExtendedTcpTable=table), raising=False
    )
    assert tailscale.connection_owner(54215) == 200
    with pytest.raises(ValueError):
        tailscale.connection_owner(54321)
    entries.append(row(54215, 8010, 400))
    with pytest.raises(ValueError):
        tailscale.connection_owner(54215)
