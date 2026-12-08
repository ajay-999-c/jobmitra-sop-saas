"""Opt-in text compression using Starlette, with representation-safe validators.

Authentication, writes, document downloads, ranges and cookie-setting responses
are excluded. Weak ETags describe the same semantic content across encodings.
Private JSON/HTML never acquires public caching as a side effect of compression.
"""

from starlette.datastructures import Headers, MutableHeaders
from starlette.middleware.gzip import GZipMiddleware

TEXT_TYPES = {
    "application/json",
    "text/html",
    "text/css",
    "text/javascript",
    "application/javascript",
}


class TextCompression:
    def __init__(self, app, enabled=False, minimum_size=512, compresslevel=4):
        self.app = app
        self.enabled = enabled
        self.gzip = GZipMiddleware(
            self.guarded_app, minimum_size=minimum_size, compresslevel=compresslevel
        )

    async def guarded_app(self, scope, receive, send):
        async def guarded_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                media_type = headers.get("content-type", "").split(";")[0].strip().lower()
                allowed = (
                    message["status"] in {200, 304}
                    and media_type in TEXT_TYPES
                    and "set-cookie" not in headers
                    and "content-disposition" not in headers
                )
                if not allowed and "content-encoding" not in headers:
                    headers["Content-Encoding"] = "identity"
                if "etag" in headers and not headers["etag"].startswith("W/"):
                    headers["ETag"] = "W/" + headers["etag"]
                if "accept-encoding" not in headers.get("vary", "").lower():
                    headers.add_vary_header("Accept-Encoding")
                if media_type in {"application/json", "text/html"}:
                    headers["Cache-Control"] = (
                        "private, no-store" if message["status"] != 304 else "private, no-cache"
                    )
            await send(message)

        await self.app(scope, receive, guarded_send)

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        excluded = any(
            word in path
            for word in (
                "/download",
                "/preview",
                "/access",
                "/gmail/",
                "email-context",
                "email-draft-context",
                "/remote/",
            )
        )
        headers = Headers(scope=scope) if scope["type"] == "http" else {}
        if (
            not self.enabled
            or scope["type"] != "http"
            or scope.get("method") not in {"GET", "HEAD"}
            or excluded
            or "range" in headers
            or not path.startswith(("/api/", "/workspace-v12", "/static/ats-v2/"))
        ):
            await self.app(scope, receive, send)
            return
        gzip_allowed = False
        for value in headers.get("accept-encoding", "").split(","):
            parts = [part.strip().lower() for part in value.split(";")]
            if parts[0] == "gzip":
                try:
                    gzip_allowed = all(
                        float(part.split("=", 1)[1]) > 0
                        for part in parts[1:]
                        if part.startswith("q=")
                    )
                except ValueError:
                    gzip_allowed = False
        # Upstream validators predate compression and compare strong canonical
        # tags. A weak conditional GET has the same semantics for this content.
        scope = dict(scope)
        scope["headers"] = [
            (k, v.replace(b'W/"', b'"') if k.lower() == b"if-none-match" else v)
            for k, v in scope["headers"]
        ]

        if not gzip_allowed:
            scope["headers"] = [
                (k, v) for k, v in scope["headers"] if k.lower() != b"accept-encoding"
            ]

        async def final_send(message):
            if message["type"] == "http.response.start":
                outgoing = MutableHeaders(scope=message)
                if outgoing.get("content-encoding") == "identity":
                    del outgoing["content-encoding"]
            await send(message)

        await self.gzip(scope, receive, final_send)
