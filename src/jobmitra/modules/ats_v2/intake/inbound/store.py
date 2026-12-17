import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .config import Problem, atomic, checked

SCHEMA = """
CREATE TABLE IF NOT EXISTS gmail_sync_state(
 mailbox TEXT PRIMARY KEY, checkpoint INTEGER);
CREATE TABLE IF NOT EXISTS gmail_sync_runs(
 id INTEGER PRIMARY KEY, mailbox TEXT NOT NULL, kind TEXT NOT NULL, started INTEGER NOT NULL,
 start INTEGER, end INTEGER, gap_start INTEGER, finished INTEGER,
 status TEXT NOT NULL DEFAULT 'running', error TEXT,
 retrieved INTEGER DEFAULT 0, added INTEGER DEFAULT 0, duplicates INTEGER DEFAULT 0,
 downloaded INTEGER DEFAULT 0, failed INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS gmail_sync_failures(
 mailbox TEXT NOT NULL,gmail_id TEXT NOT NULL,start INTEGER NOT NULL,end INTEGER NOT NULL,
 run_id INTEGER REFERENCES gmail_sync_runs,attempts INTEGER DEFAULT 0,error TEXT,
 PRIMARY KEY(mailbox,gmail_id));
CREATE TABLE IF NOT EXISTS gmail_messages(
 id INTEGER PRIMARY KEY,mailbox TEXT NOT NULL,gmail_id TEXT NOT NULL,thread_id TEXT NOT NULL,
 message_id TEXT,received INTEGER NOT NULL,sender_name TEXT,sender TEXT,reply_to TEXT,
 recipient TEXT,cc TEXT,subject TEXT,body_path TEXT NOT NULL,html_path TEXT,
 attachment_count INTEGER,labels TEXT,imported INTEGER,status TEXT,
 run_id INTEGER REFERENCES gmail_sync_runs,
 UNIQUE(mailbox,gmail_id));
CREATE TABLE IF NOT EXISTS gmail_attachments(
 id INTEGER PRIMARY KEY, email_id INTEGER NOT NULL REFERENCES gmail_messages,
 part TEXT NOT NULL,attachment_id TEXT,filename TEXT,stored_name TEXT,extension TEXT,mime TEXT,
 size INTEGER,sha256 TEXT,path TEXT,status TEXT,validation TEXT,inline INTEGER,
 UNIQUE(email_id,part));
CREATE INDEX IF NOT EXISTS received_idx ON gmail_messages(mailbox,received DESC,id DESC);
CREATE INDEX IF NOT EXISTS type_idx ON gmail_attachments(extension,email_id);
CREATE INDEX IF NOT EXISTS hash_idx ON gmail_attachments(sha256);
CREATE INDEX IF NOT EXISTS message_run_idx ON gmail_messages(run_id);
CREATE INDEX IF NOT EXISTS run_idx ON gmail_sync_runs(mailbox,id DESC);
CREATE VIRTUAL TABLE IF NOT EXISTS body_search USING fts5(body,content='',tokenize='trigram');
"""


def local_path(settings, name):
    if not name or Path(name).is_absolute():
        raise ValueError("Invalid file reference")
    return checked(settings.data / name)


@contextmanager
def connect(settings):
    dbfile = checked(settings.data / "inbox.sqlite3")
    for suffix in ("-wal", "-shm", "-journal"):
        checked(Path(str(dbfile) + suffix))
    db = sqlite3.connect(dbfile, timeout=5)
    try:
        db.row_factory = sqlite3.Row
        db.create_function("fold", 1, str.casefold, deterministic=True)
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        yield db
    finally:
        db.close()


def initialize(settings):
    with connect(settings) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.executescript(SCHEMA)
        if not settings.account():
            for table in (
                "gmail_messages",
                "gmail_sync_runs",
                "gmail_sync_state",
                "gmail_sync_failures",
            ):
                if db.execute(
                    f"SELECT 1 FROM {table} WHERE mailbox != ? LIMIT 1", (settings.expected,)
                ).fetchone():
                    raise Problem("Restore the original Gmail mailbox binding before importing.")


def insert(db, table, fields):
    columns = ", ".join(fields)
    placeholders = ", ".join("?" for _ in fields)
    return db.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({placeholders})", tuple(fields.values())
    ).lastrowid


def save(db, settings, record, files, text):
    local_id = insert(db, "gmail_messages", record)
    for file in files:
        insert(db, "gmail_attachments", dict(email_id=local_id, **file))
    db.execute("INSERT INTO body_search(rowid,body) VALUES(?,?)", (local_id, text.casefold()))
    folder = local_path(settings, record["body_path"]).parent
    atomic(
        folder / "metadata.json",
        dict(record, id=local_id, labels=json.loads(record["labels"]), attachments=files),
    )


def runs(db, mailbox, limit, offset=0):
    # Compute this from the original rows for legacy history as well as new runs.
    return [
        dict(row)
        for row in db.execute(
            """
        SELECT r.*,
        (SELECT count(*) FROM gmail_messages m JOIN gmail_attachments a ON m.id=a.email_id
         WHERE m.run_id=r.id AND a.inline=0 AND a.status='quarantined') quarantined
        FROM gmail_sync_runs r WHERE r.mailbox=? ORDER BY r.id DESC LIMIT ? OFFSET ?
        """,
            (mailbox, limit, offset),
        )
    ]


def history(settings, page):
    with connect(settings) as db:
        items = runs(db, settings.account() or settings.expected, 11, (page - 1) * 10)
        return {"items": items[:10], "more": len(items) > 10}


def gaps(db, mailbox, until):
    """Find uncovered intervals between completed regular runs, including backfills."""
    first = db.execute(
        """SELECT min(start) FROM gmail_sync_runs WHERE mailbox=?
        AND kind IN ('sync','last24','since') AND status='complete'""",
        (mailbox,),
    ).fetchone()[0]
    if first is None:
        return []
    missing = []
    cursor = first
    for start, end in db.execute(
        """SELECT start,end FROM gmail_sync_runs WHERE mailbox=?
        AND status='complete' AND kind IN ('sync','last24','since','custom')
        AND end>=? AND start<=? ORDER BY start""",
        (mailbox, first, until),
    ):
        if cursor < start:
            missing.append([cursor, start - 1])
        cursor = max(cursor, end + 1)
    if cursor <= until:
        missing.append([cursor, until])
    return missing
