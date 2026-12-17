"""One-time shared Gmail authorization. No delivery, imports or PostgreSQL access."""

import argparse
import base64
import hashlib
import http.client
import json
import re
import secrets
import socket
import sys
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from jobmitra.core.config import get_settings  # noqa: E402
from jobmitra.modules.ats_v2.intake.inbound import store  # noqa: E402
from jobmitra.modules.ats_v2.intake.inbound.config import Problem, Settings, atomic  # noqa: E402
from jobmitra.modules.email_studio import gmail_oauth as oauth  # noqa: E402
from jobmitra.modules.email_studio.gmail_service import validate_configuration  # noqa: E402

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
ERRORS = json.loads(Path(__file__).with_name("gmail_authorization_errors.json").read_text("utf-8"))


def failure(key):
    return oauth.GmailError(ERRORS[key][1], diagnostic=key)


class Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally prints raw arguments and exits 2, also a Windows launch error.
        raise failure("arguments")


def consent(client, email, port):
    """Desktop loopback flow. No browser as SYSTEM, callback logs or secret files."""
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    result = {}

    class Handler(BaseHTTPRequestHandler):
        timeout = 4

        def log_message(self, *args):
            pass  # The query contains a short-lived authorization code.

        def do_GET(self):
            url = urlsplit(self.path)
            params = parse_qs(url.query)
            if self.headers.get("Host") != host:
                self.send_error(400)
                return
            if self.path == "/start":
                self.send_response(302)
                self.send_header("Location", authorization)
            elif url.path == "/" and params.get("state") == [state]:
                result.update(params)
                self.send_response(200)
            else:
                self.send_error(400)
                return
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                b"Return to the terminal to check verification. You can close this tab."
            )

    with HTTPServer(("127.0.0.1", port), Handler, bind_and_activate=False) as server:
        server.allow_reuse_address = False
        if sys.platform == "win32":
            server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        server.server_bind()
        server.server_activate()
        server.timeout = 1
        host = f"127.0.0.1:{server.server_port}"
        redirect = f"http://{host}/"
        authorization = (
            AUTH
            + "?"
            + urlencode(
                dict(
                    client_id=client["client_id"],
                    redirect_uri=redirect,
                    response_type="code",
                    scope=" ".join(oauth.SCOPES),
                    state=state,
                    prompt="select_account consent",
                    access_type="offline",
                    login_hint=email,
                    code_challenge=challenge.decode().rstrip("="),
                    code_challenge_method="S256",
                )
            )
        )
        if not port:
            print("Open " + redirect + "start on this computer.")
            webbrowser.open(redirect + "start")
        deadline = time.monotonic() + 300
        while not result and time.monotonic() < deadline:
            server.handle_request()
    if not result:
        raise failure("timeout")
    if "error" in result or len(result.get("code", [])) != 1:
        raise failure("denied")
    connection = http.client.HTTPSConnection("oauth2.googleapis.com", timeout=oauth.TIMEOUT)
    try:
        body = urlencode(
            dict(
                client_id=client["client_id"],
                client_secret=client["client_secret"],
                code=result["code"][0],
                code_verifier=verifier,
                redirect_uri=redirect,
                grant_type="authorization_code",
            )
        )
        connection.request(
            "POST", "/token", body, {"Content-Type": "application/x-www-form-urlencoded"}
        )
        response = connection.getresponse()
        data = response.read(65536)
        if response.status != 200:
            try:
                reason = json.loads(data).get("error")
            except (ValueError, AttributeError):
                reason = None
            if reason == "invalid_client":
                raise failure("client_rejected")
            if reason == "invalid_grant":
                raise failure("token_invalid")
            raise failure("exchange")
        grant = json.loads(data)
    except (http.client.HTTPException, OSError):
        raise failure("network") from None
    except ValueError:
        raise failure("token_response") from None
    finally:
        connection.close()
    if not isinstance(grant, dict) or not grant.get("access_token"):
        raise failure("token_response")
    if not grant.get("refresh_token"):
        raise failure("offline")
    if not isinstance(grant.get("scope"), str) or set(grant["scope"].split()) != set(oauth.SCOPES):
        raise failure("permissions")
    return dict(
        client_id=client["client_id"],
        client_secret=client["client_secret"],
        token_uri=oauth.TOKEN_URI,
        refresh_token=grant["refresh_token"],
        token=grant["access_token"],
        scopes=grant["scope"].split(),
    )


def activate(cfg, *, authorize=False, port=0):
    if not cfg.gmail_enabled:
        raise failure("disabled")
    try:
        validate_configuration(cfg)
    except oauth.GmailError:
        raise failure("configuration") from None
    inbox = Settings(cfg)
    with inbox.exclusive():
        inbox.verify(inbox.expected)
        store.initialize(inbox)
        # An existing one-scope grant cannot acquire a new permission by refreshing.
        # Inspect it offline, then go straight to interactive consent when requested.
        needs_consent = oauth.needs_consent(cfg)
        if not needs_consent:
            try:
                oauth.credentials(cfg, shared=True, force_refresh=True)
            except oauth.GmailError as exc:
                if not authorize or exc.diagnostic not in {
                    "required",
                    "token_invalid",
                    "permissions",
                    "mailbox",
                    "profile_rejected",
                }:
                    raise
                needs_consent = True
        if needs_consent:
            if not authorize:
                raise failure("required")

            def interactive(client):
                try:
                    return consent(client, cfg.gmail_sender, port)
                except OSError:
                    raise failure("listener") from None

            oauth.replace_grant(cfg, interactive)
        # Bind only a verified account. Never overwrite an existing mailbox.
        if not inbox.account():
            try:
                atomic(inbox.binding, {"mailbox": inbox.expected})
            except (OSError, Problem):
                raise failure("binding") from None


def run(argv):
    parser = Parser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--authorize", action="store_true", help="Allow browser consent if needed")
    mode.add_argument("--check", action="store_true", help="Verify only, never open a browser")
    parser.add_argument("--port", type=int, default=0, help="Loopback port for Windows helper")
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--task-id", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.task_id is not None and (
        not re.fullmatch("[0-9a-f]{32}", args.task_id) or not (args.authorize or args.check)
    ):
        raise failure("arguments")
    if args.port and (not args.authorize or not 1024 <= args.port <= 65535):
        raise failure("arguments")
    if sys.platform == "win32" and args.authorize and not args.port:
        raise failure("arguments")
    try:
        if args.env_file:
            from dotenv import load_dotenv

            if not args.env_file.is_file():
                raise failure("configuration")
            load_dotenv(args.env_file)
        cfg = get_settings()
    except Exception:
        raise failure("configuration") from None
    activate(cfg, authorize=args.authorize, port=args.port)


def main(argv=None):
    try:
        run(argv)
    except oauth.GmailError as exc:
        key = exc.diagnostic or "storage"
    except (Problem, OSError):
        key = "intake"
    except Exception:
        key = "unexpected"
    else:
        print("Verified Gmail sender, send and read-only access. No mail sent or imported.")
        return 0
    code, message = ERRORS.get(key, ERRORS["unexpected"])
    print(f"Gmail authorization failed [{code}] {message}", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
