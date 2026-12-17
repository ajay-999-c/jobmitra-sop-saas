"""Phase 1 offline fixtures exercised against the integrated sync service."""

import base64
import json
import os
from dataclasses import replace
from unittest.mock import MagicMock

import pytest
from google.oauth2.credentials import Credentials
from googleapiclient.errors import HttpError
from httplib2 import Response

from jobmitra.core.config import Settings as AppSettings
from jobmitra.modules.ats_v2.intake.inbound import gmail, store, sync
from jobmitra.modules.ats_v2.intake.inbound.config import Problem, Settings, atomic, read
from jobmitra.modules.ats_v2.intake.inbound.gmail import Gmail
from jobmitra.modules.email_studio import gmail_oauth as oauth

H = 3600000

END = 1800000000123

MAIL = "jobs@example.test"

PDF = b"%PDF-1.4\nexample\n%%EOF"


def encoded(data):
    return {"data": base64.urlsafe_b64encode(data).decode().rstrip("="), "size": len(data)}


def header(name, value):
    return {"name": name, "value": value}


def file(aid, name="cv.pdf", key=None):
    return {
        "partId": key or aid,
        "filename": name,
        "mimeType": "application/pdf",
        "body": {"attachmentId": aid, "size": len(PDF)},
    }


def msg(mid="a", when=END, parts=None, labels=None):
    return {
        "id": mid,
        "threadId": "one",
        "internalDate": str(when),
        "labelIds": labels or [],
        "payload": {
            "mimeType": "multipart/mixed",
            "headers": [
                header("From", "Aditi <aditi@example.test>"),
                header("Message-ID", "<id@example.test>"),
            ],
            "parts": parts or [{"mimeType": "text/plain", "body": encoded(b"Hello candidate")}],
        },
    }


class Fake:
    def __init__(self):
        self.items = {}
        self.calls = []
        self.broken = set()
        self.ranges = []
        self.mailbox = MAIL

    def profile(self):
        return self.mailbox

    def pages(self, start, end):
        self.ranges.append((start, end))
        keys = list(self.items)
        for i in range(0, len(keys), 10):
            yield keys[i : i + 10]

    def message(self, mid):
        self.calls.append(mid)
        return self.items[mid]

    def attachment(self, mid, aid):
        self.calls.append((mid, aid))
        if aid in self.broken:
            raise ValueError("PRIVATE ERROR")
        return encoded(PDF)


@pytest.fixture
def env(tmp_path, monkeypatch):
    root = tmp_path.resolve()
    sec = root / "secrets" / "gmail_inbox"
    settings = Settings(
        AppSettings(
            _env_file=None,
            db_host="unused",
            db_password="",
            db_name="unused",
            db_user="unused",
            gmail_credentials_file=sec / "credentials.json",
            gmail_token_file=sec / "token.json",
            gmail_sender=MAIL,
            candidate_intake_root=root / "runtime",
        )
    )
    atomic(settings.binding, {"mailbox": MAIL})
    atomic(settings.oauth.gmail_token_file, {"fake": True})
    fake = Fake()
    clock = [END]
    monkeypatch.setattr(sync, "now", lambda: clock[0])
    return settings, fake, clock


def run(env, kind="last24", ok=True, **fields):
    settings, fake, _ = env
    worker = sync.Sync(settings, lambda _: fake)
    worker.start(kind, background=False, **fields)
    if ok:
        assert not worker.error, worker.error
    return worker.status()


def rows(env, table="gmail_messages"):
    with store.connect(env[0]) as db:
        return [dict(row) for row in db.execute("SELECT * FROM " + table)]


def test_first_increment_restart_gap(env):
    settings, fake, clock = env
    assert run(env)["last"] == END
    assert fake.ranges == [(END - 24 * H, END)]
    clock[0] += 6 * H
    assert run(env, "since")["last"] == END + 6 * H
    assert fake.ranges[-1] == (END, END + 6 * H)
    clock[0] += 66 * H
    assert run(env)["gaps"] == [[END + 6 * H + 1, END + 48 * H - 1]]
    assert fake.ranges[-1] == (END + 48 * H, END + 72 * H)
    assert sync.Sync(settings).status()["gaps"] == [[END + 6 * H + 1, END + 48 * H - 1]]
    with pytest.raises(Problem):
        replace(settings, hours=51)


def test_boundaries_and_labels(env):
    _, fake, _ = env
    for i, t in enumerate([END - 24 * H - 1, END - 24 * H, END, END + 1]):
        fake.items[str(i)] = msg(str(i), t)
    for label in ["SENT", "DRAFT", "SPAM", "TRASH", "UNREAD", "INBOX"]:
        fake.items[label] = msg(label, labels=[label])
    assert run(env)["run"]["added"] == 4
    assert {m["gmail_id"] for m in rows(env)} == {"1", "2", "UNREAD", "INBOX"}
    assert all(not m["subject"] and m["attachment_count"] == 0 for m in rows(env))


def test_idempotence_identity_and_files(env):
    settings, fake, _ = env
    for mid in ("a", "b"):
        fake.items[mid] = msg(
            mid, parts=[file("x", "पोस्ट.pdf"), file("x", "पोस्ट.pdf"), file("y", "पोस्ट.pdf")]
        )
    assert run(env)["run"]["downloaded"] == 4
    assert run(env)["run"]["duplicates"] == 2
    assert fake.calls.count(("a", "x")) == 1
    files = rows(env, "gmail_attachments")
    assert len({f["path"] for f in files}) == 4
    assert len({f["sha256"] for f in files}) == 1
    assert {f["filename"] for f in files} == {"पोस्ट.pdf"}
    assert len(rows(env)) == 2
    for row in rows(env):
        folder = (settings.data / row["body_path"]).parent
        assert json.loads(read(folder / "metadata.json"))["id"] == row["id"]


def test_failed_attachment_recovery_outside_window(env):
    _, fake, clock = env
    fake.items = {"a": msg(parts=[file("one"), file("two")]), "b": msg("b")}
    fake.broken.add("two")
    status = run(env)
    assert status["last"] is None and status["pending"] == 1
    assert "PRIVATE" not in str(status)
    assert rows(env)[0]["gmail_id"] == "b"
    clock[0] += 80 * H
    fake.broken.clear()
    assert run(env, "retry")["pending"] == 0
    assert len(rows(env)) == 2 and fake.calls.count(("a", "one")) == 1
    assert fake.calls.count(("a", "two")) == 2
    assert len(fake.ranges) == 1


def test_interrupted_page_persisted(env, monkeypatch):
    settings, fake, _ = env
    fake.items = {"a": msg(), "b": msg("b")}
    with monkeypatch.context() as patch:
        patch.setattr(fake, "message", MagicMock(side_effect=KeyboardInterrupt))
        with pytest.raises(KeyboardInterrupt):
            run(env)
    status = sync.Sync(settings).status()
    assert status["run"]["status"] == "interrupted"
    assert not status["last"] and status["pending"] == 2
    assert run(env, "retry")["pending"] == 0
    assert run(env)["last"] == END


def test_disk_error(env, monkeypatch):
    _, fake, _ = env
    fake.items = {"a": msg()}
    monkeypatch.setattr(store, "atomic", MagicMock(side_effect=OSError("PRIVATE")))
    status = run(env, ok=False)
    assert status["pending"] == 1 and not status["last"] and not rows(env)
    assert "disk" in status["error"] and "PRIVATE" not in str(status)


def test_nested_html_and_charset(env):
    s, f, _ = env
    html = b'<script>alert(1)</script><p>R\xe9sum\xe9</p><img src="https://evil.test"><a href="https://drive.google.com/id">Open</a>'
    part = {
        "mimeType": "text/html",
        "body": encoded(html),
        "headers": [header("Content-Type", "text/html; charset=iso-8859-1")],
    }
    f.items = {"a": msg(parts=[{"mimeType": "multipart/alternative", "parts": [part]}, file("x")])}
    run(env)
    m = rows(env)[0]
    assert "script" in read(s.data / m["html_path"]).decode()
    text = read(s.data / m["body_path"]).decode()
    assert (
        "Résumé" in text
        and "drive.google.com" in text
        and "alert" not in text
        and "evil" not in text
    )
    assert m["sender_name"] == "Aditi" and m["message_id"] == "<id@example.test>"


def test_quarantine_inline_limits_and_corruption(env):
    s, f, _ = env
    huge = file("big")
    huge["body"]["size"] = 26 * 1024 * 1024
    image = {
        "mimeType": "image/png",
        "filename": "logo.png",
        "headers": [header("Content-ID", "<img>")],
        "body": encoded(b"x"),
    }
    forged = {"mimeType": "application/pdf", "filename": "resume.pdf", "body": encoded(b"MZ")}
    f.items = {
        "a": msg(parts=[file("x", "../../outside.pdf"), file("y", "bad.exe"), huge, image, forged])
    }
    assert run(env)["run"]["failed"] == 0
    assert rows(env)[0]["attachment_count"] == 4 and rows(env)[0]["status"] == "review"
    assert ("a", "big") not in f.calls
    items = rows(env, "gmail_attachments")
    assert {a["validation"] for a in items} == {
        "unsafe filename",
        "unsupported",
        "over limit",
        "inline",
        "suspicious",
    }
    assert all(not a["path"] or a["path"].startswith("quarantine/") for a in items)


def test_broken_mime(env):
    _, f, _ = env
    f.items = {"a": msg(parts=[{"mimeType": "text/plain", "body": {"data": "!!!"}}]), "b": msg("b")}
    assert run(env)["pending"] == 1
    assert rows(env)[0]["gmail_id"] == "b"


def test_mailbox_and_concurrency(env):
    s, f, _ = env
    f.mailbox = "wrong@example.test"
    assert "Wrong" in run(env, ok=False)["error"] and not f.ranges
    with s.exclusive():
        with pytest.raises(Problem, match="already"):
            run(env, ok=False)
    with pytest.raises(Problem):
        replace(s, oauth=s.oauth.model_copy(update={"gmail_token_file": s.data / "token.json"}))


def test_unsafe_links(env):
    s, _, _ = env
    path = s.data / "link"
    path.symlink_to(s.oauth.gmail_token_file)
    with pytest.raises(Problem):
        atomic(path, b"bad")
    path.unlink()
    os.link(s.oauth.gmail_token_file, path)
    with pytest.raises(Problem):
        read(path)
    with pytest.raises(Problem):
        store.local_path(s, "../secrets/gmail_inbox/token.json")


def test_gmail_pagination():
    g = Gmail.__new__(Gmail)
    g.users = MagicMock()
    g.call = MagicMock(
        side_effect=[
            {"messages": [{"id": "x"}], "nextPageToken": "second"},
            {"messages": [{"id": "y"}]},
        ]
    )
    assert list(g.pages(10000, 20000)) == [["x"], ["y"]]
    args = g.users.messages().list.call_args.kwargs
    assert args["pageToken"] == "second" and "after:8 before:22" in args["q"]
    assert "unread" not in args["q"] and "in:inbox" not in args["q"]


def test_refresh_atomic(env, monkeypatch):
    s, _, _ = env
    client = {
        "client_id": "fake",
        "client_secret": "fake",
        "token_uri": oauth.TOKEN_URI,
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
    }
    atomic(s.oauth.gmail_credentials_file, {"installed": client})
    atomic(
        s.oauth.gmail_token_file,
        dict(
            client,
            scopes=list(oauth.SCOPES),
            token="old",
            refresh_token="offline",
            expiry="2000-01-01T00:00:00Z",
        ),
    )

    def refresh(self, request):
        self.token = "new"
        self.expiry = None

    monkeypatch.setattr(Credentials, "refresh", refresh)
    monkeypatch.setattr(oauth, "profile_email", lambda token: MAIL)
    api = Gmail(s)
    assert api.profile() == MAIL
    assert json.loads(read(s.oauth.gmail_token_file, secret=True))["token"] == "new"
    assert not list(s.oauth.gmail_token_file.parent.glob(".gmail-refresh-*"))
    if os.name != "nt":
        assert s.oauth.gmail_token_file.stat().st_mode & 0o777 == 0o600


def test_backoff(monkeypatch):
    wait = MagicMock()
    monkeypatch.setattr(gmail.time, "sleep", wait)
    transient = HttpError(Response({"status": "429"}), b"{}")
    assert gmail.retry(MagicMock(side_effect=[transient, transient, 42])) == 42
    assert [c.args[0] for c in wait.call_args_list] == [1, 2]


def test_old_failure_blocks_success_until_retried(env):
    _, fake, clock = env
    run(env)
    clock[0] += H
    fake.items = {"a": msg(when=clock[0], parts=[file("broken")])}
    fake.broken.add("broken")
    assert run(env)["last"] == END
    clock[0] += 60 * H
    fake.broken.clear()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(fake, "pages", lambda a, b: [])
        assert run(env)["last"] == END
        assert run(env, "retry")["pending"] == 0
        assert run(env)["last"] == clock[0]


def test_verify_is_limited(env):
    _, fake, _ = env
    fake.items = {str(i): msg(str(i)) for i in range(25)}
    s = run(env, "verify")
    assert s["last"] is None and s["run"]["added"] == 10
    assert run(env)["run"]["duplicates"] == 10
    assert len(rows(env)) == 25


def test_invalid_grant_and_scope(env, monkeypatch):
    s, _, _ = env
    with pytest.raises(oauth.GmailError):
        oauth.validate_oauth_pair({}, {"scopes": ["send"]}, shared=True)
    with pytest.raises(Problem, match="revoked"):
        gmail.retry(MagicMock(side_effect=gmail.RefreshError("private")))


def test_office_and_text_formats():
    import io
    import zipfile

    from jobmitra.modules.ats_v2.intake.inbound.mime import validate_file

    assert validate_file("rtf", b"{\\rtf1 text}") == "validated"
    assert (
        validate_file(
            "doc",
            bytes.fromhex("d0cf11e0a1b11ae1") + bytes(512) + "WordDocument".encode("utf-16le"),
        )
        == "validated"
    )
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as doc:
        doc.writestr("[Content_Types].xml", "")
        doc.writestr("word/document.xml", "")
    assert validate_file("docx", stream.getvalue()) == "validated"
    with zipfile.ZipFile(stream, "a") as doc:
        doc.writestr("word/vbaProject.bin", "")
    assert validate_file("docx", stream.getvalue()) == "suspicious"
    assert validate_file("txt", b"MZ executable") == "suspicious"


def test_since_unbounded_weekend_and_exact_batch_edges(env):
    _, fake, clock = env
    result = run(env, "since")
    assert fake.ranges == [(END - 24 * H, END)]
    assert result["last"] == END
    clock[0] += 66 * H
    edge = END + 24 * H
    fake.items = {
        str(i): msg(str(i), t)
        for i, t in enumerate([END - 1, END, edge - 1, edge, edge + 1, clock[0], clock[0] + 1])
    }
    result = run(env, "since")
    assert result["last"] == clock[0] and result["gaps"] == []
    assert result["run"]["added"] == 5 and result["run"]["duplicates"] == 0
    assert fake.ranges[1:] == [
        (END, edge - 1),
        (edge, edge + 24 * H - 1),
        (edge + 24 * H, clock[0]),
    ]


def test_last24_repeats_whole_day_and_gap_backfill(env):
    _, fake, clock = env
    run(env)
    clock[0] += 2 * H
    fake.items = {"late": msg("late", END - H)}
    result = run(env)
    assert result["run"]["added"] == 1
    assert fake.ranges[-1] == (clock[0] - 24 * H, clock[0])
    clock[0] += 66 * H
    assert len(run(env)["gaps"]) == 1
    backfilled = run(env, "custom", from_date="2027-01-15", to_date="2027-01-17", to_time="16:00")
    assert backfilled["last"] == clock[0]
    assert not backfilled["gaps"]


def test_historical_overlap_and_inclusive_ist_midnight(env):
    _, fake, _ = env
    # 1 Jan 2026 00:00 IST = 31 Dec 2025 18:30 UTC
    midnight = 1767205800000
    day = 24 * H
    times = [
        midnight - 1,
        midnight,
        midnight + day - 1,
        midnight + day,
        midnight + day + 59999,
        midnight + day + 60000,
    ]
    fake.items = {str(i): msg(str(i), t, [file("cv")]) for i, t in enumerate(times)}
    result = run(env, "custom", from_date="2026-01-01", to_date="2026-01-02", to_time="00:00")
    assert result["last"] is None
    assert fake.ranges == [(midnight, midnight + day - 1), (midnight + day, midnight + day + 59999)]
    assert {row["gmail_id"] for row in rows(env)} == {"1", "2", "3", "4"}
    run(env)
    repeat = run(env, "custom", from_date="2026-01-02", to_date="2026-01-02")
    assert repeat["last"] == END
    assert repeat["run"]["duplicates"] == 2 and repeat["run"]["added"] == 1
    assert len(rows(env, "gmail_attachments")) == 5
    assert fake.calls.count(("3", "cv")) == 1


def test_custom_current_minute_caps_at_sync_start(env):
    _, f, _ = env
    f.items = {"a": msg(), "b": msg("b", END + 1)}
    result = run(env, "custom", from_date="2027-01-15", to_date="2027-01-15", to_time="13:30")
    assert result["run"]["end"] == END and result["run"]["added"] == 1


def test_rerun_interrupted_historical_range(env, monkeypatch):
    s, f, clock = env
    run(env)
    first = 1767205800000
    f.items = {
        "a": msg("a", first, [file("1")]),
        "b": msg("b", first + 24 * H, [file("2", "bad.exe")]),
    }
    pages = f.pages

    def interrupted(start, end):
        if start > first:
            raise KeyboardInterrupt()
        yield from pages(start, end)

    with monkeypatch.context() as patch:
        patch.setattr(f, "pages", interrupted)
        with pytest.raises(KeyboardInterrupt):
            run(env, "custom", from_date="2026-01-01", to_date="2026-01-02")
    clock[0] += 7 * 24 * H
    before = sync.Sync(s).status()
    assert before["last"] == END and before["run"]["status"] == "interrupted"
    rerun = run(env, "rerun", run_id=before["run"]["id"])
    assert rerun["last"] == END
    assert rerun["run"]["end"] == before["run"]["end"]
    assert rerun["run"]["duplicates"] == 1 and rerun["run"]["quarantined"] == 1
    assert f.calls.count(("a", "1")) == 1
    assert len(rows(env, "gmail_sync_runs")) == 3
    with pytest.raises(Problem):
        run(env, "rerun", run_id=rerun["run"]["id"])


def test_old_custom_failure_is_independent_and_recoverable(env):
    _, fake, clock = env
    fake.items = {"past": msg("past", 1767205800000, [file("broken")])}
    fake.broken.add("broken")
    result = run(env, "custom", from_date="2026-01-01", to_date="2026-01-01")
    assert result["run"]["status"] == "partial" and result["pending"] == 1
    assert run(env, "retry")["pending"] == 1
    regular = run(env)
    assert regular["last"] == END and regular["pending"] == 1
    clock[0] += 70 * H
    fake.broken.clear()
    retry = run(env, "retry")
    assert retry["pending"] == 0 and retry["last"] == END
    assert rows(env)[0]["gmail_id"] == "past"


def test_concurrent_sync_and_progress(env, monkeypatch):
    from threading import Event

    s, f, _ = env
    entered, released = Event(), Event()

    def pages(start, end):
        entered.set()
        assert released.wait(5)
        return []

    monkeypatch.setattr(f, "pages", pages)
    worker = sync.Sync(s, lambda _: f)
    worker.start("custom", from_date="2026-01-01", to_date="2026-01-03")
    try:
        assert entered.wait(5)
        assert worker.status()["progress"]["total"] == 3
        with pytest.raises(Problem, match="already running"):
            worker.start()
    finally:
        released.set()
        worker.worker.join(5)
    assert not worker.status()["busy"]
    assert worker.status()["last"] is None


def test_regular_rerun_cannot_move_checkpoint_backwards(env, monkeypatch):
    _, f, clock = env
    with monkeypatch.context() as patch:
        patch.setattr(f, "pages", MagicMock(side_effect=OSError()))
        original = run(env, ok=False)["run"]
    clock[0] += H
    newer = run(env)
    retry = run(env, "rerun", run_id=original["id"])
    assert retry["last"] == newer["last"] == clock[0]
    assert retry["run"]["end"] == END


def test_ownership_excludes_standalone(env):
    s, fake, _ = env
    worker = sync.Sync(s, lambda _: fake)
    with s.exclusive():
        worker.start(background=False)
        assert "already running" in worker.error
        with pytest.raises(Problem):
            sync.Sync(s)
    assert not fake.ranges


def test_ist_validation_without_google(env):
    s, fake, _ = env
    worker = sync.Sync(s, lambda _: fake)
    for fields in [
        {},
        {"to_date": "2025-01-01"},
        {"from_date": "2026-12-12", "to_date": "2026-12-11"},
        {"from_date": "2026-12-12", "to_date": "2099-12-20"},
    ]:
        with pytest.raises(Problem):
            worker.start("custom", background=False, **fields)
    assert not fake.ranges


def test_default_actor_and_interrupted_first_window(env, monkeypatch):
    settings, fake, clock = env
    worker = sync.Sync(settings, lambda _: fake)
    with monkeypatch.context() as patch:
        patch.setattr(fake, "pages", MagicMock(side_effect=OSError()))
        worker.start(background=False, actor="Reviewer")
    assert worker.status()["last"] is None
    clock[0] += 66 * H
    result = run(env, "since", actor="Reviewer")
    assert result["run"]["start"] == END - 24 * H
    assert result["run"]["actor"] == "Reviewer"
    assert result["last"] == clock[0]


def test_two_overlapping_windows_150_unique(env):
    _, fake, _ = env
    base = 1767205800000
    for i in range(150):
        day = 0 if i < 30 else 1 if i < 100 else 3
        fake.items[str(i)] = msg(str(i), base + day * 24 * H + i)
    first = run(env, "custom", from_date="2026-01-01", to_date="2026-01-03")
    second = run(env, "custom", from_date="2026-01-02", to_date="2026-01-04")
    assert first["run"]["added"] == 100
    assert [second["run"][k] for k in ("retrieved", "duplicates", "added")] == [120, 70, 50]
    assert len(rows(env)) == 150 and second["last"] is None
