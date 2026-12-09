"""Real storage policy with simulated Windows I/O and mocked OAuth; no real emails."""

import base64
import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from email import policy
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import uuid4

import pytest
from test_gmail_windows import FakeSecrets
from test_gmail_windows import win_settings as win_settings
from test_unified_v12 import store as store
from test_unified_v12 import v2 as v2

from jobmitra.modules.ats_v2 import storage_diagnostics as diagnostic
from jobmitra.modules.email_studio import gmail_service as gmail
from jobmitra.modules.email_studio import gmail_windows as windows


@pytest.fixture
def plain(win_settings, monkeypatch):
    settings = win_settings.model_copy(
        update={
            "gmail_windows_storage": "plaintext_json",
            "gmail_sender": "hr@jobmitra.com",
            "gmail_credentials_file": Path(
                "D:/JobmitraData/secrets/gmail/gmail_credentials.hr.source.json"
            ),
            "gmail_token_file": Path(
                "D:/JobmitraData/secrets/gmail/gmail_token.hr.source.json"
            ),
        }
    )
    api = FakeSecrets()
    api.crypt = Mock(side_effect=AssertionError("Plaintext mode must never call DPAPI"))
    monkeypatch.setattr(windows, "Native", lambda: api)
    vault = windows.Vault(storage="plaintext_json")
    client, token = windows.paths(settings)
    client_value = {"installed": {"client_id": "mock-client", "client_secret": "mock-secret"}}
    token_value = {
        **client_value["installed"],
        "token": "mock-access",
        "refresh_token": "mock-refresh",
        "token_uri": gmail.TOKEN_URI,
        "scopes": [gmail.SCOPE],
        "expiry": "2099-01-01T00:00:00Z",
    }
    for path, value in ((client, client_value), (token, token_value)):
        vault.store.publish(path.parent, path.name, json.dumps(value).encode("utf-8"))
    return settings, vault, api, client, token


def file_key(api, path):
    return next(key for key in api.files if key.endswith("\\" + path.name))


def expire(plain):
    _, vault, api, _, token = plain
    value = vault.read(token)
    value["expiry"] = "2020-01-01T00:00:00Z"
    api.files[file_key(api, token)] = json.dumps(value).encode("utf-8")


def refreshed(credentials, request):
    credentials.token = "mock-refreshed"
    credentials.expiry = datetime(2099, 1, 1)


def test_existing_json_loads_without_enrollment_crypto_or_content_changes(plain):
    settings, _, api, _, _ = plain
    before = dict(api.files)
    gmail.validate_configuration(settings)
    assert gmail.credentials(settings).valid
    assert gmail.connection_status(settings)["enabled"]
    assert api.files == before
    api.crypt.assert_not_called()


def test_plaintext_refresh_is_locked_atomic_and_preserves_client_and_oauth_fields(plain):
    settings, vault, api, client, token = plain
    expire(plain)
    client_before = api.files[file_key(api, client)]
    with patch(
        "google.oauth2.credentials.Credentials.refresh", autospec=True, side_effect=refreshed
    ) as refresh:
        with ThreadPoolExecutor(max_workers=4) as pool:
            values = list(pool.map(lambda _: gmail.credentials(settings).token, range(4)))
    assert values == ["mock-refreshed"] * 4
    refresh.assert_called_once()
    value = json.loads(api.files[file_key(api, token)])
    assert value["token"] == "mock-refreshed" and value["refresh_token"] == "mock-refresh"
    assert value["scopes"] == [gmail.SCOPE] and value["client_secret"] == "mock-secret"
    assert vault.read(token) == value
    assert api.files[file_key(api, client)] == client_before
    assert not any("gmail-refresh-" in path or ".dpapi." in path for path in api.files)
    assert len([event for event in api.events if event[0] == "rename"]) == 1
    api.crypt.assert_not_called()


def test_failed_plaintext_refresh_preserves_original_and_cleans_only_its_temporary(plain):
    settings, _, api, _, _ = plain
    expire(plain)
    before = dict(api.files)
    api.attack = "rename"
    with patch(
        "google.oauth2.credentials.Credentials.refresh", autospec=True, side_effect=refreshed
    ), pytest.raises(gmail.GmailError):
        gmail.credentials(settings)
    assert api.files == before
    api.crypt.assert_not_called()


@pytest.mark.parametrize(
    "attack", ["owner", "unprotected", "everyone", "reparse", "hardlink", "filesystem"]
)
def test_plaintext_still_rejects_unsafe_ntfs_and_does_not_change_files(plain, attack):
    settings, _, api, _, _ = plain
    before = dict(api.files)
    api.attack = attack
    status = gmail.connection_status(settings)
    assert not status["enabled"] and "mock-secret" not in str(status)
    assert api.files == before
    api.crypt.assert_not_called()


def test_untrusted_allow_ace_must_be_removed_not_bypassed(plain):
    settings, _, api, _, _ = plain
    token = diagnostic.CURRENT.set({"failure": None, "native_failure": None})
    try:
        api.attack = "everyone"
        assert not gmail.connection_status(settings)["enabled"]
        assert diagnostic.CURRENT.get()["failure"]["validation_reason"] == "untrusted_allow_ace"
    finally:
        diagnostic.CURRENT.reset(token)
    # Simulate the administrator removing that unauthorized ACE. The same validator applies.
    api.attack = None
    assert gmail.connection_status(settings)["enabled"]


@pytest.mark.parametrize("value", ["plaintext", "auto", "", "PLAINTEXT_JSON"])
def test_storage_selection_must_be_explicit_and_valid(plain, value):
    settings, _, _, _, _ = plain
    with pytest.raises(gmail.GmailError, match="storage"):
        gmail.validate_configuration(settings.model_copy(update={"gmail_windows_storage": value}))


def test_modes_never_fall_back_or_convert_files_and_still_require_system(plain):
    _, vault, api, client, token = plain
    before = dict(api.files)
    with pytest.raises(gmail.GmailError, match="DPAPI"):
        windows.Vault().read(token)
    api.files[file_key(api, token)] = (
        b'{"format":"jobmitra-gmail-dpapi-current-user-v1","payload":"AAAA"}'
    )
    with pytest.raises(gmail.GmailError, match="Plaintext JSON"):
        vault.read(token)
    api.actor = "S-1-5-21-ordinary-user"
    with pytest.raises(gmail.GmailError, match="LocalSystem"):
        windows.Vault(storage="plaintext_json")
    assert api.files[file_key(api, client)] == before[file_key(api, client)]
    api.crypt.assert_not_called()


@pytest.mark.parametrize("change", ["json", "scope", "client", "secret", "uri", "refresh"])
def test_bad_json_or_oauth_pair_disables_sending_without_secret_disclosure(plain, change):
    settings, vault, api, _, token = plain
    value = vault.read(token)
    if change == "json":
        blob = b'{"token":"mock-secret'
    else:
        key, replacement = {
            "scope": ("scopes", [gmail.SCOPE, "https://www.googleapis.com/auth/gmail.readonly"]),
            "client": ("client_id", "other-client"),
            "secret": ("client_secret", "other-secret"),
            "uri": ("token_uri", "https://example.test/token"),
            "refresh": ("refresh_token", ""),
        }[change]
        value[key] = replacement
        blob = json.dumps(value).encode("utf-8")
    api.files[file_key(api, token)] = blob
    with patch("google.oauth2.credentials.Credentials.refresh") as refresh:
        status = gmail.connection_status(settings)
    assert not status["enabled"]
    assert "mock-secret" not in str(status) and "other-secret" not in str(status)
    refresh.assert_not_called()


def test_optional_helper_checks_plaintext_but_refuses_unnecessary_provisioning(plain):
    settings, _, api, client, token = plain
    script = Path(__file__).resolve().parents[1] / "scripts/protect_windows_gmail.py"
    spec = importlib.util.spec_from_file_location("plaintext_storage_check", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    before = dict(api.files)
    result = module.run(settings)
    assert result["storage_mode"] == "plaintext_json" and result["status"] == "PASS"
    assert not result["email_attempted"] and not result["token_refresh_checked"]
    with pytest.raises(gmail.GmailError, match="unnecessary"):
        module.run(settings, client_source=client, token_source=token)
    assert api.files == before


def test_plaintext_size_limit_is_enforced_before_parsing(plain):
    settings, _, api, _, token = plain
    api.files[file_key(api, token)] = b" " * (windows.LIMIT + 1)
    assert not gmail.connection_status(settings)["enabled"]
    api.crypt.assert_not_called()


def test_native_initialization_does_not_require_dpapi(monkeypatch):
    # Only the NTFS/identity/lock APIs initialize before crypt() is explicitly used.
    def base_init(api):
        api.actor = windows.SYSTEM
        api.k = SimpleNamespace(GetCurrentThread=lambda: 1)
        api.a = SimpleNamespace(OpenThreadToken=Mock(return_value=False))
        api.bind = Mock()

    monkeypatch.setattr(windows.Win32, "__init__", base_init)
    monkeypatch.setattr(windows.c, "get_last_error", lambda: 1008, raising=False)
    with patch.object(windows.c, "WinDLL", create=True) as library:
        api = windows.Native()
    library.assert_not_called()
    assert not hasattr(api, "crypto")


def test_plaintext_transport_preserves_offer_attachment_bytes_and_hr_sender(plain):
    from test_offer_letter import pdf_bytes

    from jobmitra.modules.email_studio.gmail_history import SendInput
    from jobmitra.modules.email_studio.offer_attachments import OfferAttachment

    settings, _, api, _, _ = plain
    blob = pdf_bytes()
    data = SendInput(
        reference=uuid4(),
        candidate_id=1,
        job_id=2,
        template_id="offer_letter",
        intended_recipient="candidate@example.test",
        actual_recipient="candidate@example.test",
        subject="Synthetic reviewed offer",
        plain="Reviewed offer details",
        html="<p>Reviewed offer details</p>",
        attachment=OfferAttachment(
            candidate_id=1, job_id=2, filename="offer.pdf", file_base64=base64.b64encode(blob)
        ),
    )
    raw = gmail.message(settings, data, str(data.reference), recipient=data.actual_recipient)
    message = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw))
    assert str(message["From"]) == "Jobmitra <hr@jobmitra.com>"
    assert str(message["To"]) == "candidate@example.test"
    assert next(message.iter_attachments()).get_payload(decode=True) == blob
    service = Mock()
    execute = service.users.return_value.messages.return_value.send.return_value.execute
    execute.return_value = {"id": "mock-offer-accepted", "threadId": "mock-thread"}
    with patch("googleapiclient.discovery.build", return_value=service):
        assert gmail.send(settings, raw)["message_id"] == "mock-offer-accepted"
    execute.assert_called_once_with(num_retries=0)
    api.crypt.assert_not_called()
