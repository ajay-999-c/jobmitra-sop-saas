import json
import os
import stat
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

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
    credentials: Path
    token: Path
    data: Path
    expected: str = ""
    hours: int = 50
    max_mb: int = 15

    def __post_init__(self):
        if not (1 <= self.hours <= 50 and 1 <= self.max_mb <= 25):
            raise Problem("Use 1–50 hours and 1–25 MB per file.")
        for p in (self.credentials, self.token, self.data):
            checked(p)
        if (
            self.token.parent.name != "gmail_inbox"
            or self.token.name != "token.json"
            or self.credentials.parent != self.token.parent
            or self.credentials.suffix != ".json"
            or self.credentials.name.casefold() == "token.json"
            or self.data in (self.data.parent, ROOT / "runtime", Path.home())
            or self.data.is_relative_to(self.token.parent)
            or self.token.is_relative_to(self.data)
        ):
            raise Problem("Use a dedicated data folder and separate inbound credentials and token.")
        if self.data.exists() and not checked(self.binding).exists() and any(self.data.iterdir()):
            if not (self.data / "inbox.sqlite3").exists():
                raise Problem("Choose an empty, dedicated directory for new inbox data.")
        private_dir(self.token.parent)
        private_dir(self.data)

    @property
    def binding(self):
        return self.data / "mailbox.json"

    def account(self):
        if not checked(self.binding).exists():
            return ""
        return json.loads(read(self.binding, secret=True))["mailbox"]

    def verify(self, mailbox):
        if not mailbox or any(m and m != mailbox for m in (self.expected, self.account())):
            raise Problem("Wrong Gmail account. Authorize the original configured mailbox.")

    @contextmanager
    def exclusive(self):
        path = checked(self.token.parent / "inbox.lock")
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
                raise Problem("Authorization or sync is already running.") from None
            yield
