import re
import time
from urllib.parse import urlsplit

import httplib2
from google.auth.exceptions import RefreshError, TransportError
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from jobmitra.modules.email_studio import gmail_oauth as oauth

from .config import Problem

REAUTH = "Gmail authorization missing or revoked. Authorize Gmail send and read-only access."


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


class ReadOnlyHTTP:
    """The shared bearer can send. Only allow the three Inbox GET resources here."""

    def __init__(self, settings):
        self.settings = settings
        self.transport = httplib2.Http(timeout=30)
        self.value = None

    def authorize(self, rejected=None):
        if rejected or not self.value or not self.value.valid:
            try:
                self.value = oauth.credentials(self.settings, shared=True, rejected=rejected)
            except oauth.GmailError as exc:
                if exc.reconnect:
                    raise Problem(REAUTH) from None
                raise TransportError("Gmail authorization temporarily unavailable.") from None
        return self.value.token

    def request(self, uri, method="GET", body=None, headers=None, **kwargs):
        url = urlsplit(uri)
        if (
            method != "GET"
            or body is not None
            or url.scheme != "https"
            or url.netloc != "gmail.googleapis.com"
            or not re.fullmatch(
                r"/gmail/v1/users/me/messages(?:/[\w-]+(?:/attachments/[\w-]+)?)?", url.path
            )
        ):
            raise Problem("Unexpected Gmail Inbox operation.")

        def fetch(token):
            return self.transport.request(
                uri,
                method="GET",
                redirections=0,
                headers={**(headers or {}), "authorization": "Bearer " + token},
            )

        token = self.authorize()
        response, content = fetch(token)
        if response.status == 401:
            return fetch(self.authorize(rejected=token))
        return response, content


class Gmail:
    def __init__(self, settings):
        self.settings = settings
        self.http = ReadOnlyHTTP(settings.oauth)
        self.users = build(
            "gmail", "v1", http=self.http, cache_discovery=False, static_discovery=True
        ).users()

    def call(self, request):
        return retry(lambda: request.execute(num_retries=0))

    def profile(self):
        # Authorization verifies users/me/profile before releasing the access token.
        retry(self.http.authorize)
        return self.settings.expected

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
