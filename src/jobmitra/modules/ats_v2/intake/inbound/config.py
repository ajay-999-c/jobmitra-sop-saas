import json
import os
import stat
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from jobmitra.core.config import Settings as AppSettings

PROJECT = Path(__file__).resolve().parents[1]
ROOT = PROJECT.parent


class Problem(Exception):
    """Only fixed, user-safe messages may be shown in the UI."""


def checked(path: Path) -> Path:
    if not path.is_absolute() or ".." in path.parts:
        raise Problem("Unsafe storage path.")
    for p in (*reversed(path.parents), path):
        if p.is_symlink() or p.is_junction():
            raise Problem("Storage links are not allowed.")
    if path.exists():
        info = path.stat()
        if not stat.S_ISDIR(info.st_mode) and (
            not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
        ):
            raise Problem("Unsafe file or hard link.")
    return path


def private_dir(path):
    checked(path).mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":
        if path.stat().st_uid != os.geteuid():
            raise Problem("Use a private directory owned by this user.")
        path.chmod(0o700)


def read(path, *, secret=False):
    checked(path)
    if secret and os.name != "nt":
        if path.stat().st_uid != os.geteuid() or path.stat().st_mode & 0o077:
            raise Problem("Private files must be owned by this user with mode 600.")
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0))
    with os.fdopen(fd, "rb") as f:
        if os.fstat(fd).st_nlink != 1:
            raise Problem("Unsafe file link.")
        return f.read()


def atomic(path, data):
    checked(path)
    private_dir(path.parent)
    if isinstance(data, dict):
        data = json.dumps(data, ensure_ascii=False, indent=2)
    if isinstance(data, str):
        data = data.encode()
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".writing-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, path)
        if os.name != "posix":
            return
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        Path(name).unlink(missing_ok=True)


@dataclass(frozen=True)
class Settings:
    oauth: AppSettings = field(repr=False)
    hours: int = 50

    @property
    def data(self):
        return self.oauth.candidate_intake_root

    @property
    def max_mb(self):
        return self.oauth.gmail_inbox_max_mb

    @property
    def expected(self):
        return self.oauth.gmail_sender.lower()

    def __post_init__(self):
        if not (1 <= self.hours <= 50 and 1 <= self.max_mb <= 25):
            raise Problem("Use 1–50 hours and 1–25 MB per file.")
        if not self.data or not self.expected:
            raise Problem("Configure Gmail sender and the dedicated inbox data directory.")
        checked(self.data)
        if self.data in (self.data.parent, ROOT / "runtime", Path.home()):
            raise Problem("Use a dedicated inbox data directory.")
        for path in (self.oauth.gmail_credentials_file, self.oauth.gmail_token_file):
            if not path or not path.is_absolute() or ".." in path.parts:
                raise Problem("Configure absolute Gmail OAuth paths.")
            if self.data.is_relative_to(path.parent) or path.is_relative_to(self.data):
                raise Problem("Keep inbox data separate from Gmail OAuth files.")
        if self.data.exists() and not checked(self.binding).exists():
            if not (self.data / "inbox.sqlite3").exists() and any(
                p.name != "inbox.lock" for p in self.data.iterdir()
            ):
                raise Problem("Choose an empty, dedicated directory for new inbox data.")
        private_dir(self.data)

    @property
    def binding(self):
        return self.data / "mailbox.json"

    def account(self):
        if not checked(self.binding).exists():
            return ""
        mailbox = json.loads(read(self.binding, secret=True))["mailbox"]
        if not isinstance(mailbox, str) or not mailbox:
            raise Problem("Check the original Gmail mailbox binding.")
        return mailbox

    def verify(self, mailbox):
        if not mailbox or any(m and m != mailbox for m in (self.expected, self.account())):
            raise Problem("Wrong Gmail account. Authorize the original configured mailbox.")

    @contextmanager
    def exclusive(self):
        path = checked(self.data / "inbox.lock")
        with path.open("a+b") as file:
            try:
                if os.name == "nt":
                    import msvcrt

                    file.seek(0)
                    msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise Problem("Sync is already running.") from None
            yield
