"""Optional Access-JWT ingress; direct Office LAN policy remains independent.

Only the ingress can attach the in-process proof. Headers, cookies and loopback
addresses alone never establish it. Cloudflare Quick Tunnel sessions are not
Access application JWTs. The isolated pilot authenticates separately.
"""

import asyncio
import ipaddress
import json
import logging
import re
import socket
import threading
import time
import urllib.request
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from urllib.parse import urlsplit

from starlette.responses import JSONResponse

_PROOF = object()
_PILOT = object()
_STATE = "jobmitra_remote_access_proof"
log = logging.getLogger(__name__)


def verified(scope):
    return scope.get("state", {}).get(_STATE) is _PROOF or pilot_verified(scope)


def pilot_verified(scope):
    return scope.get("state", {}).get(_STATE) is _PILOT


@dataclass(frozen=True)
class RemotePolicy:
    enabled: bool = False
    port: int = 8010
    origin: str = ""
    issuer: str = ""
    audience: str = ""
    emails: frozenset = frozenset()

    @classmethod
    def from_settings(cls, settings):
        if not settings.remote_access_enabled:
            return cls()
        if not settings.office_lan_enabled or settings.unified_v12_local_direct_editing:
            raise RuntimeError("Remote Access requires Office LAN mode, not local direct editing.")
        origin, issuer = settings.remote_access_origin, settings.remote_access_issuer
        public = urlsplit(origin)
        if (
            not re.fullmatch(r"https://[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", origin)
            or not public.hostname
            or "." not in public.hostname
            or public.hostname.endswith((".trycloudflare.com", ".localhost", ".local"))
            or any(not part or len(part) > 63 for part in public.hostname.split("."))
        ):
            raise RuntimeError(
                "Remote Access requires one stable public HTTPS origin (no path/port)."
            )
        try:
            ipaddress.ip_address(public.hostname)
        except ValueError:
            pass
        else:
            raise RuntimeError("Remote Access origin must be a public hostname, not an IP.")
        if not re.fullmatch(r"https://[a-z0-9][a-z0-9-]*\.cloudflareaccess\.com", issuer):
            raise RuntimeError("Remote Access requires the exact HTTPS Cloudflare team issuer.")
        if not re.fullmatch(r"[a-f0-9]{64}", settings.remote_access_audience):
            raise RuntimeError(
                "Remote Access requires the Access application's 64-character AUD tag."
            )
        emails = frozenset(e.strip().lower() for e in settings.remote_access_emails.split(","))
        if not emails or any(
            len(e) > 254
            or not re.fullmatch(r"[a-z0-9.!#$%&'+/=?^_`{|}~-]+@[a-z0-9.-]+\.[a-z]{2,}", e)
            for e in emails
        ):
            raise RuntimeError(
                "Remote Access requires explicit employee email addresses (no wildcards)."
            )
        return cls(
            True,
            settings.remote_access_port,
            origin,
            issuer,
            settings.remote_access_audience,
            emails,
        )


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class AccessVerifier:
    """Pinned HTTPS certificates, bounded cache/fetch and fixed RS256 validation."""

    def __init__(self, policy):
        self.policy = policy
        self.keys = {}
        self.fetched = 0.0
        self.attempted = float("-inf")
        self.lock = threading.Lock()

    def _certificates(self, kid):
        with self.lock:
            now = time.monotonic()
            if kid in self.keys and now - self.fetched < 300:
                return self.keys
            # Unknown kids cannot force an outbound request on every incoming request.
            if now - self.attempted < 30:
                raise ValueError("Access keys temporarily unavailable")
            self.attempted = now
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
            with opener.open(self.policy.issuer + "/cdn-cgi/access/certs", timeout=5) as response:
                raw = response.read(128 * 1024 + 1)
            if len(raw) > 128 * 1024:
                raise ValueError("Access key response exceeds limit")
            rows = json.loads(raw)["public_certs"]
            if not isinstance(rows, list) or not 1 <= len(rows) <= 16:
                raise ValueError("Invalid Access key response")
            keys = {r["kid"]: r["cert"] for r in rows}
            if len(keys) != len(rows) or any(
                not isinstance(k, str) or not isinstance(v, str) for k, v in keys.items()
            ):
                raise ValueError("Invalid Access certificates")
            self.keys, self.fetched = keys, now
            return keys

    def verify(self, token):
        from google.auth import jwt

        header = jwt.decode_header(token)
        kid = header.get("kid")
        if (
            header.get("alg") != "RS256"
            or not isinstance(kid, str)
            or not 1 <= len(kid) <= 128
            or any(k in header for k in ("jku", "jwk", "x5u", "crit"))
        ):
            raise ValueError("Unsupported Access assertion")
        # google-auth verifies the signature, iat and exp. Access uses array AUDs,
        # so issuer/audience/nbf and identity are explicitly checked after verification.
        claims = jwt.decode(token, certs=self._certificates(kid), verify=True)
        now = time.time()
        if (
            claims.get("iss") != self.policy.issuer
            or not isinstance(claims.get("aud"), list)
            or self.policy.audience not in claims["aud"]
            or claims.get("type") != "app"
            or not isinstance(claims.get("sub"), str)
            or not claims["sub"]
            or any(type(claims.get(k)) is not int for k in ("iat", "exp", "nbf"))
            or not claims["iat"] <= now < claims["exp"]
            or claims["nbf"] > now
            or claims["exp"] <= claims["iat"]
            or not isinstance(claims.get("email"), str)
            or claims["email"].lower() not in self.policy.emails
        ):
            raise ValueError("Invalid or unauthorized Access identity")
        return claims["email"].lower()


def check_boundary(scope, port, origin):
    peer, server = scope.get("client"), scope.get("server")
    if not (
        peer
        and server
        and ipaddress.ip_address(peer[0]).is_loopback
        and ipaddress.ip_address(server[0]).is_loopback
        and server[1] == port
    ):
        raise ValueError("Not the private ingress")
    headers = scope.get("headers", [])

    def values(name):
        return [v.decode("latin1") for k, v in headers if k.lower() == name]

    if values(b"host") != [urlsplit(origin).netloc]:
        raise ValueError("Incorrect public host")
    # Global remote CSRF boundary supplements existing per-route checks.
    origins = values(b"origin")
    if origins and origins != [origin]:
        raise ValueError("Cross-origin request")
    if scope["type"] == "websocket" or scope.get("method") not in {
        "GET",
        "HEAD",
        "OPTIONS",
    }:
        if origins != [origin] or values(b"x-jobmitra-ui") != ["1"]:
            raise ValueError("Use the remote application's same-origin UI")
    return values


class RemoteIngress:
    def __init__(self, app, policy, verifier=None):
        self.app, self.policy = app, policy
        self.verifier = verifier or AccessVerifier(policy)

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return  # This listener never runs an application lifespan.
        try:
            if not self.policy.enabled:
                raise ValueError("Disabled")
            values = check_boundary(scope, self.policy.port, self.policy.origin)
            tokens = values(b"cf-access-jwt-assertion")
            if len(tokens) != 1 or not 1 <= len(tokens[0]) <= 16384:
                raise ValueError("Missing or ambiguous Access assertion")
            email = await asyncio.to_thread(self.verifier.verify, tokens[0])
        except Exception:
            # Do not log assertion/cookie/email/exception text or return provider details.
            log.warning("Remote Access request rejected (identity, ingress or origin validation)")
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
                return
            return await JSONResponse(
                {"detail": "Remote Access requires a valid authorized Cloudflare Access session."},
                status_code=403,
                headers={"Cache-Control": "no-store"},
            )(scope, receive, send)
        await forward(self.app, scope, receive, send, email, _PROOF)


async def forward(app, scope, receive, send, email, proof, audit=None):
    headers = scope["headers"]
    cleaned = [
        (k, v)
        for k, v in headers
        if not (
            (proof is _PILOT and k.lower() == b"cookie")
            or k.lower().startswith((b"x-forwarded-", b"cf-", b"tailscale-"))
            or k.lower() in {b"forwarded", b"x-real-ip", b"true-client-ip"}
        )
    ]
    # Reconstruct from configured origin, never forwarded values. Keep original
    # peer for diagnostics; it is not authorization evidence for OfficePolicy.
    remote = dict(
        scope,
        scheme="wss" if scope["type"] == "websocket" else "https",
        headers=cleaned,
        state={**scope.get("state", {}), _STATE: proof, "remote_access_email": email},
    )
    remote["state"].pop("jobmitra_office_lan_verified", None)

    async def private_send(message):
        if message["type"] == "http.response.start":
            if audit:
                route = getattr(remote.get("route"), "path", "unmatched")
                audit(scope["method"] + " " + route, message["status"])
            headers_out = [
                (k, v)
                for k, v in message.get("headers", [])
                if k.lower() not in {b"cache-control", b"referrer-policy"}
                and not (proof is _PILOT and k.lower() == b"set-cookie")
            ]
            message = {
                **message,
                "headers": headers_out
                + [
                    (b"cache-control", b"private, no-store"),
                    (b"referrer-policy", b"no-referrer"),
                ],
            }
        await send(message)

    await app(remote, receive, private_send)


@asynccontextmanager
async def listener(app, policy):
    """One extra socket, same app/state/pools; no duplicate startup or scheduler."""
    cfg = getattr(getattr(app, "state", None), "settings", None)
    if getattr(cfg, "tailscale_enabled", False) is True:
        from .tailscale import TailscaleIngress

        try:
            ingress = TailscaleIngress(app, cfg)
        except (ValueError, RuntimeError):
            log.error("Invalid Tailscale settings or conflicting ingress. Remote access disabled.")
            yield
            return
    elif getattr(cfg, "quick_pilot_enabled", False) is True:
        from .quick_pilot import Pilot

        try:
            ingress = Pilot(app, cfg)
        except (RuntimeError, ValueError):
            log.error("Invalid pilot configuration. Remote access is disabled.")
            yield
            return
    elif policy.enabled:
        ingress = RemoteIngress(app, policy)
    else:
        yield
        return
    import uvicorn

    class IngressServer(uvicorn.Server):
        @contextmanager
        def capture_signals(self):
            yield  # The outer NSSM/Uvicorn process owns shutdown signals.

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    task = None
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(("127.0.0.1", policy.port))
        except OSError:
            if policy.enabled:
                raise
            log.error("Pilot port unavailable. Remote access is disabled.")
            yield
            return
        sock.listen(128)
        sock.setblocking(False)
        server = IngressServer(
            uvicorn.Config(
                ingress,
                host="127.0.0.1",
                port=policy.port,
                lifespan="off",
                log_config=None,
                proxy_headers=False,
                forwarded_allow_ips="",
                access_log=False,
                server_header=False,
                timeout_graceful_shutdown=10,
            )
        )
        task = asyncio.create_task(server.serve(sockets=[sock]))
        for _ in range(500):
            if server.started:
                break
            if task.done():
                await task
                raise RuntimeError("Remote ingress failed to start")
            await asyncio.sleep(0.01)
        else:
            raise RuntimeError("Remote ingress startup timed out")
        log.info("Remote Access ingress ready on 127.0.0.1:%s", policy.port)
        yield
    finally:
        try:
            if task:
                server.should_exit = True
                try:
                    await asyncio.wait_for(asyncio.shield(task), timeout=12)
                except TimeoutError:
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        finally:
            sock.close()
