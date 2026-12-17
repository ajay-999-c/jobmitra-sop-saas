"""Shared OAuth tests use private synthetic files, simulated Windows APIs and no real Gmail."""

import base64
import hashlib
import http.client
import importlib.util
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
from google.oauth2.credentials import Credentials
from httplib2 import Response
from test_gmail_phase1 import settings as settings
from test_gmail_windows import vault as vault
from test_gmail_windows import win_settings as win_settings
from test_gmail_windows_plaintext import plain as plain
from test_inbox_sync import END, PDF, encoded, file, msg
from test_unified_v12 import store as store
from test_unified_v12 import v2 as v2

from jobmitra.modules.ats_v2.intake import mail
from jobmitra.modules.ats_v2.intake.inbound import store as inbox_store
from jobmitra.modules.ats_v2.intake.inbound import sync
from jobmitra.modules.ats_v2.intake.inbound.config import Problem, Settings, atomic
from jobmitra.modules.ats_v2.intake.inbound.gmail import ReadOnlyHTTP
from jobmitra.modules.email_studio import gmail_oauth as oauth
from jobmitra.modules.email_studio import gmail_service as gmail

script = Path(__file__).resolve().parents[1] / "scripts/authorize_gmail.py"
spec = importlib.util.spec_from_file_location("authorize_gmail", script)
cli = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cli)


@pytest.fixture
def shared(settings, monkeypatch):
    cfg = settings.model_copy(
        update=dict(
            gmail_sender="jobs@jobmitra.com",
            gmail_mode="live",
            gmail_inbox_max_mb=9,
            candidate_intake_root=settings.gmail_token_file.parent.parent / "mail",
        )
    )
    doc = json.loads(cfg.gmail_credentials_file.read_text())
    doc["installed"].update(auth_uri=cli.AUTH, token_uri=oauth.TOKEN_URI)
    atomic(cfg.gmail_credentials_file, doc)
    token = json.loads(cfg.gmail_token_file.read_text())
    token["scopes"] = list(reversed(oauth.SCOPES))
    atomic(cfg.gmail_token_file, token)
    monkeypatch.setattr(oauth, "profile_email", Mock(return_value=cfg.gmail_sender))
    return cfg


def refresh(value, request):
    value.expiry = datetime(2099, 1, 1)
    value.token = "new-access"
    value._granted_scopes = list(oauth.SCOPES)


def test_shared_sync_then_actual_send_transport_with_fake_google(shared, monkeypatch):
    req = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(settings=shared)))
    worker = mail.service(req)
    assert worker.settings.max_mb == 9 and worker.status()["authorized"]
    oauth.profile_email.assert_not_called()
    monkeypatch.setattr(sync, "now", lambda: END)
    calls = []

    def fake_get(self, uri, method, headers, redirections):
        assert method == "GET" and not redirections
        assert headers["authorization"] == "Bearer synthetic-access"
        path = urlsplit(uri).path
        calls.append(path)
        data = {
            "/gmail/v1/users/me/messages": {"messages": [{"id": "a"}]},
            "/gmail/v1/users/me/messages/a": msg(when=END - 2, parts=[file("cv")]),
            "/gmail/v1/users/me/messages/a/attachments/cv": encoded(PDF),
        }[path]
        return Response({"status": "200", "content-type": "application/json"}), json.dumps(
            data
        ).encode()

    monkeypatch.setattr("httplib2.Http.request", fake_get)
    worker.start(background=False)
    assert not worker.error, worker.error
    assert worker.settings.account() == shared.gmail_sender and len(calls) == 3
    with inbox_store.connect(worker.settings) as db:
        assert db.execute("select count(*) from gmail_attachments").fetchone()[0] == 1
    with patch("http.client.HTTPSConnection") as conn:
        response = conn.return_value.getresponse.return_value
        response.status = 200
        response.getheaders.return_value = [("content-type", "application/json")]
        response.read.return_value = b'{"id":"accepted"}'
        assert gmail.send(shared, "mock")["message_id"] == "accepted"
        conn.return_value.request.assert_called_once()
        args = conn.return_value.request.call_args
        assert args.args[0] == "POST" and "/users/me/messages/send" in args.args[1]
        assert args.kwargs["headers"]["authorization"] == "Bearer synthetic-access"
    assert oauth.profile_email.call_count == 2


@pytest.mark.parametrize(
    "method,path",
    [
        ("POST", "messages/send"),
        ("POST", "messages/a/modify"),
        ("DELETE", "messages/a"),
        ("GET", "settings/filters"),
        ("GET", "messages/../settings"),
    ],
)
def test_readonly_transport_denies_other_methods_and_paths(shared, method, path):
    with pytest.raises(Problem), patch("httplib2.Http.request") as http:
        ReadOnlyHTTP(shared).request(
            "https://gmail.googleapis.com/gmail/v1/users/me/" + path, method
        )
    http.assert_not_called()
    oauth.profile_email.assert_not_called()


def test_shared_concurrent_expiry_and_stale_401(shared):
    path = shared.gmail_token_file
    token = json.loads(path.read_text())
    atomic(path, dict(token, expiry="2000-01-01T00:00:00Z"))
    with patch.object(Credentials, "refresh", autospec=True, side_effect=refresh) as refreshed:
        with ThreadPoolExecutor(4) as pool:
            operations = [
                pool.submit(gmail.credentials, shared),
                pool.submit(ReadOnlyHTTP(shared).authorize),
            ]
            assert operations[0].result().token == operations[1].result() == "new-access"
        assert ReadOnlyHTTP(shared).authorize("synthetic-access") == "new-access"
        refreshed.assert_called_once()
    assert set(json.loads(path.read_text())["scopes"]) == set(oauth.SCOPES)


def test_401_refresh_retries_only_get(shared):
    http = ReadOnlyHTTP(shared)
    with (
        patch.object(Credentials, "refresh", autospec=True, side_effect=refresh),
        patch.object(
            http.transport,
            "request",
            side_effect=[(Response({"status": "401"}), b""), (Response({"status": "200"}), b"ok")],
        ) as transport,
    ):
        assert http.request("https://gmail.googleapis.com/gmail/v1/users/me/messages")[1] == b"ok"
    assert [c.kwargs["headers"]["authorization"] for c in transport.call_args_list] == [
        "Bearer synthetic-access",
        "Bearer new-access",
    ]
    assert json.loads(shared.gmail_token_file.read_text())["token"] == "new-access"


def test_wrong_profile_blocks_both_paths(shared):
    oauth.profile_email.return_value = "wrong@example.test"
    with (
        patch("http.client.HTTPSConnection") as conn,
        pytest.raises(oauth.GmailError, match="profile"),
    ):
        gmail.send(shared, "mock")
    conn.assert_not_called()
    with pytest.raises(Problem):
        ReadOnlyHTTP(shared).authorize()


@pytest.mark.parametrize(
    "problem", ["scope", "extra", "client", "grant", "account", "network", "race", None]
)
def test_verified_reauthorization_preserves_original_until_success(shared, problem):
    path = shared.gmail_token_file
    candidate = json.loads(path.read_text())
    atomic(path, dict(candidate, scopes=[oauth.SCOPE]))
    previous = path.read_bytes()
    assert gmail.credentials(shared).valid and not oauth.inbox_configured(shared)
    candidate.update(refresh_token="replacement")
    if problem == "scope":
        candidate["scopes"] = [oauth.READ_SCOPE]
    if problem == "extra":
        candidate["scopes"].append("https://mail.google.com/")
    if problem == "client":
        candidate["client_id"] = "other"
    if problem == "account":
        oauth.profile_email.return_value = "someone@example.test"
    if problem == "network":
        oauth.profile_email.side_effect = TimeoutError

    def grant(value, request):
        assert path.read_bytes() == previous
        refresh(value, request)
        if problem == "grant":
            value._granted_scopes = [oauth.SCOPE]

    def consent(*args):
        if problem == "race":
            atomic(path, dict(candidate, token="other-worker"))
        return candidate

    with (
        patch.object(Credentials, "refresh", autospec=True, side_effect=grant),
        patch.object(cli, "consent", side_effect=consent) as flow,
    ):
        if problem:
            with pytest.raises((oauth.GmailError, TimeoutError)):
                cli.activate(shared, authorize=True)
            if problem == "race":
                assert json.loads(path.read_text())["token"] == "other-worker"
            else:
                assert path.read_bytes() == previous
            assert not (shared.candidate_intake_root / "mailbox.json").exists()
        else:
            cli.activate(shared, authorize=True)
            assert json.loads(path.read_text())["refresh_token"] == "replacement"
            assert oauth.inbox_configured(shared)
            assert Settings(shared).account() == shared.gmail_sender
            previous = path.read_bytes()
            cli.activate(shared, authorize=True)
            flow.assert_called_once()


def test_windows_plaintext_uses_same_locked_verified_refresh(plain):
    cfg, vault, api, client, path = plain
    original = vault.read(path)
    vault.persist(
        client,
        {
            "installed": dict(
                vault.read(client)["installed"], auth_uri=cli.AUTH, token_uri=oauth.TOKEN_URI
            )
        },
    )
    candidate = dict(original, scopes=list(oauth.SCOPES))
    with (
        patch.object(Credentials, "refresh", autospec=True, side_effect=refresh),
        patch.object(oauth, "profile_email", return_value=cfg.gmail_sender) as profile,
    ):
        api.attack = "rename"
        with pytest.raises(oauth.GmailError):
            oauth.replace_grant(cfg, lambda _: candidate)
        api.attack = None
        assert vault.read(path) == original
        oauth.replace_grant(cfg, lambda _: candidate)
        assert (
            oauth.credentials(cfg, shared=True).token
            == gmail.credentials(cfg).token
            == "new-access"
        )
        assert profile.call_count >= 3
    api.crypt.assert_not_called()


def test_loopback_consent_state_pkce_and_exact_grant(shared, monkeypatch):
    client = json.loads(shared.gmail_credentials_file.read_text())["installed"]
    connection = Mock()
    response = connection.getresponse.return_value
    response.status = 200
    response.read.return_value = json.dumps(
        dict(access_token="test", refresh_token="offline", scope=" ".join(oauth.SCOPES))
    ).encode()
    monkeypatch.setattr(http.client, "HTTPSConnection", lambda *args, **kwargs: connection)
    with ThreadPoolExecutor(1) as pool:

        def browser(url):
            host = urlsplit(url).netloc

            def get(path):
                c = http.client.HTTPConnection(host, timeout=4)
                c.request("GET", path)
                r = c.getresponse()
                r.read()
                c.close()
                return r

            def interact():
                first = get("/start")
                params = parse_qs(urlsplit(first.getheader("Location")).query)
                assert get("/?code=bad&state=wrong").status == 400
                assert get("/?code=right&state=" + params["state"][0]).status == 200
                return params

            browser.result = pool.submit(interact)

        monkeypatch.setattr(cli.webbrowser, "open", browser)
        grant = cli.consent(client, shared.gmail_sender, 0)
        params = browser.result.result()
    assert set(grant["scopes"]) == set(oauth.SCOPES) == set(params["scope"][0].split())
    assert set(params["prompt"][0].split()) == {"select_account", "consent"}
    assert params["access_type"] == ["offline"] and params["code_challenge_method"] == ["S256"]
    form = parse_qs(connection.request.call_args.args[2])
    assert form["code"] == ["right"] and params["redirect_uri"] == form["redirect_uri"]
    digest = hashlib.sha256(form["code_verifier"][0].encode()).digest()
    assert params["code_challenge"] == [base64.urlsafe_b64encode(digest).decode().rstrip("=")]


def test_profile_get_has_fixed_target_and_no_redirect_or_raw_error():
    with patch("http.client.HTTPSConnection") as conn:
        response = conn.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = b'{"emailAddress":"JOBS@example.test"}'
        assert oauth.profile_email("example") == "jobs@example.test"
        conn.assert_called_once_with("gmail.googleapis.com", timeout=oauth.TIMEOUT)
        conn.return_value.request.assert_called_once_with(
            "GET", "/gmail/v1/users/me/profile", headers={"Authorization": "Bearer example"}
        )
        response.status = 302
        with pytest.raises(oauth.GmailError):
            oauth.profile_email("example")
        response.read.assert_called_once()


def test_missing_windows_token_is_created_privately_after_verification(win_settings, vault):
    private, api, client, token = vault
    candidate = dict(private.read(token), scopes=list(oauth.SCOPES))
    private.persist(
        client,
        {
            "installed": dict(
                private.read(client)["installed"], auth_uri=cli.AUTH, token_uri=oauth.TOKEN_URI
            )
        },
    )
    private.store.remove(token.parent, token.name)
    with (
        patch.object(Credentials, "refresh", autospec=True, side_effect=refresh),
        patch.object(oauth, "profile_email", return_value=win_settings.gmail_sender),
    ):
        oauth.replace_grant(win_settings, lambda _: candidate)
        assert oauth.credentials(win_settings, shared=True).token == "new-access"
    assert all(b"new-access" not in data for data in api.files.values())


def test_different_mailbox_never_rebinds_existing_data(shared):
    inbox = Settings(shared)
    inbox_store.initialize(inbox)
    with inbox_store.connect(inbox) as db, db:
        db.execute("INSERT INTO gmail_sync_state VALUES (?, ?)", ("other@example.test", 1))
    with (
        patch.object(Credentials, "refresh") as refreshing,
        pytest.raises(Problem, match="binding"),
    ):
        cli.activate(shared, authorize=True)
    refreshing.assert_not_called()
    assert not inbox.binding.exists()


def test_invalid_refresh_cannot_replace_shared_token(shared):
    original = shared.gmail_token_file.read_bytes()

    def partial(value, request):
        refresh(value, request)
        value._granted_scopes = [oauth.READ_SCOPE]

    with (
        patch.object(Credentials, "refresh", autospec=True, side_effect=partial),
        pytest.raises(oauth.GmailError, match="permissions"),
    ):
        oauth.credentials(shared, shared=True, rejected="synthetic-access")
    assert shared.gmail_token_file.read_bytes() == original


@pytest.mark.parametrize("scope", oauth.SCOPES)
@pytest.mark.parametrize(
    "failure,code",
    [
        ("check", 15),
        ("denied", 18),
        ("partial", 21),
        ("wrong-account", 24),
        ("acl", 13),
        ("offline", 20),
        ("publication", 26),
        ("invalid-client", 32),
        ("scope-lost", 21),
        ("success", 0),
    ],
)
def test_windows_task_upgrade_and_sanitized_results(
    plain, tmp_path, monkeypatch, capsys, scope, failure, code
):
    cfg, private, api, client, token = plain
    cfg = cfg.model_copy(
        update=dict(
            gmail_credentials_file=client,
            gmail_token_file=token,
            candidate_intake_root=tmp_path.resolve() / "data",
            gmail_sender="jobs@jobmitra.com",
        )
    )
    # Legacy Desktop export uses the pinned Google endpoints with only ID and secret.
    original = dict(private.read(token), scopes=[scope])
    private.persist(token, original)
    before = dict(api.files)
    env = tmp_path / "private fixture.env"
    env.write_text("# no real settings\n")
    monkeypatch.setattr(cli, "get_settings", lambda: cfg)
    monkeypatch.setattr(
        oauth,
        "profile_email",
        Mock(
            return_value=(
                "other-private@example.test" if failure == "wrong-account" else cfg.gmail_sender
            )
        ),
    )
    if failure == "acl":
        api.attack = "everyone"
    if failure == "publication":
        api.attack = "rename"

    def consent(desktop, email, port):
        assert email == cfg.gmail_sender and port == 54321
        assert api.files == before
        if failure in ("denied", "offline"):
            raise cli.failure(failure)
        return dict(
            original,
            refresh_token="private-replacement",
            scopes=[scope] if failure == "partial" else list(oauth.SCOPES),
        )

    dialog = Mock(side_effect=consent)
    monkeypatch.setattr(cli, "consent", dialog)

    def verify(uri, method, body, **kwargs):
        # Use the real google-auth refresh logic, replacing only its HTTP call.
        assert api.files == before and uri == oauth.TOKEN_URI and method == "POST"
        form = parse_qs(body.decode())
        assert form["refresh_token"] == ["private-replacement"]
        assert set(form["scope"][0].split()) == set(oauth.SCOPES)
        if failure == "invalid-client":
            return Response(
                {"status": "400"}
            ), b'{"error":"invalid_client","error_description":"mock-secret"}'
        scopes = [scope] if failure == "scope-lost" else oauth.SCOPES
        return (
            Response({"status": "200"}),
            json.dumps(
                dict(access_token="verified-access", expires_in=3600, scope=" ".join(scopes))
            ).encode(),
        )

    mode = ["--check"] if failure == "check" else ["--authorize", "--port", "54321"]
    with patch("httplib2.Http.request", side_effect=verify) as refreshed:
        result = cli.main(["--env-file", str(env), *mode, "--task-id", "1" * 32])
    captured = capsys.readouterr()
    assert result == code, captured.err
    assert dialog.call_count == int(failure not in ("acl", "check"))
    assert refreshed.call_count == int(
        failure in ("success", "wrong-account", "publication", "invalid-client", "scope-lost")
    )
    for sensitive in (
        "mock-secret",
        "private-replacement",
        "other-private",
        "mock-refresh",
        str(env),
    ):
        assert sensitive not in captured.err + captured.out
    if result:
        assert f"[{code}]" in captured.err
        assert api.files == before
        assert not (cfg.candidate_intake_root / "mailbox.json").exists()
    else:
        assert private.read(token)["refresh_token"] == "private-replacement"
        assert set(private.read(token)["scopes"]) == set(oauth.SCOPES)
        assert Settings(cfg).account() == cfg.gmail_sender


@pytest.mark.parametrize(
    "args",
    [
        ["--check", "--authorize"],
        ["--port", "50001"],
        ["--task-id", "0" * 32],
        ["--authorize", "--port", "invalid-private"],
        ["--authorize", "--port", "65536"],
    ],
)
def test_invalid_task_arguments_never_look_like_a_missing_grant(args, capsys):
    with patch.object(cli, "get_settings") as config:
        assert cli.main(args) == 10
    config.assert_not_called()
    assert "invalid-private" not in capsys.readouterr().err


def test_cli_never_logs_raw_errors(shared, monkeypatch, capsys):
    monkeypatch.setattr(cli, "get_settings", lambda: shared)
    monkeypatch.setattr(
        cli,
        "activate",
        Mock(
            side_effect=oauth.GmailError(
                "sensitive OAuth response", reconnect=True, diagnostic="mailbox"
            )
        ),
    )
    assert cli.main(["--authorize"]) == 24
    error = capsys.readouterr().err
    assert "JOBMITRA_GMAIL_SENDER" in error and "sensitive" not in error
