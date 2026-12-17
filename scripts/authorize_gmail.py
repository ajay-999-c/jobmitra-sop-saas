"""One-time shared Gmail authorization. No delivery, imports or PostgreSQL access."""

import argparse
import base64
import hashlib
import http.client
import json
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
from jobmitra.modules.ats_v2.intake.inbound.config import Settings, atomic  # noqa: E402
from jobmitra.modules.email_studio import gmail_oauth as oauth  # noqa: E402
from jobmitra.modules.email_studio.gmail_service import validate_configuration  # noqa: E402

AUTH = "https://accounts.google.com/o/oauth2/v2/auth"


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
                    prompt="consent",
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
    if "error" in result or len(result.get("code", [])) != 1:
        raise oauth.GmailError("Consent cancelled or timed out.")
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
        if response.status != 200:
            raise oauth.GmailError("Consent could not be exchanged.")
        grant = json.loads(response.read(65536))
    finally:
        connection.close()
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
        raise oauth.GmailError("Enable Gmail in the service configuration.")
    validate_configuration(cfg)
    inbox = Settings(cfg)
    with inbox.exclusive():
        inbox.verify(inbox.expected)
        store.initialize(inbox)
        try:
            oauth.credentials(cfg, shared=True, force_refresh=True)
        except oauth.GmailError as error:
            if not error.reconnect or not authorize:
                raise
            oauth.replace_grant(cfg, lambda client: consent(client, cfg.gmail_sender, port))
        # Bind only a verified account. Never overwrite an existing mailbox.
        if not inbox.account():
            atomic(inbox.binding, {"mailbox": inbox.expected})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--authorize", action="store_true", help="Allow browser consent if needed")
    parser.add_argument("--port", type=int, default=0, help="Loopback port for Windows helper")
    parser.add_argument("--env-file", type=Path)
    args = parser.parse_args()
    try:
        if sys.platform == "win32" and args.authorize and not args.port:
            raise ValueError
        if args.env_file:
            from dotenv import load_dotenv

            load_dotenv(args.env_file)
        activate(get_settings(), authorize=args.authorize, port=args.port)
    except oauth.GmailError as exc:
        print(exc.reason, file=sys.stderr)
        return 2 if exc.reconnect else 1
    except Exception:
        print(
            "Gmail check failed. Check service settings, private storage and consent.",
            file=sys.stderr,
        )
        return 1
    print("Verified Gmail sender, send and read-only access. No mail sent or imported.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
