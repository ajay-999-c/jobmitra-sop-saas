"""Read only the importer's committed data. No Gmail credentials or API access."""

import hashlib
import json
import os
import sqlite3
import stat
from contextlib import closing, contextmanager
from pathlib import Path

from ..common import AtsError


def checked(path):
    if (
        not path.is_absolute()
        or ".." in path.parts
        or any(p.is_symlink() or p.is_junction() for p in (path, *path.parents))
    ):
        raise AtsError("Unsafe inbox path.", 409)
    if path.exists() and not path.is_dir():
        info = path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise AtsError("Unsafe inbox file.", 409)
    return path


def read(root, relative, limit):
    path = checked(root / relative)
    if not path.is_relative_to(root) or Path(relative).is_absolute():
        raise AtsError("Invalid inbox reference.", 409)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        info = os.fstat(stream.fileno())
        if info.st_size > limit or info.st_nlink != 1 or not stat.S_ISREG(info.st_mode):
            raise AtsError("Unsafe or oversized inbox file.", 409)
        return stream.read(limit + 1)


class Inbox:
    def __init__(self, root):
        self.root = checked(Path(root))
        self.mailbox = json.loads(read(self.root, "mailbox.json", 4096))["mailbox"]
        self.key = hashlib.sha256(self.mailbox.encode()).hexdigest()

    @contextmanager
    def db(self):
        path = checked(self.root / "inbox.sqlite3")
        for suffix in ("-wal", "-shm", "-journal"):
            checked(Path(str(path) + suffix))
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            yield db

    def pending(self, after, limit):
        with self.db() as db:
            return [
                dict(m)
                for m in db.execute(
                    """SELECT id,gmail_id,received FROM gmail_messages
                WHERE mailbox=? AND id>? ORDER BY id LIMIT ?""",
                    (self.mailbox, after, limit),
                )
            ]

    def headers(self, after, limit):
        with self.db() as db:
            return [
                dict(m)
                for m in db.execute(
                    """
                SELECT id,gmail_id,received,subject,sender,sender_name,
                (SELECT group_concat(DISTINCT extension) FROM gmail_attachments
                 WHERE email_id=m.id AND inline=0) AS extensions
                FROM gmail_messages m WHERE mailbox=? AND id>? ORDER BY id LIMIT ?""",
                    (self.mailbox, after, limit),
                )
            ]

    def body_matches(self, value):
        if len(value) < 3:
            raise AtsError("Enter at least three characters for body search.")
        with self.db() as db:
            return [
                r[0]
                for r in db.execute(
                    """SELECT m.id FROM body_search
              JOIN gmail_messages m ON m.id=body_search.rowid
              WHERE m.mailbox=? AND body_search MATCH ?""",
                    (self.mailbox, '"' + value.casefold().replace('"', '""') + '"'),
                )
            ]

    def metadata(self, mid):
        # Older projected rows predate import tracking. Backfill from the
        # authoritative receipt on review without reading the body again.
        with self.db() as db:
            if not any(r[1] == "imported" for r in db.execute("PRAGMA table_info(gmail_messages)")):
                return {}
            row = db.execute(
                """SELECT imported, thread_id FROM gmail_messages
                            WHERE mailbox=? AND gmail_id=?""",
                (self.mailbox, mid),
            ).fetchone()
            return dict(row) if row else {}

    def message(self, mid):
        with self.db() as db:
            imported = (
                "imported"
                if any(
                    col[1] == "imported" for col in db.execute("PRAGMA table_info(gmail_messages)")
                )
                else "NULL AS imported"
            )
            m = db.execute(
                f"""SELECT id,gmail_id,subject,sender,sender_name,reply_to,received,
                thread_id,message_id,body_path,html_path,{imported} FROM gmail_messages
                WHERE mailbox=? AND gmail_id=?""",
                (self.mailbox, mid),
            ).fetchone()
            if not m:
                raise AtsError("The original message is unavailable.", 404)
            item = dict(m)
            item["files"] = [
                dict(f)
                for f in db.execute(
                    """SELECT id,filename,extension,size,
                sha256,status,validation FROM gmail_attachments WHERE email_id=? AND inline=0
                ORDER BY id""",
                    (m["id"],),
                )
            ]
        # Phase 1 already renders HTML-only messages into safe body.txt.
        body = item.pop("body_path")
        if not body.startswith("emails/") or not body.endswith("/body.txt"):
            raise AtsError("Invalid message text reference.", 409)
        item["body"] = read(self.root, body, 32 * 1024**2).decode()
        for key in ("body", "subject", "sender", "sender_name", "reply_to"):
            item[key] = (item.get(key) or "").replace("\x00", "")
        item["has_html"] = bool(item.pop("html_path"))
        return item

    def attachment(self, mid, file, limit):
        with self.db() as db:
            a = db.execute(
                """SELECT a.path,a.sha256 FROM gmail_attachments a
                JOIN gmail_messages m ON m.id=a.email_id
                WHERE m.mailbox=? AND m.gmail_id=? AND a.id=? AND a.inline=0
                AND a.status='saved' AND a.validation='validated'
                AND a.extension IN ('pdf','docx')""",
                (self.mailbox, mid, file["id"]),
            ).fetchone()
        if not a or not a["path"].startswith("emails/"):
            raise AtsError("Only validated PDF and DOCX files may be read.", 409)
        data = read(self.root, a["path"], limit)
        if hashlib.sha256(data).hexdigest() != file["sha256"] or a["sha256"] != file["sha256"]:
            raise AtsError("Attachment checksum mismatch.", 409)
        return data
