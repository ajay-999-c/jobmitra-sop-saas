"""Shared Gmail Desktop OAuth for Email Studio and Inbox. Never log raw OAuth/API errors."""

import contextlib
import hashlib
import http.client
import json
import os
import stat
import sys
import tempfile
import threading

from jobmitra.core.config import PROJECT_ENV_FILE

SCOPE = "https://www.googleapis.com/auth/gmail.send"
READ_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
SCOPES = (SCOPE, READ_SCOPE)
TOKEN_URI = "https://oauth2.googleapis.com/token"
TIMEOUT = 15
_lock = threading.RLock()
_reconnect_tokens = set()


class GmailError(Exception):
    def __init__(self, reason, *, unknown=False, reconnect=False, diagnostic=None):
        self.diagnostic = diagnostic
        self.reason, self.unknown, self.reconnect = reason, unknown, reconnect
        super().__init__(reason)


def _private_file(path, *, storage="dpapi"):
    if sys.platform == "win32":
        from .gmail_windows import read

        return read(path, storage=storage)
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or stat.S_IMODE(info.st_mode) != 0o600
        or info.st_uid != os.geteuid()
        or info.st_nlink != 1
    ):
        raise GmailError("Gmail OAuth files must be private owner-only regular files (600).")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(fd, "r", encoding="utf-8") as stream:
        if os.fstat(stream.fileno()) != info:
            raise GmailError("Gmail OAuth file changed during validation.")
        return json.load(stream)


def _paths(settings):
    if sys.platform == "win32":
        from .gmail_windows import paths

        return paths(settings)
    credentials, token = settings.gmail_credentials_file, settings.gmail_token_file
    if not credentials or not token or not credentials.is_absolute() or not token.is_absolute():
        raise GmailError("Configure absolute external Gmail credentials and token paths.")
    if credentials == token or credentials.parent != token.parent:
        raise GmailError("Use separate OAuth files in the same private Gmail directory.")
    for path in (credentials, token):
        if path.resolve().is_relative_to(PROJECT_ENV_FILE.parent.resolve()):
            raise GmailError("Gmail OAuth files must be outside the repository.")
        if any(p.is_symlink() for p in (path, *path.parents)):
            raise GmailError("Gmail OAuth paths must not contain symbolic links.")
    parent = token.parent.stat()
    if stat.S_IMODE(parent.st_mode) != 0o700 or parent.st_uid != os.geteuid():
        raise GmailError("The Gmail directory must be owned by this user with mode 700.")
    return credentials, token


@contextlib.contextmanager
def token_lock(settings):
    if sys.platform == "win32":
        from .gmail_windows import token_lock as windows_lock

        with _lock, windows_lock(settings) as files:
            yield files
        return
    # flock protects independent Uvicorn workers as well as concurrent threads.
    import fcntl

    with _lock:
        credentials, token = _paths(settings)
        fd = os.open(str(token) + ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.geteuid()
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_nlink != 1
            ):
                raise GmailError("Unsafe Gmail token lock file.")
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield credentials, token
        finally:
            os.close(fd)


def _persist(path, credentials, *, storage="dpapi"):
    if sys.platform == "win32":
        from .gmail_windows import persist

        persist(path, credentials.to_json(), storage=storage)
        return
    fd, name = tempfile.mkstemp(prefix=".gmail-refresh-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(credentials.to_json())
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def validate_oauth_pair(client, token, *, shared=False):
    """A legacy send-only grant may still send. Inbox always requires the exact pair."""
    scopes = token.get("scopes") if isinstance(token, dict) else None
    if (
        not isinstance(client, dict)
        or not isinstance(scopes, list)
        or not all(isinstance(s, str) for s in scopes)
        or len(set(scopes)) != len(scopes)
        or not (set(scopes) == set(SCOPES) or (not shared and scopes == [SCOPE]))
        or client.get("token_uri", TOKEN_URI) != TOKEN_URI
        or token.get("token_uri") != TOKEN_URI
        or not client.get("client_id")
        or not client.get("client_secret")
        or token.get("client_id") != client.get("client_id")
        or token.get("client_secret") != client.get("client_secret")
        or not token.get("refresh_token")
    ):
        raise GmailError(
            "Check the Gmail OAuth pair. Inbox requires gmail.send and gmail.readonly.",
            reconnect=True,
            diagnostic="required",
        )


def profile_email(token):
    # Fixed destination, no redirects or retries to other hosts.
    connection = http.client.HTTPSConnection("gmail.googleapis.com", timeout=TIMEOUT)
    try:
        connection.request(
            "GET", "/gmail/v1/users/me/profile", headers={"Authorization": "Bearer " + token}
        )
        response = connection.getresponse()
        if response.status == 401:
            raise Rejected(
                "Gmail rejected the access token.", reconnect=True, diagnostic="profile_rejected"
            )
        if response.status != 200:
            raise GmailError(
                "Cannot verify the Gmail profile.",
                reconnect=response.status == 403,
                diagnostic="profile_denied" if response.status == 403 else "profile",
            )
        return json.loads(response.read(65536))["emailAddress"].lower()
    except (http.client.HTTPException, OSError, ValueError, TypeError, KeyError, AttributeError):
        raise GmailError("Cannot verify the Gmail profile.", diagnostic="profile") from None
    finally:
        connection.close()


class Rejected(GmailError):
    """A profile GET may be retried after one synchronized refresh."""


def verify_access(settings, value, scopes):
    if not value.refresh_token:
        raise GmailError("Gmail offline access is missing.", reconnect=True, diagnostic="offline")
    if not value.valid:
        raise GmailError(
            "Gmail access token is invalid.", reconnect=True, diagnostic="token_invalid"
        )
    if set(value.scopes or ()) != set(scopes) or (
        value.granted_scopes is not None and set(value.granted_scopes) != set(scopes)
    ):
        raise GmailError(
            "Gmail did not grant the required permissions.",
            reconnect=True,
            diagnostic="permissions",
        )
    if READ_SCOPE in scopes and profile_email(value.token) != settings.gmail_sender.lower():
        raise GmailError(
            "Gmail profile does not match JOBMITRA_GMAIL_SENDER.",
            reconnect=True,
            diagnostic="mailbox",
        )


def _load(settings, paths, shared):
    client_path, token_path = paths
    storage = settings.gmail_windows_storage
    document = _private_file(client_path, storage=storage)
    client = document.get("installed") if isinstance(document, dict) else None
    token = _private_file(token_path, storage=storage)
    validate_oauth_pair(client, token, shared=shared)
    return client, token


def inbox_configured(settings):
    """Offline status only. Never trigger refresh or network traffic on inbox page load."""
    try:
        with token_lock(settings) as paths:
            _load(settings, paths, True)
        return True
    except (GmailError, OSError, ValueError, TypeError, KeyError):
        return False


def refreshed(settings, client, token):
    from google.auth.exceptions import RefreshError
    from google.oauth2.credentials import Credentials
    from google_auth_httplib2 import Request
    from httplib2 import Http

    scopes = token["scopes"]
    value = Credentials.from_authorized_user_info(token, scopes=scopes)
    # Normalize failures here, before the Windows token lock can interpret a network
    # OSError as a vault/ACL failure. Never forward Google's response or exception text.
    try:
        value.refresh(Request(http=Http(timeout=TIMEOUT)))
    except RefreshError as exc:
        details = next((arg for arg in exc.args if isinstance(arg, dict)), {})
        reason = details.get("error")
        diagnostic = "refresh" if exc.retryable else "token_invalid"
        if reason == "invalid_client":
            diagnostic = "client_rejected"
        elif reason == "invalid_scope":
            diagnostic = "permissions"
        raise GmailError(
            "Gmail refresh failed. Check authorization.",
            reconnect=not exc.retryable,
            diagnostic=diagnostic,
        ) from None
    except Exception:
        raise GmailError(
            "Gmail authorization service is temporarily unavailable.", diagnostic="refresh"
        ) from None
    verify_access(settings, value, scopes)
    validate_oauth_pair(client, json.loads(value.to_json()), shared=READ_SCOPE in scopes)
    return value


def credentials(settings, *, shared=False, rejected=None, force_refresh=False):
    """Re-read under the process and OS locks. A concurrent refresh wins over a stale 401."""
    from google.auth.exceptions import TransportError
    from google.oauth2.credentials import Credentials

    try:
        with token_lock(settings) as paths:
            client, token = _load(settings, paths, shared)
            value = Credentials.from_authorized_user_info(token, scopes=token["scopes"])
            if hashlib.sha256((value.token or "").encode()).hexdigest() in _reconnect_tokens:
                raise GmailError(
                    "Gmail rejected this authorization. Reconnect required.", reconnect=True
                )
            if not force_refresh and value.valid and value.token != rejected:
                try:
                    verify_access(settings, value, token["scopes"])
                    return value
                except Rejected:
                    pass
            value = refreshed(settings, client, token)
            _save_token(paths[1], value, storage=settings.gmail_windows_storage)
            return value
    except GmailError:
        raise
    except (TransportError, http.client.HTTPException, TimeoutError, ConnectionError):
        raise GmailError("Gmail authorization service is temporarily unavailable.") from None
    except (OSError, ValueError, KeyError, TypeError):
        raise GmailError(
            "Gmail OAuth files are missing, invalid or unsafe.", reconnect=True
        ) from None
    except Exception:
        raise GmailError("Gmail authorization is unavailable.") from None


def _enrollment_files(settings, paths):
    """Read only through the configured private store. Never treat an unsafe file as absent."""
    client_path, token_path = paths
    storage = settings.gmail_windows_storage
    document = _private_file(client_path, storage=storage)
    client = document.get("installed") if isinstance(document, dict) else None
    if (
        not isinstance(client, dict)
        or not client.get("client_id")
        or not client.get("client_secret")
        # Older send-only exports can omit these fields. All requests use pinned endpoints.
        or client.get("token_uri", TOKEN_URI) != TOKEN_URI
        or client.get("auth_uri", "https://accounts.google.com/o/oauth2/v2/auth")
        not in {
            "https://accounts.google.com/o/oauth2/auth",
            "https://accounts.google.com/o/oauth2/v2/auth",
        }
    ):
        raise GmailError("Use the configured Google Desktop OAuth client.", diagnostic="client")
    if sys.platform == "win32":
        from .gmail_windows import STORAGE_ERRORS, Vault

        vault = Vault(storage=storage)
        try:
            previous = vault.read(token_path)
        except STORAGE_ERRORS:
            vault.require_absent(token_path)
            previous = None
    else:
        try:
            previous = _private_file(token_path)
        except FileNotFoundError:
            previous = None
    return client, previous


def needs_consent(settings):
    """Read through the private store first. Bad ACLs are not a reason to request consent."""
    with token_lock(settings) as paths:
        client, saved = _enrollment_files(settings, paths)
        try:
            validate_oauth_pair(client, saved, shared=True)
        except GmailError:
            return True
        return False


def replace_grant(settings, consent):
    """Do not hold up sending during browser consent or clobber a concurrent refresh."""
    with token_lock(settings) as paths:
        client, previous = _enrollment_files(settings, paths)
    candidate = consent(client)
    try:
        validate_oauth_pair(client, candidate, shared=True)
    except GmailError:
        raise GmailError("Invalid replacement grant.", diagnostic="permissions") from None
    with token_lock(settings) as paths:
        if (client, previous) != _enrollment_files(settings, paths):
            raise GmailError(
                "Gmail files changed during consent. Run authorization again.", diagnostic="changed"
            )
        value = refreshed(settings, client, candidate)
        _save_token(paths[1], value, storage=settings.gmail_windows_storage, new=previous is None)


def _save_token(path, value, *, storage, new=False):
    try:
        if new and sys.platform == "win32":
            from .gmail_windows import Vault

            Vault(storage=storage).publish(path, json.loads(value.to_json()))
        else:
            _persist(path, value, storage=storage)
    except Exception:
        raise GmailError("Gmail token persistence failed.", diagnostic="write") from None
