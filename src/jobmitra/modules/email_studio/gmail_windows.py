"""LocalSystem-only OAuth vault: private NTFS with explicit DPAPI or JSON storage.

No implicit plaintext fallback, ACL repair, machine-wide DPAPI scope or shell crypto.
The proposal store's unchanged native validation also rejects links and junctions.
"""

import base64
import ctypes as c
import json
import re
from contextlib import contextmanager
from pathlib import PureWindowsPath
from uuid import uuid4

from jobmitra.core.config import PROJECT_ENV_FILE
from jobmitra.modules.ats_v2.common import AtsError
from jobmitra.modules.ats_v2.proposal_windows import (
    OPEN_REPARSE,
    READ,
    READ_CONTROL,
    SYSTEM,
    WRITE,
    WRITE_THROUGH,
    B,
    D,
    P,
    Win32,
    WindowsStore,
    path_parts,
)

from .gmail_service import GmailError

LIMIT = 256 * 1024
FORMAT = "jobmitra-gmail-dpapi-current-user-v1"
ENTROPY = b"Jobmitra-Gmail-LocalSystem-v1"
UNSAFE = (
    "Gmail Windows OAuth storage is unavailable or unsafe; "
    "verify LocalSystem, protected NTFS ACLs and the configured storage mode."
)
STORAGE_ERRORS = (AtsError, OSError, AttributeError, ValueError, TypeError, KeyError)


class Blob(c.Structure):
    _fields_ = [("size", D), ("data", P)]


class Overlapped(c.Structure):
    _fields_ = [
        ("internal", c.c_size_t),
        ("internal_high", c.c_size_t),
        ("offset", D),
        ("offset_high", D),
        ("event", P),
    ]


class Rename(c.Structure):
    # FILE_RENAME_INFO union occupies a DWORD; filename size excludes its NUL.
    _fields_ = [("replace", D), ("root", P), ("length", D), ("name", c.c_wchar * 1)]


class Native(Win32):
    @staticmethod
    def check(ok, *, native_api=None, error_code=None):
        if not ok:
            code = c.get_last_error() if error_code is None else error_code
            raise OSError(code, "Windows Gmail security operation failed")

    def __init__(self):
        super().__init__()
        if self.actor != SYSTEM:
            raise GmailError("Windows Gmail requires the NSSM LocalSystem identity.")
        self.bind(self.k, "GetCurrentThread", [], P)
        self.bind(self.a, "OpenThreadToken", [P, D, B, P], B)
        thread_token = P()
        if self.a.OpenThreadToken(self.k.GetCurrentThread(), 8, True, c.byref(thread_token)):
            self.k.CloseHandle(thread_token)
            raise GmailError("Windows Gmail refuses an impersonating thread.")
        self.check(c.get_last_error() == 1008)  # ERROR_NO_TOKEN: not impersonating.
        self.bind(self.k, "LockFileEx", [P, D, D, D, D, P], B)
        self.bind(self.k, "UnlockFileEx", [P, D, D, D, P], B)

    def crypt(self, value, *, decrypt=False):
        # Plaintext mode never needs or initializes DPAPI.
        if not hasattr(self, "crypto"):
            self.crypto = c.WinDLL("crypt32", use_last_error=True)
            self.bind(self.crypto, "CryptProtectData", [P, c.c_wchar_p, P, P, P, D, P], B)
            self.bind(self.crypto, "CryptUnprotectData", [P, P, P, P, P, D, P], B)
        if not value or len(value) > LIMIT:
            raise GmailError("Gmail encrypted OAuth data has an invalid size.")
        buffer, entropy = c.create_string_buffer(value), c.create_string_buffer(ENTROPY)
        source = Blob(len(value), c.cast(buffer, P))
        extra = Blob(len(ENTROPY), c.cast(entropy, P))
        output = Blob()
        function = self.crypto.CryptUnprotectData if decrypt else self.crypto.CryptProtectData
        try:
            # UI_FORBIDDEN only. Never CRYPTPROTECT_LOCAL_MACHINE (which permits other users).
            self.check(
                function(c.byref(source), None, c.byref(extra), None, None, 1, c.byref(output))
            )
            self.check(0 < output.size <= LIMIT)
            return c.string_at(output.data, output.size)
        finally:
            if output.data:
                self.k.LocalFree(output.data)

    @contextmanager
    def locked(self, filename):
        with self.security() as security:
            handle = self.k.CreateFileW(
                str(filename),
                READ | WRITE | READ_CONTROL,
                3,
                c.byref(security),
                4,
                OPEN_REPARSE | WRITE_THROUGH,
                None,  # OPEN_ALWAYS; no delete sharing.
            )
            error = c.get_last_error()
        if handle in {None, P(-1).value}:
            self.check(False, error_code=error)
        overlap = Overlapped()
        locked = False
        try:
            self.info(handle)
            self.private(handle)
            if self.final(handle).casefold() != str(filename).casefold():
                raise GmailError("Gmail token lock identity changed.")
            self.check(self.k.LockFileEx(handle, 2, 0, 1, 0, c.byref(overlap)))
            locked = True
            yield
        finally:
            if locked:
                self.k.UnlockFileEx(handle, 0, 1, 0, c.byref(overlap))
            self.k.CloseHandle(handle)

    def rename(self, handle, target):
        encoded = str(target).encode("utf-16-le")
        buffer = c.create_string_buffer(Rename.name.offset + len(encoded) + 2)
        info = c.cast(buffer, c.POINTER(Rename)).contents
        info.replace, info.root, info.length = 1, None, len(encoded)
        c.memmove(c.addressof(buffer) + Rename.name.offset, encoded, len(encoded))
        self.check(self.k.SetFileInformationByHandle(handle, 3, buffer, len(buffer)))


def key(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", value):
        raise GmailError("Invalid Gmail private file name.")
    return value


def location(value):
    if value is None:
        raise GmailError("Configure absolute Windows Gmail credential and token paths.")
    path = PureWindowsPath(str(value))
    path_parts(path)  # Reject UNC, device paths, ADS, reserved names and traversal.
    if path.is_relative_to(PureWindowsPath(str(PROJECT_ENV_FILE.parent))):
        raise GmailError("Gmail OAuth files must be outside the repository.")
    if {"static", "templates"} & {p.casefold() for p in path.parts}:
        raise GmailError("Gmail OAuth files must not be in public document directories.")
    key(path.name)
    return path


def paths(settings):
    try:
        client, token = (
            location(settings.gmail_credentials_file),
            location(settings.gmail_token_file),
        )
        if client == token or client.parent != token.parent:
            raise GmailError("Use separate OAuth files in the same private Gmail directory.")
        return client, token
    except STORAGE_ERRORS:
        raise GmailError(UNSAFE, reconnect=True) from None


def storage_mode(settings):
    mode = settings.gmail_windows_storage
    if mode not in {"dpapi", "plaintext_json"}:
        raise GmailError("Choose Windows Gmail storage: dpapi or plaintext_json.")
    return mode


class Vault:
    def __init__(self, api=None, *, storage="dpapi"):
        if storage not in {"dpapi", "plaintext_json"}:
            raise GmailError("Choose Windows Gmail storage: dpapi or plaintext_json.")
        self.storage = storage
        self.api = api or Native()
        if self.api.actor != SYSTEM:
            raise GmailError("Windows Gmail requires the NSSM LocalSystem identity.")
        self.store = WindowsStore(api=self.api, key_validator=key)

    def bytes(self, path):
        path = location(path)
        blob = self.store.read(path.parent, path.name, LIMIT + 1)
        if len(blob) > LIMIT:
            raise GmailError("Gmail private file exceeds the safe limit.")
        return blob

    def unseal(self, blob):
        envelope = json.loads(blob)
        if (
            not isinstance(envelope, dict)
            or set(envelope) != {"format", "payload"}
            or envelope["format"] != FORMAT
        ):
            raise GmailError(
                "Windows Gmail requires DPAPI-encrypted OAuth files; plaintext is refused.",
                reconnect=True,
            )
        value = json.loads(
            self.api.crypt(base64.b64decode(envelope["payload"], validate=True), decrypt=True)
        )
        if not isinstance(value, dict):
            raise GmailError("Invalid Gmail OAuth document.")
        return value

    def seal(self, value):
        plain = json.dumps(value, separators=(",", ":")).encode("utf-8")
        encrypted = self.api.crypt(plain)
        envelope = json.dumps(
            {"format": FORMAT, "payload": base64.b64encode(encrypted).decode("ascii")}
        ).encode("ascii")
        if len(envelope) > LIMIT or self.unseal(envelope) != value:
            raise GmailError("Gmail DPAPI encryption verification failed.")
        return envelope

    def read(self, path):
        blob = self.bytes(path)
        if self.storage == "dpapi":
            return self.unseal(blob)
        value = json.loads(blob)
        if not isinstance(value, dict) or "format" in value or "payload" in value:
            raise GmailError("Plaintext JSON mode requires an OAuth JSON object.")
        return value

    def serialize(self, value):
        if self.storage == "dpapi":
            return self.seal(value)
        if not isinstance(value, dict) or "format" in value or "payload" in value:
            raise GmailError("Plaintext JSON mode requires an OAuth JSON object.")
        blob = json.dumps(value, separators=(",", ":")).encode("utf-8")
        if len(blob) > LIMIT:
            raise GmailError("Gmail OAuth document exceeds the safe limit.")
        return blob

    def require_absent(self, path):
        path = location(path)
        with self.store.root(path.parent) as canonical:
            try:
                with self.api.open(canonical + "\\" + path.name):
                    pass
            except OSError as error:
                if (getattr(error, "winerror", None) or error.errno) == 2:
                    return
                raise
        raise GmailError("Configured OAuth destination already exists; nothing overwritten.")

    def publish(self, path, value):
        path = location(path)
        # CREATE_NEW: enrollment must never overwrite existing credentials/tokens.
        with self.store.root(path.parent):
            self.store.publish(path.parent, path.name, self.serialize(value))
        if self.read(path) != value:
            raise GmailError("Gmail OAuth file verification failed.")

    def persist(self, path, value):
        path = location(path)
        with self.store.root(path.parent) as canonical:
            self.read(path)  # Validate the private destination before replacement.
            target = canonical + "\\" + path.name
            temporary = canonical + "\\gmail-refresh-" + uuid4().hex + ".tmp"
            blob = self.serialize(value)
            renamed = False
            with self.api.open(temporary, create=True) as handle:
                try:
                    self.api.info(handle)
                    self.api.private(handle)
                    if self.api.final(handle).casefold() != temporary.casefold():
                        raise GmailError("Gmail refresh file identity changed.")
                    self.api.write(handle, blob)  # FlushFileBuffers before rename.
                    self.api.rename(handle, target)  # Same-directory, same-NTFS-volume replacement.
                    renamed = True
                    self.api.info(handle)
                    self.api.private(handle)
                    if self.api.final(handle).casefold() != target.casefold():
                        raise GmailError("Gmail token identity changed during refresh.")
                except Exception:
                    if not renamed:
                        self.api.delete(handle)  # Only our newly created temporary handle.
                    raise
            if self.read(path) != value:
                raise GmailError("Gmail refreshed token verification failed.")


@contextmanager
def token_lock(settings):
    try:
        client, token = paths(settings)
        vault = Vault(storage=storage_mode(settings))
        with vault.store.root(token.parent) as canonical:
            with vault.api.locked(canonical + "\\" + key(token.name + ".lock")):
                yield client, token
    except STORAGE_ERRORS:
        raise GmailError(UNSAFE, reconnect=True) from None


def read(path, *, storage="dpapi"):
    try:
        return Vault(storage=storage).read(path)
    except STORAGE_ERRORS:
        raise GmailError(UNSAFE, reconnect=True) from None


def persist(path, serialized, *, storage="dpapi"):
    try:
        Vault(storage=storage).persist(path, json.loads(serialized))
    except STORAGE_ERRORS:
        raise GmailError(UNSAFE, reconnect=True) from None
