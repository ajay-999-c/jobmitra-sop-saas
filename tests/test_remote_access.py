"""Signed synthetic assertions and disposable stores; no Cloudflare/office I/O."""

import asyncio
import base64
import json
import socket
import time
import urllib.error
from contextlib import asynccontextmanager
from unittest.mock import Mock, patch
from uuid import uuid4

import httpx
import pytest
import test_v12_office_lan as office
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from google.auth import crypt, jwt
from pydantic import SecretStr
from test_unified_v12 import OPERATOR, SUPERVISOR, requirement
from test_unified_v12 import store as store_fixture
from test_unified_v12 import v2 as v2_fixture
from test_v12_office_lan import office_settings as office_settings_fixture

from jobmitra.core.remote_access import AccessVerifier, RemoteIngress, RemotePolicy, verified
from jobmitra.main import create_app

store = store_fixture
v2 = v2_fixture
office_settings = office_settings_fixture

ORIGIN = "https://recruitment.example.org"
ISSUER = "https://synthetic-team.cloudflareaccess.com"
EMAIL = "leena.jobmitra@gmail.com"
AUD = "a" * 64


@pytest.fixture(scope="module")
def keys():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    public = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return crypt.RSASigner.from_string(private, key_id="synthetic-key"), public, private


def token(keys, **changes):
    now = int(time.time())
    return jwt.encode(
        keys[0],
        {
            "iss": ISSUER,
            "aud": [AUD],
            "type": "app",
            "sub": "synthetic-subject",
            "iat": now - 5,
            "nbf": now - 5,
            "exp": now + 600,
            "email": EMAIL,
            **changes,
        },
    ).decode()


@pytest.fixture
def remote_settings(office_settings):
    return office_settings.model_copy(
        update={
            "remote_access_enabled": True,
            "remote_access_origin": ORIGIN,
            "remote_access_issuer": ISSUER,
            "remote_access_audience": AUD,
            "remote_access_emails": EMAIL,
            "unified_v12_operator_token": SecretStr(OPERATOR),
            "unified_v12_supervisor_token": SecretStr(SUPERVISOR),
        }
    )


@asynccontextmanager
async def no_listener(app, policy):
    yield


class SyntheticSocket:
    def __init__(self, app, port):
        self.app, self.port = app, port

    async def __call__(self, scope, receive, send):
        await self.app(dict(scope, server=("127.0.0.1", self.port)), receive, send)


@pytest.fixture
def clients(remote_settings, keys):
    policy = RemotePolicy.from_settings(remote_settings)
    verifier = AccessVerifier(policy)
    with (
        patch("jobmitra.main.build_engine", return_value=Mock()),
        patch("jobmitra.core.remote_access.listener", no_listener),
        patch.object(AccessVerifier, "_certificates", return_value={"synthetic-key": keys[1]}),
    ):
        app = create_app(remote_settings)
        with TestClient(app, base_url=office.BASE, client=("192.168.1.25", 50000)) as lan:
            remote = TestClient(
                SyntheticSocket(RemoteIngress(app, policy, verifier), policy.port),
                base_url=ORIGIN,
                client=("127.0.0.1", 50000),
            )
            remote.headers.update(
                {"Cf-Access-Jwt-Assertion": token(keys), "Origin": ORIGIN, "X-Jobmitra-UI": "1"}
            )
            lan.headers.update({"Origin": office.BASE, "X-Jobmitra-UI": "1"})
            yield remote, lan, app
            remote.close()


def test_lan_unchanged_remote_identity_never_grants_office_or_supervisor_role(clients):
    remote, lan, _ = clients
    assert lan.get("/api/v12/access").json()["role"] == "OFFICE_LAN"
    assert remote.get("/api/v12/access").json() == {"editing": False, "role": None}
    assert remote.post("/api/v12/companies", json={}).status_code == 403
    # Even a valid assertion on the ordinary listener is never remote authorization.
    assert (
        lan.get(
            "/api/v12/access",
            headers={
                "Cf-Access-Jwt-Assertion": remote.headers["Cf-Access-Jwt-Assertion"],
                "X-Forwarded-For": "192.168.1.25",
            },
        ).status_code
        == 403
    )
    unlocked = remote.post("/api/v12/access", json={"token": OPERATOR})
    assert unlocked.status_code == 200
    cookie = unlocked.headers["set-cookie"].lower()
    assert "secure" in cookie and "httponly" in cookie and "samesite=strict" in cookie
    assert remote.get("/api/v12/access").json() == {"editing": True, "role": "OPERATOR_TOKEN"}
    assert remote.delete("/api/v12/access").status_code == 200
    assert not remote.get("/api/v12/access").json()["editing"]


@pytest.mark.parametrize("workflow", office.WORKFLOWS, ids=lambda f: f.__name__)
def test_existing_recruitment_document_workflows_preserve_capability_checks(
    clients, store, workflow
):
    remote, _, _ = clients
    assert remote.post("/api/v12/access", json={"token": OPERATOR}).status_code == 200
    import inspect

    fixtures = {"store": store, "client": remote, "complete": remote, "pdf_client": remote}
    workflow(**{key: fixtures[key] for key in inspect.signature(workflow).parameters})


def test_pages_api_static_and_https_redirects_share_identity_boundary(clients, store):
    remote, _, _ = clients
    for path in [
        "/",
        "/workspace-v12/companies",
        "/workspace-v12/candidates",
        "/workspace-v12/jobs",
        "/email",
        "/static/ats-v2/approved.mjs",
        "/api/ats-v2/candidates",
        "/api/v12/companies",
        "/health/live",
    ]:
        response = remote.get(path)
        assert response.status_code == 200, (path, response.text[:200])
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["referrer-policy"] == "no-referrer"
    redirect = remote.get("/api/ats-v2/candidates/", follow_redirects=False)
    assert redirect.status_code == 307
    assert redirect.headers["location"].startswith(ORIGIN + "/")
    remote.headers.pop("Cf-Access-Jwt-Assertion")
    assert remote.get("/static/ats-v2/approved.mjs").status_code == 403
    assert remote.get("/health/live").status_code == 403


@pytest.mark.parametrize(
    "changes",
    [
        {"email": "unauthorized@example.org"},
        {"iss": "https://evil.example"},
        {"aud": ["b" * 64]},
        {"exp": 1},
        {"iat": 9999999999},
        {"nbf": 9999999999},
        {"type": "service"},
        {"sub": ""},
        {"email": None},
        {"aud": AUD},
        {"nbf": None},
    ],
)
def test_invalid_signed_identity_fails_closed(clients, keys, changes):
    remote, _, _ = clients
    response = remote.get(
        "/health/live", headers={"Cf-Access-Jwt-Assertion": token(keys, **changes)}
    )
    assert response.status_code == 403
    assert "synthetic" not in response.text and "@" not in response.text


@pytest.mark.parametrize(
    "headers",
    [
        {"Cf-Access-Jwt-Assertion": "not-a-jwt", "Cf-Access-Authenticated-User-Email": EMAIL},
        {"Host": "evil.example"},
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
    ],
)
def test_spoofed_identity_host_and_origin_rejected(clients, headers):
    assert clients[0].get("/health/live", headers=headers).status_code == 403


def test_proxy_claims_ignored_and_mutations_require_exact_origin_and_ui_header(clients):
    remote, _, _ = clients
    assert (
        remote.get(
            "/health/live",
            headers={
                "X-Forwarded-Proto": "http",
                "X-Forwarded-Host": "evil.example",
                "Forwarded": "for=192.168.1.25",
            },
        ).status_code
        == 200
    )
    for missing in ["Origin", "X-Jobmitra-UI"]:
        value = remote.headers.pop(missing)
        assert remote.post("/api/v12/access", json={"token": OPERATOR}).status_code == 403
        remote.headers[missing] = value
    assert remote.post("/api/v12/access", json={"token": OPERATOR}).status_code == 200
    # A token session never overrides expired/revoked edge identity.
    remote.headers.pop("Cf-Access-Jwt-Assertion")
    assert remote.get("/api/v12/access").status_code == 403


@pytest.mark.parametrize(
    "changes",
    [
        {"remote_access_origin": "http://recruitment.example.org"},
        {"remote_access_origin": "https://ephemeral.trycloudflare.com"},
        {"remote_access_origin": "https://127.0.0.1"},
        {"remote_access_origin": "https://example.org/path"},
        {"remote_access_issuer": "https://evil.example"},
        {"remote_access_audience": ""},
        {"remote_access_emails": "*@example.org"},
        {"office_lan_enabled": False},
        {"unified_v12_local_direct_editing": True},
    ],
)
def test_enabled_configuration_fails_closed(remote_settings, changes):
    with pytest.raises(RuntimeError):
        RemotePolicy.from_settings(remote_settings.model_copy(update=changes))


def test_disabled_remote_ignores_placeholders_and_never_opens_listener(remote_settings):
    disabled = remote_settings.model_copy(
        update={"remote_access_enabled": False, "remote_access_issuer": ""}
    )
    assert not RemotePolicy.from_settings(disabled).enabled
    from jobmitra.core.remote_access import listener

    async def run():
        with patch("socket.socket") as create_socket:
            async with listener(Mock(), RemotePolicy.from_settings(disabled)):
                create_socket.assert_not_called()

    asyncio.run(run())


@pytest.mark.parametrize("filename", [".env.example", ".env.v12.postgres.example"])
def test_tracked_examples_parse_with_remote_access_disabled(filename):
    from dotenv import dotenv_values

    from jobmitra.core.config import Settings

    values = {
        k.removeprefix("JOBMITRA_").lower(): v
        for k, v in dotenv_values(filename, interpolate=False).items()
        if k.startswith("JOBMITRA_")
    }
    settings = Settings(_env_file=None, **values)
    assert not settings.remote_access_enabled
    assert not RemotePolicy.from_settings(settings).enabled


def test_verifier_key_cache_rotation_and_fail_closed_network(remote_settings, keys):
    verifier = AccessVerifier(RemotePolicy.from_settings(remote_settings))
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.read.return_value = json.dumps(
        {"public_certs": [{"kid": "synthetic-key", "cert": keys[1].decode()}]}
    ).encode()
    opener = Mock()
    opener.open.return_value = response
    with patch("urllib.request.build_opener", return_value=opener):
        assert verifier.verify(token(keys)) == EMAIL
        assert verifier.verify(token(keys)) == EMAIL
        opener.open.assert_called_once_with(ISSUER + "/cdn-cgi/access/certs", timeout=5)
        rotated = (crypt.RSASigner.from_string(keys[2], key_id="rotated-key"), keys[1])
        response.read.return_value = json.dumps(
            {
                "public_certs": [
                    {"kid": "synthetic-key", "cert": keys[1].decode()},
                    {"kid": "rotated-key", "cert": keys[1].decode()},
                ]
            }
        ).encode()
        verifier.attempted -= 31
        assert verifier.verify(token(rotated)) == EMAIL
        verifier.fetched -= 301
        verifier.attempted -= 301
        opener.open.side_effect = urllib.error.URLError("synthetic outage")
        with pytest.raises(urllib.error.URLError):
            verifier.verify(token(keys))
        with pytest.raises(ValueError):
            verifier.verify(token(keys))
        assert opener.open.call_count == 3


def test_real_loopback_listener_shares_one_lifespan_and_closes_on_shutdown(remote_settings, keys):
    with socket.socket() as available:
        available.bind(("127.0.0.1", 0))
        port = available.getsockname()[1]
    config = remote_settings.model_copy(update={"remote_access_port": port})
    engine = Mock()
    with (
        patch("jobmitra.main.build_engine", return_value=engine) as build,
        patch.object(AccessVerifier, "_certificates", return_value={"synthetic-key": keys[1]}),
        TestClient(
            create_app(config), base_url=office.BASE, client=("192.168.1.25", 50000)
        ) as main,
    ):
        build.assert_called_once()
        assert main.get("/health/live").status_code == 200
        with httpx.Client(trust_env=False) as connection:
            url = f"http://127.0.0.1:{port}/health/live"
            assert connection.get(url).status_code == 403
            response = connection.get(
                url, headers={"Host": urlsplit_host(), "Cf-Access-Jwt-Assertion": token(keys)}
            )
            assert response.status_code == 200
        assert engine.dispose.call_count == 0
    engine.dispose.assert_called_once()
    with socket.socket() as probe:
        assert probe.connect_ex(("127.0.0.1", port)) != 0


def urlsplit_host():
    return ORIGIN.removeprefix("https://")


def test_email_sending_stays_direct_office_only(clients):
    remote, _, app = clients
    app.state.settings.gmail_enabled = True
    app.state.settings.gmail_deployment = "windows_office"
    with patch("jobmitra.modules.email_studio.gmail_service.validate_configuration"):
        response = remote.get("/api/v12/gmail/status")
    assert response.status_code == 403
    assert "direct Office LAN" in response.text


def test_authentication_proof_is_not_a_boolean_or_request_header():
    assert not verified({"state": {"jobmitra_remote_access_proof": True}})
    assert not verified({"headers": [(b"jobmitra_remote_access_proof", b"true")]})


def test_remote_supervisor_operations_require_existing_supervisor_capability(clients, store):
    from jobmitra.modules.ats_v2 import unified

    remote, _, _ = clients
    assert remote.post("/api/v12/access", json={"token": OPERATOR}).status_code == 200
    jid, lid = requirement(store)
    path = f"/api/v12/approved/jobs/{jid}/candidates/{lid}/outcome"
    for action in ["SELECT", "JOIN"]:
        body = {
            "action": action,
            "idempotency_key": str(uuid4()),
            "actor_name": "Declared synthetic actor",
            "effective_on": str(unified.office_today()),
            "confirmation_evidence": "Synthetic joining",
        }
        assert (
            remote.post(
                path, json=body, headers={"Idempotency-Key": body["idempotency_key"]}
            ).status_code
            == 200
        )
    body = {
        **body,
        "action": "REACTIVATE",
        "reason": "Confirmed new search",
        "idempotency_key": str(uuid4()),
    }
    assert (
        remote.post(
            path, json=body, headers={"Idempotency-Key": body["idempotency_key"]}
        ).status_code
        == 403
    )
    assert remote.post("/api/v12/access", json={"token": SUPERVISOR}).status_code == 200
    assert (
        remote.post(
            path, json=body, headers={"Idempotency-Key": body["idempotency_key"]}
        ).status_code
        == 200
    )


@pytest.mark.parametrize(
    "header",
    [
        {"alg": "none"},
        {"alg": "HS256"},
        {"jku": "https://evil.example/keys"},
        {"jwk": {}},
        {"crit": ["untrusted"]},
    ],
)
def test_untrusted_algorithms_and_key_locations_rejected(clients, keys, header):
    raw = token(keys).split(".")
    first = jwt.decode_header(".".join(raw))
    first.update(header)
    raw[0] = base64.urlsafe_b64encode(json.dumps(first).encode()).rstrip(b"=").decode()
    assert (
        clients[0]
        .get("/health/live", headers={"Cf-Access-Jwt-Assertion": ".".join(raw)})
        .status_code
        == 403
    )


def test_signature_duplicate_header_and_non_loopback_requests_rejected(clients, keys):
    remote, _, app = clients
    raw = token(keys)
    header, payload, signature = raw.split(".")
    corrupt = ("a" if signature[0] != "a" else "b") + signature[1:]
    assert (
        remote.get(
            "/health/live", headers={"Cf-Access-Jwt-Assertion": f"{header}.{payload}.{corrupt}"}
        ).status_code
        == 403
    )
    assert (
        remote.get(
            "/health/live",
            headers=[("Cf-Access-Jwt-Assertion", raw), ("Cf-Access-Jwt-Assertion", raw)],
        ).status_code
        == 403
    )
    policy = RemotePolicy.from_settings(app.state.settings)
    outside = TestClient(
        SyntheticSocket(RemoteIngress(app, policy), policy.port),
        base_url=ORIGIN,
        client=("192.168.1.25", 50000),
    )
    try:
        assert (
            outside.get("/health/live", headers={"Cf-Access-Jwt-Assertion": raw}).status_code == 403
        )
    finally:
        outside.close()


def test_verifier_errors_never_expose_assertions_or_provider_details(clients, caplog):
    secret = "SYNTHETIC_PROVIDER_DETAIL_NEVER_LOG"
    with patch.object(AccessVerifier, "verify", side_effect=RuntimeError(secret)):
        response = clients[0].get("/health/live")
    assert response.status_code == 403
    assert secret not in response.text + caplog.text
    assert clients[0].headers["Cf-Access-Jwt-Assertion"] not in caplog.text
