"""Only disposable office fixtures, no connector or external services."""

import hashlib
import json
import secrets
import socket
from unittest.mock import Mock, patch
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
import test_v12_office_lan as office
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_unified_v12 import requirement
from test_unified_v12 import store as store_fixture
from test_unified_v12 import v2 as v2_fixture

from jobmitra.core import quick_pilot as pilot
from jobmitra.main import create_app
from jobmitra.modules.ats_v2 import unified, workspace_store
from jobmitra.modules.ats_v2.database import transaction

store = store_fixture
v2 = v2_fixture
office_settings = office.office_settings
ORIGIN = "https://synthetic-pilot.trycloudflare.com"
EMAIL = "employee@example.test"
UI = {"Origin": ORIGIN, "X-Jobmitra-UI": "1"}


@pytest.fixture
def config(office_settings, store):
    staff = uuid4()
    workspace_store.apply_sqlite(store[0])
    with transaction(store[0]) as conn:
        conn.execute(
            text("INSERT INTO staff_members(id,display_name) VALUES(:id,'Example')"),
            {"id": staff.hex},
        )
    return office_settings.model_copy(
        update=dict(
            quick_pilot_enabled=True, quick_pilot_staff_id=str(staff), quick_pilot_email=EMAIL
        )
    )


def test_invalid_pilot_config(config):
    for changes in (
        dict(remote_access_enabled=True),
        dict(quick_pilot_email="*@example.test"),
        dict(quick_pilot_staff_id=""),
        dict(office_lan_enabled=False),
        dict(remote_access_port=8000),
    ):
        with pytest.raises((ValueError, RuntimeError)):
            pilot.Pilot(Mock(), config.model_copy(update=changes))


def test_pilot_lease_and_host():
    issued = 134000000000000000
    data = dict(
        origin=ORIGIN, email=EMAIL, salt=secrets.token_hex(16), verifier=secrets.token_hex(32)
    )
    with patch.object(pilot, "WindowsStore") as store, patch.object(pilot, "time") as clock:
        api = store.return_value.api
        info = api.info.return_value
        info.write_high, info.write_low = divmod(issued, 2**32)
        clock.time.return_value = issued / 10_000_000 - 11644473600
        api.read.return_value = json.dumps(data).encode()
        assert pilot.Lease.load(EMAIL).origin == ORIGIN
        with pytest.raises(ValueError):
            pilot.Lease.load("different@example.test")
        api.read.return_value = json.dumps({**data, "origin": ORIGIN + ".example.org"}).encode()
        with pytest.raises(ValueError):
            pilot.Lease.load(EMAIL)
        api.read.return_value = json.dumps(data).encode()
        clock.time.return_value += 21
        with pytest.raises(ValueError):
            pilot.Lease.load(EMAIL)


@pytest.mark.parametrize("size", [7, 8, 23, 24, 128, 129])
def test_pilot_passphrase_bounds(config, tmp_path, monkeypatch, size):
    secret = "x" * size
    salt = secrets.token_bytes(16)
    lease = pilot.Lease(ORIGIN, salt, hashlib.pbkdf2_hmac("sha256", secret.encode(), salt, 600000))
    monkeypatch.setattr(pilot, "ROOT", tmp_path)
    ingress = pilot.Pilot(Mock(), config)

    async def loopback(scope, receive, send):
        await ingress(dict(scope, server=("127.0.0.1", 8010)), receive, send)

    with (
        patch.object(pilot.Lease, "load", return_value=lease),
        patch.object(ingress, "active", return_value=True),
    ):
        client = TestClient(loopback, base_url=ORIGIN, client=("127.0.0.1", 50000))
        response = client.post("/_pilot/login", json={"email": EMAIL, "secret": secret}, headers=UI)
        client.close()
    assert response.status_code == (200 if 8 <= size <= 128 else 422)


def test_office_and_quick_pilot(config, store, monkeypatch, tmp_path):
    secret = secrets.token_urlsafe(32)
    salt = secrets.token_bytes(16)
    lease = pilot.Lease(ORIGIN, salt, hashlib.pbkdf2_hmac("sha256", secret.encode(), salt, 600000))
    monkeypatch.setattr(pilot, "ROOT", tmp_path)
    app = create_app(config)
    auth = dict(email=EMAIL, secret=secret)
    login = "/_pilot/login"
    access = "/api/v12/access"
    with (
        patch("jobmitra.main.build_engine", return_value=Mock()),
        patch.object(pilot.Lease, "load", return_value=lease) as control,
        TestClient(
            app, base_url=office.BASE, client=(urlsplit(office.BASE).hostname, 50000)
        ) as lan,
        httpx.Client(
            base_url="http://127.0.0.1:8010", headers={"Host": ORIGIN[8:], **UI}, trust_env=False
        ) as remote,
    ):
        assert lan.get(access).json()["office_lan"]
        assert lan.get(access, headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 403
        assert remote.get("/_pilot/login").status_code == 200
        assert remote.get("/").status_code == 200 and "Employee sign in" in remote.get("/").text
        for path in (
            access,
            "/api/v12/companies",
            "/api/v12/intake",
            "/static/ats-v2/approved-api.mjs",
        ):
            assert (
                remote.get(
                    path,
                    headers={
                        "Cf-Access-Authenticated-User-Email": EMAIL,
                        "X-Forwarded-For": "127.0.0.1",
                    },
                ).status_code
                == 401
            )
        assert (
            remote.post(login, json=auth, headers={"Origin": "https://other.example"}).status_code
            == 403
        )
        assert (
            remote.post(login, json=auth, headers={"Host": "other.trycloudflare.com"}).status_code
            == 403
        )
        assert remote.post(login, json=auth, headers={"X-Jobmitra-UI": "0"}).status_code == 403
        assert remote.post(login, json={**auth, "email": "other@example.test"}).status_code == 403
        assert (
            remote.post(login, json={**auth, "secret": "wrong-but-long-enough"}).status_code == 403
        )

        def signin():
            response = remote.post(login, json=auth)
            assert response.status_code == 200
            attr = response.headers["set-cookie"].lower()
            assert all(k in attr for k in ("secure", "httponly", "samesite=strict", "path=/"))
            # The test transport is loopback HTTP. A browser sends this over public HTTPS.
            remote.headers["Cookie"] = pilot.COOKIE + "=" + response.cookies[pilot.COOKIE]

        signin()
        assert remote.get(access).json() == dict(
            editing=True, role="OPERATOR_TOKEN", remote_employee=True, actor_name=EMAIL
        )
        assert remote.get("/workspace-v12/jobs").status_code == 200
        assert remote.post(access, json={"token": "unused"}).status_code == 403
        assert remote.get("/api/v12/companies").status_code == 200
        body = {
            "idempotency_key": str(uuid4()),
            "company_name": "Pilot Fixture",
            "actor_name": EMAIL,
        }
        assert remote.post("/api/v12/companies", json=body).status_code == 201
        jid, lid = requirement(store)
        outcome = f"/api/v12/approved/jobs/{jid}/candidates/{lid}/outcome"
        key = str(uuid4())
        response = remote.post(
            outcome,
            json=dict(
                action="REACTIVATE",
                reason="Synthetic check",
                actor_name=EMAIL,
                idempotency_key=key,
                effective_on=str(unified.office_today()),
            ),
            headers={"Idempotency-Key": key},
        )
        assert response.status_code == 403
        config.gmail_enabled = True
        config.gmail_deployment = "windows_office"
        with (
            patch("jobmitra.modules.email_studio.gmail_service.validate_configuration"),
            patch(
                "jobmitra.modules.email_studio.gmail_service.connection_status",
                return_value={"enabled": True},
            ),
        ):
            assert remote.get("/api/v12/gmail/status").json()["enabled"]
        assert remote.delete(access).status_code == 200
        assert remote.get(access).status_code == 401
        signin()
        with patch.object(pilot, "time", wraps=pilot.time) as clock:
            clock.monotonic.return_value = 10**12
            assert remote.get(access).status_code == 401
        signin()
        with transaction(store[0]) as conn:
            conn.execute(text("UPDATE staff_members SET is_active=0"))
        assert remote.get(access).status_code == 403
        with transaction(store[0]) as conn:
            conn.execute(text("UPDATE staff_members SET is_active=1"))
        assert remote.get(access).status_code == 401
        signin()
        control.side_effect = ValueError
        assert remote.get(access).status_code == 403
        control.side_effect = None
        assert remote.get(access).status_code == 401
        assert lan.get("/health/live").status_code == 200
        audit = (tmp_path / "audit.jsonl").read_text()
        assert secret not in audit and remote.headers["Cookie"] not in audit
        events = [json.loads(line) for line in audit.splitlines()]
        assert any(e["action"] == "POST /api/v12/companies" and e["status"] == 201 for e in events)
        assert all(e["staff_id"] == config.quick_pilot_staff_id for e in events)
    with socket.socket() as probe:
        assert probe.connect_ex(("127.0.0.1", 8010)) != 0
