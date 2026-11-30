"""Review the shipped setup's actual embedded code with simulated Windows I/O.

No native Windows claims, service actions, real OAuth calls or database connections.
"""

import ast
import importlib.util
import io
import json
import re
from datetime import datetime
from pathlib import Path, PureWindowsPath
from unittest.mock import patch

import pytest
from test_gmail_windows import FakeSecrets

from jobmitra.core.config import Settings
from jobmitra.modules.email_studio import gmail_service as gmail
from jobmitra.modules.email_studio import gmail_windows as windows

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = (ROOT / "scripts/setup_windows_gmail.ps1").read_text()
BOOTSTRAP = re.search(r"\$script:bootstrap = @'\n(.*?)\n'@", SCRIPT, re.S)[1]
BOOTSTRAP_AST = ast.parse(BOOTSTRAP)
BODY = next(n.body for n in BOOTSTRAP_AST.body if isinstance(n, ast.Try))


def embedded_stage(start, end):
    def index(stage):
        return next(
            i
            for i, node in enumerate(BODY)
            if isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Constant)
            and node.value.value == stage
        )

    return compile(
        ast.Module(body=BODY[index(start) : index(end)], type_ignores=[]),
        "embedded-windows-setup",
        "exec",
    )


@pytest.fixture
def enrollment(monkeypatch):
    api = FakeSecrets()
    monkeypatch.setattr(windows, "Native", lambda: api)
    monkeypatch.setattr("sys.platform", "win32")
    vault = windows.Vault()
    root = PureWindowsPath("D:/JobmitraData/secrets/gmail")
    payload = {
        "client": str(root / "gmail_credentials.dpapi.json"),
        "token": str(root / "gmail_token.dpapi.json"),
        "source_client": str(root / "gmail_credentials.json"),
        "source_token": str(root / "gmail_token.json"),
    }
    client = {"installed": {"client_id": "mock-client", "client_secret": "mock-secret"}}
    token = {
        **client["installed"],
        "token": "mock-access",
        "refresh_token": "mock-refresh",
        "token_uri": gmail.TOKEN_URI,
        "scopes": [gmail.SCOPE],
        "expiry": "2099-01-01T00:00:00Z",
    }
    for key, value in (("source_client", client), ("source_token", token)):
        path = PureWindowsPath(payload[key])
        vault.store.publish(path.parent, path.name, json.dumps(value).encode())
    sources = dict(api.files)
    settings = Settings(
        _env_file=None,
        db_host="unused",
        db_name="unused",
        db_user="unused",
        db_password="unused",
        ats_v2_enabled=True,
        unified_v12_enabled=True,
        office_lan_enabled=True,
        office_lan_cidrs="192.168.1.0/24",
        gmail_enabled=False,
        gmail_deployment="windows_office",
        gmail_mode="live",
        gmail_sender="jobmitra@gmail.com",
        gmail_credentials_file=payload["client"],
        gmail_token_file=payload["token"],
    )
    spec = importlib.util.spec_from_file_location(
        "setup_existing_helper", ROOT / "scripts/protect_windows_gmail.py"
    )
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)

    class FakePath(PureWindowsPath):
        def exists(self):
            return any(key.endswith("\\" + self.name) for key in api.files)

    namespace = {
        "Path": FakePath,
        "p": payload,
        "helper": helper,
        "s": settings,
        "vault": vault,
        "client_value": client,
        "token_value": token,
        "gmail": gmail,
        "json": json,
        "uuid": __import__("uuid"),
        "recovery": None,
    }
    requirement = next(
        n for n in BOOTSTRAP_AST.body if isinstance(n, ast.FunctionDef) and n.name == "require"
    )
    exec(
        compile(
            ast.Module(body=[requirement], type_ignores=[]), "setup-require", "exec", optimize=2
        ),
        namespace,
    )
    return namespace, api, sources


@pytest.mark.parametrize("mask", [0, 1, 2, 3])
def test_enrollment_and_partial_retry_never_replace_outputs_or_raw_sources(enrollment, mask):
    ns, api, sources = enrollment
    for bit, key, value in ((1, "client", ns["client_value"]), (2, "token", ns["token_value"])):
        if mask & bit:
            ns["vault"].publish(ns["p"][key], value)
    before = dict(api.files)
    code = embedded_stage("non-overwriting enrollment", "encrypted persistence probe")
    exec(code, ns)
    assert all(api.files[key] == value for key, value in before.items())
    assert all(api.files[key] == value for key, value in sources.items())
    assert ns["helper"].run(ns["s"])["status"] == "PASS"
    complete = dict(api.files)
    exec(code, ns)
    assert api.files == complete


@pytest.mark.parametrize("key", ["client", "token"])
def test_incompatible_existing_output_stops_without_overwrite(enrollment, key):
    ns, api, _ = enrollment
    bad = (
        {"installed": {"client_id": "other", "client_secret": "other"}}
        if key == "client"
        else {**ns["token_value"], "client_id": "other"}
    )
    ns["vault"].publish(ns["p"][key], bad)
    before = dict(api.files)
    with pytest.raises((RuntimeError, gmail.GmailError)):
        exec(embedded_stage("non-overwriting enrollment", "encrypted persistence probe"), ns)
    assert api.files == before


@pytest.mark.parametrize("failure", [None, "oauth", "persistence"])
def test_forced_refresh_no_send_and_encrypted_recovery(enrollment, failure):
    ns, api, sources = enrollment
    exec(embedded_stage("non-overwriting enrollment", "encrypted persistence probe"), ns)
    token_before = ns["vault"].read(ns["p"]["token"])

    def refresh(value, request):
        if failure == "oauth":
            raise ValueError("mock-sensitive-response-must-not-be-printed")
        value.token = "mock-fresh-access"
        value.expiry = datetime(2099, 1, 1)
        if failure == "persistence":
            api.attack = "rename"

    code = embedded_stage("OAuth refresh verification", "final read-only validation")
    with (
        patch(
            "google.oauth2.credentials.Credentials.refresh", autospec=True, side_effect=refresh
        ) as oauth,
        patch("googleapiclient.discovery.build") as send_api,
    ):
        if failure:
            with pytest.raises((ValueError, gmail.GmailError, OSError)):
                exec(code, ns)
        else:
            exec(code, ns)
        oauth.assert_called_once()  # Even an unexpired input must prove refresh works.
        send_api.assert_not_called()
    assert all(api.files[key] == value for key, value in sources.items())
    assert all(b"mock-fresh-access" not in blob for blob in api.files.values())
    if failure:
        assert ns["vault"].read(ns["p"]["token"]) == token_before
        if failure == "persistence":
            assert ns["vault"].read(ns["recovery"])["token"] == "mock-fresh-access"
    else:
        assert ns["vault"].read(ns["p"]["token"])["token"] == "mock-fresh-access"
        assert ns["recovery"] is None
        assert not any("gmail-refresh-recovery-" in key for key in api.files)


def test_disposable_probe_cleans_only_its_own_file(enrollment):
    ns, api, _ = enrollment
    before = dict(api.files)
    exec(embedded_stage("encrypted persistence probe", "OAuth refresh verification"), ns)
    assert api.files == before


@pytest.mark.parametrize("change", [False, True])
def test_actual_env_verifier_rejects_changes_to_non_gmail_settings(change, monkeypatch, capsys):
    verifier = re.search(r"\$verify = Invoke-Python @'\n(.*?)\n'@", SCRIPT, re.S)[1]
    before = 'JOBMITRA_DB_PASSWORD="mock#private"\nJOBMITRA_GMAIL_ENABLED=true\n'
    after = before.replace("true", "false")
    if change:
        after = after.replace("mock#private", "changed")
    monkeypatch.setattr(
        "sys.stdin",
        io.StringIO(
            json.dumps({"before": before, "after": after, "managed": ["JOBMITRA_GMAIL_ENABLED"]})
        ),
    )
    if change:
        with pytest.raises(SystemExit):
            exec(verifier, {})
        assert not capsys.readouterr().out
    else:
        exec(verifier, {})
        assert capsys.readouterr().out.strip() == "UNCHANGED_NON_GMAIL_CONFIG"


def test_bootstrap_compiles_and_failure_report_contains_no_exception_body():
    compile(BOOTSTRAP_AST, "system-bootstrap", "exec")
    handler = next(n for n in BOOTSTRAP_AST.body if isinstance(n, ast.Try)).handlers[0]
    ns = {"e": ValueError("never-expose-private-response"), "stage": "mock", "recovery": None}
    captured = []
    ns["report"] = lambda value, code: captured.append((value, code))
    exec(compile(ast.Module(body=handler.body, type_ignores=[]), "sanitized-report", "exec"), ns)
    assert captured[0][0]["exception_type"] == "ValueError"
    assert "never-expose" not in json.dumps(captured)
