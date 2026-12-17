import json
import os
import time

import httplib2
from google.auth.exceptions import RefreshError, TransportError
from google.oauth2.credentials import Credentials
from google_auth_httplib2 import AuthorizedHttp, Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from .config import Problem, atomic, read

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REAUTH = "Gmail authorization missing or revoked. Contact the mailbox administrator."


def oauth_file(path):
    if os.name == "nt":
        from jobmitra.modules.email_studio.gmail_windows import Vault

        return Vault(storage="dpapi").read(path)
    return json.loads(read(path, secret=True))


def save_token(path, serialized):
    if os.name == "nt":
        from jobmitra.modules.email_studio.gmail_windows import Vault

        Vault(storage="dpapi").persist(path, json.loads(serialized))
    else:
        atomic(path, serialized)


def client(settings):
    config = oauth_file(settings.credentials)
    desktop = config.get("installed", {})
    if (
        desktop.get("auth_uri")
        not in (
            "https://accounts.google.com/o/oauth2/auth",
            "https://accounts.google.com/o/oauth2/v2/auth",
        )
        or desktop.get("token_uri") != TOKEN_URL
    ):
        raise Problem("Use a Google Desktop OAuth client.")
    return desktop


def validate(creds):
    if (
        not creds.refresh_token
        or set(creds.scopes or []) != {SCOPE}
        or set(creds.granted_scopes or [SCOPE]) != {SCOPE}
    ):
        raise Problem("Authorize offline access with Gmail read-only permission only.")


def retry(operation):
    for delay in (1, 2, 4, None):
        try:
            return operation()
        except HttpError as e:
            if e.resp.status == 401:
                raise Problem(REAUTH) from None
            limited = e.resp.status == 429 or (
                e.resp.status == 403 and b"ratelimit" in e.content.lower()
            )
            if not limited and e.resp.status not in (408, 500, 502, 503, 504):
                raise Problem(
                    f"Gmail request failed (HTTP {e.resp.status}). Check access and retry."
                ) from None
            message = (
                "Gmail rate limit reached. Retry later."
                if limited
                else "Gmail unavailable. Retry later."
            )
        except RefreshError as e:
            if not e.retryable:
                raise Problem(REAUTH) from None
            message = "Google could not refresh access. Retry later."
        except (TransportError, httplib2.HttpLib2Error, OSError):
            message = "Google is unreachable. Check the network and retry."
        if delay is None:
            raise Unavailable(message)
        time.sleep(delay)


class Unavailable(Problem):
    """Mailbox-wide failure after bounded retries."""


class Gmail:
    def __init__(self, settings, creds=None):
        self.settings = settings
        self.initial = creds is not None
        if creds is None:
            if not settings.token.exists() or not settings.account():
                raise Problem(REAUTH)
            desktop = client(settings)
            info = oauth_file(settings.token)
            if (
                info.get("token_uri") != TOKEN_URL
                or info.get("scopes") != [SCOPE]
                or any(info.get(k) != desktop[k] for k in ("client_id", "client_secret"))
            ):
                raise Problem(REAUTH)
            creds = Credentials.from_authorized_user_info(info, scopes=[SCOPE])
        validate(creds)
        self.creds = creds
        self.transport = httplib2.Http(timeout=30)
        http = AuthorizedHttp(creds, http=self.transport, max_refresh_attempts=0)
        self.users = build(
            "gmail", "v1", http=http, cache_discovery=False, static_discovery=True
        ).users()

    def refresh(self):
        retry(lambda: self.creds.refresh(Request(self.transport)))
        validate(self.creds)
        if not self.initial:
            save_token(self.settings.token, self.creds.to_json())

    def call(self, request):
        if not self.creds.valid:
            self.refresh()

        def execute():
            try:
                return request.execute(num_retries=0)
            except HttpError as e:
                if e.resp.status != 401:
                    raise
                self.refresh()
                return request.execute(num_retries=0)

        return retry(execute)

    def profile(self):
        address = self.call(self.users.getProfile(userId="me"))["emailAddress"].lower()
        self.settings.verify(address)
        return address

    def pages(self, start, end):
        query = (
            f"after:{start // 1000 - 2} before:{end // 1000 + 2} "
            "-in:sent -in:drafts -in:spam -in:trash"
        )
        token = None
        while True:
            page = self.call(
                self.users.messages().list(
                    userId="me",
                    q=query,
                    includeSpamTrash=False,
                    pageToken=token,
                    maxResults=50,
                    fields="nextPageToken,messages/id",
                )
            )
            yield [item["id"] for item in page.get("messages", [])]
            token = page.get("nextPageToken")
            if not token:
                break

    def message(self, mid):
        return self.call(self.users.messages().get(userId="me", id=mid, format="full"))

    def attachment(self, mid, aid):
        return self.call(
            self.users.messages().attachments().get(userId="me", messageId=mid, id=aid)
        )
