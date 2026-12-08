"""Compression must preserve security boundaries and conditional GET semantics."""

import pytest
from fastapi import FastAPI, Request
from fastapi.responses import Response
from fastapi.testclient import TestClient

from jobmitra.core.compression import TextCompression


@pytest.fixture
def client():
    app = FastAPI()
    app.add_middleware(TextCompression, enabled=True)

    @app.api_route("/api/{path:path}", methods=["GET", "POST", "HEAD"])
    def content(path: str, request: Request):
        media = request.query_params.get("type", "application/json")
        headers = {"ETag": '"canonical"'}
        if request.query_params.get("cookie"):
            headers["Set-Cookie"] = "session=private; Secure; HttpOnly"
        if request.query_params.get("attachment"):
            headers["Content-Disposition"] = "attachment; filename=document.pdf"
        if request.headers.get("If-None-Match") == '"canonical"':
            return Response(status_code=304, headers=headers)
        return Response(b"x" * 8192, media_type=media, headers=headers)

    return TestClient(app)


@pytest.mark.parametrize(
    "media",
    ["application/json", "text/html", "text/css", "text/javascript", "application/javascript"],
)
def test_text_compression_and_weak_validator(client, media):
    r = client.get("/api/read", params={"type": media}, headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.content == b"x" * 8192
    assert r.headers["content-encoding"] == "gzip"
    assert int(r.headers["content-length"]) < 100
    assert r.headers["etag"] == 'W/"canonical"'
    assert "Accept-Encoding" in r.headers["vary"]
    identity = client.get(
        "/api/read", params={"type": media}, headers={"Accept-Encoding": "identity"}
    )
    assert identity.content == r.content and "content-encoding" not in identity.headers
    assert identity.headers["etag"] == r.headers["etag"]
    cached = client.get(
        "/api/read",
        params={"type": media},
        headers={"If-None-Match": r.headers["etag"], "Accept-Encoding": "gzip"},
    )
    assert cached.status_code == 304 and cached.content == b""
    assert cached.headers["etag"] == r.headers["etag"]
    assert "Accept-Encoding" in cached.headers["vary"]
    if media in {"application/json", "text/html"}:
        assert r.headers["cache-control"] == "private, no-store"


@pytest.mark.parametrize(
    "path",
    [
        "/api/file/download",
        "/api/gmail/status",
        "/api/access",
        "/api/email-draft-context/1",
        "/api/read?type=application/pdf",
        "/api/read?type=application/zip",
        "/api/read?attachment=1",
        "/api/read?cookie=1",
    ],
)
def test_documents_secrets_and_cookie_responses_excluded(client, path):
    assert "content-encoding" not in client.get(path, headers={"Accept-Encoding": "gzip"}).headers


def test_writes_and_range_requests_are_excluded(client):
    assert "content-encoding" not in client.post("/api/read").headers
    assert (
        "content-encoding" not in client.get("/api/read", headers={"Range": "bytes=0-12"}).headers
    )


def test_gzip_explicitly_disallowed(client):
    r = client.get("/api/read", headers={"Accept-Encoding": "gzip;q=0, identity"})
    assert "content-encoding" not in r.headers


def test_compression_is_disabled_unless_explicitly_enabled():
    app = FastAPI()
    app.add_middleware(TextCompression)

    @app.get("/api/read")
    def read():
        return Response(b"x" * 8192, media_type="application/json", headers={"ETag": '"strong"'})

    response = TestClient(app).get("/api/read", headers={"Accept-Encoding": "gzip"})
    assert "content-encoding" not in response.headers
    assert response.headers["etag"] == '"strong"'
