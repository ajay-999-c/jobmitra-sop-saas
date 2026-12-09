"""Mac-based Windows API simulations and mocked Gmail; never real delivery."""

import base64
import ctypes
import importlib.util
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime
from email import policy
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from test_unified_v12 import store as store
from test_unified_v12 import v2 as v2
from test_windows_proposal_diagnostic import FakeApi, diag

from jobmitra.core.config import Settings
from jobmitra.main import create_app
from jobmitra.modules.ats_v2 import candidates
from jobmitra.modules.ats_v2.candidate_schemas import CandidateCreate
from jobmitra.modules.email_studio import gmail_service as gmail
from jobmitra.modules.email_studio import gmail_windows as windows

BASE = "http://192.168.1.51:8002"


class FakeSecrets(FakeApi):
    """Real path/NTFS/ACL/link policy; mocked crypto and native I/O only."""

    def __init__(self):
        super().__init__()
        self.aliases, self.encrypted = {}, {}
        self.lock = threading.Lock()

    def information(self, handle, pointer):
        info = ctypes.cast(pointer, ctypes.POINTER(diag.win.Info)).contents
        directory = self.aliases.get(handle, handle) not in self.files
        info.attributes = diag.win.DIRECTORY if directory else 0
        if self.attack == "reparse":
            info.attributes |= diag.win.REPARSE
        info.links = 2 if self.attack == "hardlink" and not directory else 1
        info.volume, info.index_low = 10, 20
        return True

    def private(self, handle):
        diag.win.private_acl(
            "S-1-5-21-untrusted" if self.attack == "owner" else self.actor,
            self.attack != "unprotected",
            [(0, 1, "S-1-1-0" if self.attack == "everyone" else self.actor)],
            self.actor,
        )

    def volume(self, handle):
        if self.attack == "filesystem":
            raise OSError(50, "not NTFS")
        super().volume(handle)

    def final(self, handle):
        return self.aliases.get(handle, super().final(handle))

    def crypt(self, value, *, decrypt=False):
        if self.attack == "dpapi":
            raise OSError(13, "private-native-error-never-expose")
        if decrypt:
            if value not in self.encrypted:
                raise OSError(13, "wrong DPAPI identity or tampered data")
            return self.encrypted[value]
        cipher = uuid4().bytes
        self.encrypted[cipher] = value
        return cipher

    @contextmanager
    def locked(self, filename):
        with self.lock:
            yield

    def rename(self, handle, target):
        if self.attack == "rename":
            raise OSError(5, "atomic rename failed")
        self.files[target] = self.files.pop(handle)
        self.aliases[handle] = target
        self.events.append(("rename", target))

    def delete(self, handle):
        self.events.append(("delete", handle))
        del self.files[self.aliases.get(handle, handle)]


@pytest.fixture
def win_settings(store, monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")
    return Settings(
        _env_file=None,
        db_host="127.0.0.1",
        db_name="unused",
        db_user="unused",
        db_password="unused",
        ats_v2_enabled=True,
        unified_v12_enabled=True,
        ats_v2_database=store[-1] / "isolated.sqlite3",
        office_lan_enabled=True,
        office_lan_cidrs="192.168.1.0/24",
        gmail_enabled=True,
        gmail_deployment="windows_office",
        gmail_mode="live",
        gmail_sender="jobmitra@gmail.com",
        gmail_credentials_file="D:/JobmitraData/secrets/gmail/gmail_credentials.json",
        gmail_token_file="D:/JobmitraData/secrets/gmail/gmail_token.json",
    )


@pytest.fixture
def vault(win_settings, monkeypatch):
    api = FakeSecrets()
    monkeypatch.setattr(windows, "Native", lambda: api)
    vault = windows.Vault()
    client, token = windows.paths(win_settings)
    client_value = {"client_id": "mock-client", "client_secret": "mock-private-secret"}
    token_value = {
        **client_value,
        "token": "mock-private-access",
        "refresh_token": "mock-refresh",
        "token_uri": gmail.TOKEN_URI,
        "scopes": [gmail.SCOPE],
        "expiry": "2099-01-01T00:00:00Z",
    }
    vault.publish(client, {"installed": client_value})
    vault.publish(token, token_value)
    return vault, api, client, token


def test_windows_private_encrypted_pair_and_scope(win_settings, vault):
    _, api, _, _ = vault
    gmail.validate_configuration(win_settings)
    assert gmail.credentials(win_settings).valid
    assert gmail.connection_status(win_settings)["deployment"] == "windows_office"
    for data in api.files.values():
        assert b"mock-private-secret" not in data and b"mock-private-access" not in data
        assert json.loads(data)["format"] == windows.FORMAT


def test_windows_refresh_is_serialized_encrypted_and_atomic(win_settings, vault):
    value, api, _, token = vault
    old = value.read(token)
    old["expiry"] = "2020-01-01T00:00:00Z"
    value.persist(token, old)

    def refresh(credentials, request):
        credentials.token = "refreshed-private-access"
        credentials.expiry = datetime(2099, 1, 1)

    with patch(
        "google.oauth2.credentials.Credentials.refresh", autospec=True, side_effect=refresh
    ) as mock:
        with ThreadPoolExecutor(max_workers=4) as pool:
            assert (
                list(pool.map(lambda _: gmail.credentials(win_settings).token, range(4)))
                == ["refreshed-private-access"] * 4
            )
        assert mock.call_count == 1
    assert value.read(token)["token"] == "refreshed-private-access"
    assert not any("gmail-refresh-" in path for path in api.files)
    assert all(b"refreshed-private-access" not in blob for blob in api.files.values())
    assert any(event[0] == "rename" for event in api.events)


def test_failed_atomic_refresh_preserves_old_token_and_cleans_temp(vault):
    value, api, _, token = vault
    original = value.read(token)
    api.attack = "rename"
    with pytest.raises(OSError):
        value.persist(token, {**original, "token": "must-not-replace"})
    assert value.read(token) == original
    assert not any("gmail-refresh-" in path for path in api.files)


@pytest.mark.parametrize(
    "attack", ["owner", "unprotected", "everyone", "reparse", "hardlink", "filesystem", "dpapi"]
)
def test_windows_security_failures_disable_gmail_safely(win_settings, vault, attack):
    vault[1].attack = attack
    result = gmail.connection_status(win_settings)
    assert not result["enabled"]
    assert "private-native-error" not in str(result) and "mock-private" not in str(result)


def test_plaintext_and_wrong_user_dpapi_refused(win_settings, vault):
    value, api, _, token = vault
    canonical = next(path for path in api.files if path.endswith(token.name))
    api.files[canonical] = b'{"token":"plaintext-secret"}'
    assert not gmail.connection_status(win_settings)["enabled"]
    api.actor = "S-1-5-21-other-user"
    with pytest.raises(gmail.GmailError, match="LocalSystem"):
        windows.Vault(api)


@pytest.mark.parametrize(
    "path",
    [
        "relative/token.json",
        r"\\server\share\token.json",
        "D:/secrets/../token.json",
        "D:/secrets/token.json:stream",
        "D:/secrets/NUL.json",
    ],
)
def test_windows_unsafe_paths_fail_closed(path):
    with pytest.raises((gmail.GmailError, diag.win.AtsError)):
        windows.location(path)


@pytest.mark.parametrize("decrypt", [False, True])
def test_dpapi_uses_current_user_no_ui_and_frees_output(decrypt):
    api = windows.Native.__new__(windows.Native)
    output = ctypes.create_string_buffer(b"mock-dpapi-result")
    seen = []

    def crypt(source, description, entropy, reserved, prompt, flags, result):
        seen.append(flags)
        blob = ctypes.cast(result, ctypes.POINTER(windows.Blob)).contents
        blob.size = len(output.value)
        blob.data = ctypes.cast(output, windows.P)
        return True

    api.crypto = SimpleNamespace(CryptProtectData=crypt, CryptUnprotectData=crypt)
    api.k = SimpleNamespace(LocalFree=Mock())
    assert api.crypt(b"mock-input", decrypt=decrypt) == output.value
    assert seen == [1]  # UI_FORBIDDEN; never machine-wide scope.
    api.k.LocalFree.assert_called_once()


@pytest.mark.parametrize("storage", ["dpapi", "plaintext_json"])
def test_live_windows_candidate_switch_send_history_and_duplicate_guard(
    win_settings, store, vault, storage
):
    value, api, client_path, token_path = vault
    if storage == "plaintext_json":
        for path in (client_path, token_path):
            document = value.read(path)
            canonical = next(key for key in api.files if key.endswith("\\" + path.name))
            api.files[canonical] = json.dumps(document).encode("utf-8")
        api.crypt = Mock(side_effect=AssertionError("Plaintext mode must not call DPAPI"))
    win_settings = win_settings.model_copy(
        update={"gmail_windows_storage": storage, "gmail_sender": "hr@jobmitra.com"}
    )
    people = [
        candidates.create_candidate(store[0], CandidateCreate(full_name=name, email=email))
        for name, email in [
            ("Synthetic One", "one@example.test"),
            ("Synthetic Two", "two@example.test"),
        ]
    ]
    tables = ("candidates", "companies", "job_descriptions", "jd_candidates", "candidate_resumes")
    with store[0].connect() as conn:
        before = {
            table: conn.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
            for table in tables
        }
    outgoing = []
    service = Mock()

    def accepted(**kwargs):
        msg = BytesParser(policy=policy.default).parsebytes(
            base64.urlsafe_b64decode(kwargs["body"]["raw"])
        )
        assert str(msg["From"]) == "Jobmitra <hr@jobmitra.com>"
        outgoing.append(str(msg["To"]))
        return SimpleNamespace(
            execute=lambda **_: {"id": "mock-" + str(len(outgoing)), "threadId": "mock-thread"}
        )

    service.users.return_value.messages.return_value.send.side_effect = accepted
    with (
        patch("jobmitra.main.build_engine", return_value=store[0]),
        patch("googleapiclient.discovery.build", return_value=service),
    ):
        with TestClient(
            create_app(win_settings), base_url=BASE, client=("192.168.1.25", 5000)
        ) as client:
            assert client.get("/health/ready").status_code == 200
            assert client.get("/api/v12/gmail/status").json()["enabled"]
            for person in people:
                context = client.get(f"/api/v12/gmail/context/{person['id']}").json()
                reference = str(uuid4())
                data = {
                    "reference": reference,
                    "candidate_id": person["id"],
                    "template_id": "screening_completed",
                    "intended_recipient": context["intended_recipient"],
                    "actual_recipient": context["actual_recipient"],
                    "recipient_context": context["recipient_context"],
                    "subject": "Mock Windows email",
                    "html": "<p>Reviewed candidate update</p>",
                    "plain": "Reviewed candidate update",
                }
                headers = {"Origin": BASE, "X-Jobmitra-UI": "1", "Idempotency-Key": reference}
                response = client.post("/api/v12/gmail/send", json=data, headers=headers)
                assert response.status_code == 200
                assert response.json()["actual_recipient"] == person["email"]
                assert (
                    response.json()["sent_by"] is None
                    and "unverified" in response.json()["actor_context"]
                )
                assert (
                    client.post("/api/v12/gmail/send", json=data, headers=headers).json()[
                        "email_reference"
                    ]
                    == reference
                )
                assert (
                    len(client.get(f"/api/v12/gmail/history/{person['id']}").json()["items"]) == 1
                )
            assert (
                client.get(
                    "/api/v12/gmail/status", headers={"X-Forwarded-For": "192.168.1.25"}
                ).status_code
                == 403
            )
        with TestClient(
            create_app(win_settings), base_url=BASE, client=("10.0.0.5", 5000)
        ) as outsider:
            assert outsider.get("/api/v12/gmail/status").status_code == 403
    assert outgoing == ["one@example.test", "two@example.test"]
    with store[0].connect() as conn:
        assert {
            table: conn.execute(text(f"SELECT * FROM {table} ORDER BY id")).all()
            for table in tables
        } == before


@pytest.mark.parametrize(
    "change",
    [
        {"gmail_mode": "invalid"},
        {"gmail_deployment": "invalid"},
        {"gmail_deployment": "mac_loopback"},
        {"gmail_windows_storage": "auto"},
    ],
)
def test_gmail_configuration_failure_does_not_crash_recruitment(win_settings, store, change):
    with patch("jobmitra.main.build_engine", return_value=store[0]):
        with TestClient(
            create_app(win_settings.model_copy(update=change)),
            base_url=BASE,
            client=("192.168.1.25", 5000),
        ) as client:
            assert client.get("/health/ready").status_code == 200
            response = client.get("/api/v12/gmail/status")
            assert response.status_code == 200 and not response.json()["enabled"]
            assert client.get("/api/v12/gmail/context/1").status_code == 403


def test_gmail_native_failure_does_not_crash_recruitment(win_settings, store, vault):
    vault[1].attack = "unprotected"
    with patch("jobmitra.main.build_engine", return_value=store[0]):
        with TestClient(
            create_app(win_settings), base_url=BASE, client=("192.168.1.25", 5000)
        ) as client:
            assert not client.get("/api/v12/gmail/status").json()["enabled"]
            assert client.get("/health/ready").status_code == 200


def test_native_lock_is_exclusive_and_released_on_failure(monkeypatch):
    monkeypatch.setattr(windows.c, "get_last_error", lambda: 0, raising=False)
    api = windows.Native.__new__(windows.Native)
    api.k = SimpleNamespace(
        CreateFileW=Mock(return_value=12),
        LockFileEx=Mock(return_value=True),
        UnlockFileEx=Mock(return_value=True),
        CloseHandle=Mock(),
    )
    api.security = FakeSecrets().security
    api.info, api.private = Mock(), Mock()
    target = "mock-volume\\gmail_token.json.lock"
    api.final = Mock(return_value=target)
    with pytest.raises(ValueError), api.locked(target):
        raise ValueError("mock refresh interrupted")
    assert api.k.LockFileEx.call_args.args[1] == 2
    assert api.k.CreateFileW.call_args.args[2] == 3  # Share read/write; deny delete.
    api.k.UnlockFileEx.assert_called_once()
    api.k.CloseHandle.assert_called_once_with(12)


def test_enrollment_is_explicit_nonoverwriting_and_default_check_is_readonly(
    win_settings, monkeypatch
):
    script = Path(__file__).resolve().parents[1] / "scripts/protect_windows_gmail.py"
    spec = importlib.util.spec_from_file_location("protect_windows_gmail", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    api = FakeSecrets()
    monkeypatch.setattr(windows, "Native", lambda: api)
    value = windows.Vault()
    source_client = windows.location("D:/JobmitraData/secrets/gmail-enrollment/client.json")
    source_token = windows.location("D:/JobmitraData/secrets/gmail-enrollment/token.json")
    client = {"installed": {"client_id": "mock-client", "client_secret": "mock-secret"}}
    token = {
        **client["installed"],
        "refresh_token": "mock-refresh",
        "token_uri": gmail.TOKEN_URI,
        "token": "mock-access",
        "scopes": [gmail.SCOPE],
        "expiry": "2099-01-01T00:00:00Z",
    }
    for path, payload in ((source_client, client), (source_token, token)):
        value.store.publish(path.parent, path.name, json.dumps(payload).encode())
    assert (
        module.run(win_settings, client_source=source_client, token_source=source_token)["status"]
        == "PASS"
    )
    before = dict(api.files)
    with patch.object(gmail, "credentials") as refresh:
        assert module.run(win_settings)["token_refresh_checked"] is False
        refresh.assert_not_called()
    assert api.files == before
    with pytest.raises(gmail.GmailError, match="already exists"):
        module.run(win_settings, client_source=source_client, token_source=source_token)
    assert api.files == before


def test_windows_requires_explicit_policy_and_examples_keep_gmail_disabled(win_settings):
    from dotenv import dotenv_values

    for updates in (
        {"office_lan_enabled": False},
        {"unified_v12_local_direct_editing": True},
        {"gmail_mode": "unknown"},
        {"gmail_deployment": "unknown"},
    ):
        with pytest.raises(gmail.GmailError):
            gmail.validate_configuration(win_settings.model_copy(update=updates))
    root = Path(__file__).resolve().parents[1]
    for name in (".env.example", ".env.v12.postgres.example"):
        assert dotenv_values(root / name)["JOBMITRA_GMAIL_ENABLED"] == "false"
    settings = Settings(
        _env_file=None,
        db_host="unused",
        db_name="unused",
        db_user="unused",
        db_password="unused",
        gmail_enabled="misspelled",
    )
    assert settings.gmail_enabled is False
