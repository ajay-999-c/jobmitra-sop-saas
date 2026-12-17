import sqlite3
import time
from threading import Event, Lock, Thread

from jobmitra.modules.email_studio import gmail_oauth

from . import store
from .config import Problem, atomic
from .gmail import REAUTH, Gmail, Unavailable
from .mime import extract
from .ranges import DAY, RANGED, REGULAR, batches, bounds


def now():
    return time.time_ns() // 1_000_000


def checkpoint(db, mailbox):
    row = db.execute(
        "SELECT checkpoint FROM gmail_sync_state WHERE mailbox=?", (mailbox,)
    ).fetchone()
    return row[0] if row else None


def error_message(exc):
    if isinstance(exc, Problem):
        return str(exc)
    if isinstance(exc, (sqlite3.Error, OSError)):
        return (
            "Local write failed. Check disk space and private storage permissions before retrying."
        )
    return "Could not import the Gmail response. Check authorization or retry the item."


def recover(db):
    with db:
        db.execute(
            """UPDATE gmail_sync_runs SET status='interrupted',finished=?,
         error='Interrupted. Retry pending items and rerun the range from Sync History.'
         WHERE status='running'""",
            (now(),),
        )


class Sync:
    def __init__(self, settings, factory=Gmail):
        self.settings = settings
        self.factory = factory
        self.lock = Lock()
        self.stop = Event()
        self.worker = None
        self.progress = None
        self.error = None
        with settings.exclusive():
            store.initialize(settings)
            with store.connect(settings) as db:
                recover(db)

    def plan(self, kind, fields, started):
        mailbox = self.settings.account() or self.settings.expected
        with store.connect(self.settings) as db:
            last = checkpoint(db, mailbox)
            if kind == "rerun":
                old = db.execute(
                    """SELECT kind,start,end FROM gmail_sync_runs
                    WHERE id=? AND mailbox=? AND status IN ('interrupted','partial')""",
                    (fields.get("run_id"), mailbox),
                ).fetchone()
                if not old or old["kind"] not in RANGED or old["end"] > started:
                    raise Problem("This range cannot be rerun.")
                # A historical rerun repairs its stored interval only.
                # The regular cursor is advanced by a fresh since request.
                return mailbox, "custom", old["start"], old["end"]
            start, end = bounds(kind, last, started, fields, self.settings.hours)
            if kind == "since" and last is None:
                # A failed first run has no checkpoint. Preserve its original lower bound.
                earlier = db.execute(
                    """SELECT min(start) FROM gmail_sync_runs
                    WHERE mailbox=? AND kind IN ('since','last24','sync')
                    AND status IN ('partial','running','interrupted')""",
                    (mailbox,),
                ).fetchone()[0]
                if earlier is not None:
                    start = min(start, earlier)
            return mailbox, kind, start, end

    def start(self, kind="since", *, background=True, actor=None, reconcile=None, **fields):
        if not self.lock.acquire(blocking=False):
            raise Problem("Sync is already running.")
        self.error = self.progress = None
        try:
            started = now()
            args = (*self.plan(kind, fields, started), started, actor, reconcile)
            if background:
                self.worker = Thread(target=self.run, args=args, daemon=False)
                self.worker.start()
                return
        except BaseException:
            self.lock.release()
            raise
        self.run(*args)

    def run(self, mailbox, kind, start, end, started, actor, reconcile):
        try:
            with self.settings.exclusive(), store.connect(self.settings) as db:
                recover(db)
                self.settings.verify(mailbox)
                last = checkpoint(db, mailbox)
                gap = last if kind == "last24" and last is not None and last < start else None
                with db:
                    # Upgrade on a deliberate sync only. Earlier versions insert by column name.
                    if not any(
                        r[1] == "actor" for r in db.execute("PRAGMA table_info(gmail_sync_runs)")
                    ):
                        db.execute("ALTER TABLE gmail_sync_runs ADD COLUMN actor TEXT")
                    run = store.insert(
                        db,
                        "gmail_sync_runs",
                        dict(
                            mailbox=mailbox,
                            kind=kind,
                            started=started,
                            start=start,
                            end=end,
                            gap_start=gap,
                            actor=actor,
                        ),
                    )
                try:
                    gmail = self.factory(self.settings)
                    actual = gmail.profile()
                    self.settings.verify(actual)
                    if actual != mailbox:
                        raise Problem(REAUTH)
                    if not self.settings.account():
                        atomic(self.settings.binding, {"mailbox": actual})
                    if kind == "retry":
                        self.retry_items(db, gmail, mailbox, run)
                    elif kind == "verify":
                        self.import_pages(db, gmail, mailbox, run, start, end, kind)
                    else:
                        total = max(1, (end - start + DAY - 1) // DAY)
                        for index, (left, right) in enumerate(batches(start, end), 1):
                            if self.stop.is_set():
                                raise Problem("Stopped safely. Rerun the range from Sync History.")
                            self.progress = dict(batch=index, total=total, start=left, end=right)
                            self.import_pages(db, gmail, mailbox, run, left, right, kind)
                    with db:
                        failed = db.execute(
                            "SELECT failed FROM gmail_sync_runs WHERE id=?", (run,)
                        ).fetchone()[0]
                        # Preserve outstanding regular work across gaps. Independent
                        # custom imports only affect windows that overlap their failures.
                        pending = db.execute(
                            """SELECT 1 FROM gmail_sync_failures f
                               LEFT JOIN gmail_sync_runs r ON r.id=f.run_id
                               WHERE f.mailbox=? AND (
                                 ?='retry' OR (f.start<=? AND f.end>=?) OR
                                 (?!='custom' AND COALESCE(r.kind,'sync')!='custom')
                               ) LIMIT 1""",
                            (mailbox, kind, end, start, kind),
                        ).fetchone()
                        incomplete = failed or pending
                        # Replaying an old disconnected window cannot skip a gap.
                        continuous = last is None or start is None or start <= last + 1
                        if kind in REGULAR and not incomplete and (continuous or kind == "last24"):
                            db.execute(
                                """INSERT INTO gmail_sync_state VALUES (?,?)
                                ON CONFLICT(mailbox) DO UPDATE SET
                                checkpoint=max(checkpoint,excluded.checkpoint)""",
                                (mailbox, end),
                            )
                        db.execute(
                            "UPDATE gmail_sync_runs SET status=?,finished=? WHERE id=?",
                            ("partial" if incomplete else "complete", now(), run),
                        )
                except Exception as exc:
                    with db:
                        db.execute(
                            "UPDATE gmail_sync_runs SET status='interrupted',"
                            "finished=?,error=? WHERE id=?",
                            (now(), error_message(exc), run),
                        )
                    raise
                if reconcile and not self.stop.is_set():
                    self.progress = {"processing": True}
                    try:
                        reconcile(self.stop)
                    except Exception:
                        # The durable SQLite receipt remains the recovery source, even
                        # if PostgreSQL was unavailable before the first header write.
                        self.error = "Mail saved. Resume pending processing under Filters."
        except Exception as exc:
            self.error = error_message(exc)
        finally:
            self.progress = None
            self.lock.release()

    def import_pages(self, db, gmail, mailbox, run, start, end, kind):
        for ids in gmail.pages(start, end):
            if self.stop.is_set():
                raise Problem("Stopped safely. Rerun the range from Sync History.")
            if kind == "verify":
                ids = ids[:10]
            with db:
                db.executemany(
                    """INSERT OR IGNORE INTO gmail_sync_failures(mailbox,gmail_id,start,end,run_id)
                    VALUES (?,?,?,?,?)""",
                    ((mailbox, mid, start, end, run) for mid in ids),
                )
            for mid in ids:
                self.process(db, gmail, mailbox, run, mid, start, end)
            if kind == "verify":
                return

    def retry_items(self, db, gmail, mailbox, run):
        last = ""
        while rows := db.execute(
            """SELECT * FROM gmail_sync_failures WHERE mailbox=? AND gmail_id>?
            ORDER BY gmail_id LIMIT 25""",
            (mailbox, last),
        ).fetchall():
            for row in rows:
                last = row["gmail_id"]
                self.process(db, gmail, mailbox, run, last, row["start"], row["end"])

    def process(self, db, gmail, mailbox, run, mid, start, end):
        if self.stop.is_set():
            raise Problem("Stopped safely. Retry pending items and sync again.")
        pair = (mailbox, mid)
        old = db.execute(
            "SELECT received FROM gmail_messages WHERE mailbox=? AND gmail_id=?", pair
        ).fetchone()
        added = duplicate = downloaded = 0
        try:
            if old:
                duplicate = int(start <= old["received"] <= end)
            else:
                msg = gmail.message(mid)
                if msg["id"] != mid:
                    raise Problem("Gmail returned an unexpected message ID.")
                received = int(msg["internalDate"])
                excluded = {"SENT", "DRAFT", "SPAM", "TRASH"}.intersection(msg.get("labelIds", []))
                # A previously queued item can also be in this request's search padding.
                queued = db.execute(
                    "SELECT start,end FROM gmail_sync_failures WHERE mailbox=? AND gmail_id=?", pair
                ).fetchone()
                in_window = start <= received <= end
                if not in_window and queued and queued["start"] <= received <= queued["end"]:
                    # A search-padding hit must not silently consume a different run's failure.
                    return
                if in_window and not excluded:
                    record, files, text = extract(self.settings, gmail, msg, mailbox, run, now())
                    added = 1
                    downloaded = sum(not f["inline"] and f["path"] is not None for f in files)
            with db:
                if added:
                    store.save(db, self.settings, record, files, text)
                db.execute("DELETE FROM gmail_sync_failures WHERE mailbox=? AND gmail_id=?", pair)
                db.execute(
                    """UPDATE gmail_sync_runs SET retrieved=retrieved+?, added=added+?,
                   duplicates=duplicates+?, downloaded=downloaded+? WHERE id=?""",
                    (added + duplicate, added, duplicate, downloaded, run),
                )
        except Exception as exc:
            with db:
                db.execute(
                    """UPDATE gmail_sync_failures SET attempts=attempts+1,error=?
                         WHERE mailbox=? AND gmail_id=?""",
                    (error_message(exc), *pair),
                )
                db.execute(
                    "UPDATE gmail_sync_runs SET failed=failed+1,retrieved=retrieved+1 WHERE id=?",
                    (run,),
                )
            if isinstance(exc, (OSError, sqlite3.Error, Unavailable)) or str(exc) == REAUTH:
                raise

    def status(self):
        mailbox = self.settings.account() or self.settings.expected
        if not self.lock.locked():
            try:
                with self.settings.exclusive(), store.connect(self.settings) as owner:
                    if owner.execute(
                        "SELECT 1 FROM gmail_sync_runs WHERE status='running' LIMIT 1"
                    ).fetchone():
                        recover(owner)
            except Problem:
                pass
        with store.connect(self.settings) as db:
            last = checkpoint(db, mailbox)
            latest = store.runs(db, mailbox, 1)
            run = latest[0] if latest else None
            gaps = store.gaps(db, mailbox, last) if last is not None else []
            pending = db.execute(
                "SELECT count(*) FROM gmail_sync_failures WHERE mailbox=?", (mailbox,)
            ).fetchone()[0]
            failures = db.execute(
                "SELECT gmail_id,error FROM gmail_sync_failures WHERE mailbox=? LIMIT 10",
                (mailbox,),
            )
            end = now()
            start = end - DAY
            mismatch = bool(
                mailbox and self.settings.expected and mailbox != self.settings.expected
            )
            ready = not mismatch and gmail_oauth.inbox_configured(self.settings.oauth)
            return dict(
                mailbox=mailbox,
                authorized=ready,
                error="Wrong mailbox. Check JOBMITRA_GMAIL_SENDER."
                if mismatch
                else self.error or (None if ready else REAUTH),
                busy=self.lock.locked() or bool(run and run["status"] == "running"),
                last=last,
                progress=self.progress,
                start=start,
                end=end,
                gaps=gaps,
                run=run,
                pending=pending,
                failures=[dict(r) for r in failures],
            )
