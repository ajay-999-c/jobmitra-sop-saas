"""Explicit Mac/Windows Gmail sending. Never log raw OAuth/API errors."""

import base64
import hashlib
import http.client
import json
import re
import ssl
import sys
import zlib
from email.message import EmailMessage
from email.utils import formataddr, formatdate
from functools import lru_cache
from html.parser import HTMLParser
from urllib.parse import urlsplit

from jobmitra.core.config import PROJECT_ENV_FILE

from .gmail_oauth import (
    SCOPE,
    TIMEOUT,
    TOKEN_URI,
    GmailError,
    _persist,
    _reconnect_tokens,
    credentials,
    token_lock,
    validate_oauth_pair,
    verify_access,
)

__all__ = [
    "SCOPE",
    "TOKEN_URI",
    "GmailError",
    "_persist",
    "credentials",
    "token_lock",
    "validate_oauth_pair",
    "verify_access",
    "connection_status",
    "send",
    "message",
    "validate_configuration",
    "address",
    "fingerprint",
    "sender_header",
    "approved_logo",
]


def address(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", value
    ):
        raise GmailError("A single valid email address is required.")
    local, domain = value.rsplit("@", 1)
    if (
        len(value) > 254
        or len(local) > 64
        or local.startswith(".")
        or local.endswith(".")
        or ".." in local
        or any(
            not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in domain.split(".")
        )
    ):
        raise GmailError("A single valid email address is required.")
    return value.lower()


def sender_header(settings):
    name = getattr(settings, "gmail_sender_name", "Jobmitra")
    if (
        not isinstance(name, str)
        or len(name) > 200
        or any(ord(char) < 32 or ord(char) == 127 for char in name)
    ):
        raise GmailError(
            "Use a sender display name up to 200 characters without control characters."
        )
    return formataddr((name.strip(), address(settings.gmail_sender)), charset="utf-8")


def validate_configuration(settings):
    if not settings.gmail_enabled:
        return
    if not settings.unified_v12_enabled or settings.gmail_mode not in {"test", "live"}:
        raise GmailError("Gmail requires enabled V12 and an explicit test or live mode.")
    if settings.gmail_deployment == "windows_office":
        from jobmitra.core.office_lan import OfficePolicy

        from .gmail_windows import storage_mode

        storage_mode(settings)

        try:
            policy = OfficePolicy.from_settings(settings)
        except RuntimeError:
            raise GmailError("Gmail requires a valid explicit Office LAN policy.") from None
        if sys.platform != "win32" or not policy.enabled:
            raise GmailError("Windows Gmail requires Windows and explicit Office LAN mode.")
    elif settings.gmail_deployment != "mac_loopback" or (
        sys.platform != "darwin"
        or not settings.unified_v12_local_direct_editing
        or settings.office_lan_enabled
    ):
        raise GmailError(
            "Gmail sending requires explicit Mac loopback development in test or live mode."
        )
    sender_header(settings)
    if settings.gmail_mode == "test" and (
        address(settings.gmail_test_recipient) != "pooja.jobmitra@gmail.com"
    ):
        raise GmailError("Phase 1 permits only the approved Pooja test recipient.")
    try:
        if any(int(x) <= 0 for x in settings.gmail_test_job_ids.split(",") if x.strip()):
            raise ValueError
    except ValueError:
        raise GmailError("Gmail test JD IDs must be positive canonical IDs.") from None


def connection_status(settings):
    if not settings.gmail_enabled:
        return {"status": "Gmail Disabled", "enabled": False}
    try:
        validate_configuration(settings)
        credentials(settings)
        return {
            "status": "Gmail Connected",
            "enabled": True,
            "mode": settings.gmail_mode,
            "deployment": settings.gmail_deployment,
            "test_mode": settings.gmail_mode == "test",
            "actual_recipient": (
                address(settings.gmail_test_recipient) if settings.gmail_mode == "test" else None
            ),
            "sender": settings.gmail_sender,
        }
    except GmailError as error:
        return {
            "status": "Reconnect Required" if error.reconnect else "Gmail Unavailable",
            "enabled": False,
            "detail": error.reason,
        }


@lru_cache(maxsize=1)
def approved_logo():
    source = (
        PROJECT_ENV_FILE.parent / "Jobmitra_Unified_Workspace_V12_Companies_Integrated (1).html"
    ).read_text(encoding="utf-8")
    document = json.loads(re.search(r'const EMAIL_STUDIO_DOCUMENT=("(?:\\.|[^"\\])*");', source)[1])
    return re.search(r"const LOGO_DATA_URL = '(data:image/jpeg;base64,[^']+)';", document)[1]


class _ReviewedHTML(HTMLParser):
    tags = frozenset(
        "table tbody thead tr td th div p span a img br b strong small h1 h2 h3 ul ol li".split()
    )

    def handle_starttag(self, tag, attrs):
        if tag not in self.tags:
            raise GmailError("Email contains unsupported HTML content.")
        for name, value in attrs:
            value = value or ""
            if name.startswith("on") or name not in {
                "style",
                "class",
                "id",
                "role",
                "aria-label",
                "width",
                "height",
                "align",
                "valign",
                "border",
                "cellpadding",
                "cellspacing",
                "bgcolor",
                "colspan",
                "rowspan",
                "alt",
                "title",
                "href",
                "src",
                "target",
                "rel",
            }:
                raise GmailError("Email contains unsupported HTML attributes.")
            if name == "src" and (tag != "img" or value != approved_logo()):
                raise GmailError("Only the approved inline Jobmitra logo is permitted.")
            if name == "href":
                url = urlsplit(value)
                if (
                    url.scheme not in {"https", "http", "mailto", "tel"}
                    or url.username
                    or url.password
                    or "\r" in value
                    or "\n" in value
                ):
                    raise GmailError("Email contains an unsafe link.")
            if name == "style" and re.search(r"url\s*\(|expression|@|javascript|\\", value, re.I):
                raise GmailError("Email contains unsafe inline styling.")

    handle_startendtag = handle_starttag

    def handle_endtag(self, tag):
        if tag not in self.tags:
            raise GmailError("Email contains unsupported HTML content.")

    def handle_decl(self, decl):
        raise GmailError("Email declarations are unsupported.")


def message(settings, data, reference, *, recipient=None, recipients=None):
    from .offer_attachments import for_draft

    attachment = for_draft(data)
    if re.search(
        r"\[(?:company|candidate name|position|job title|location|interview round|interview date|"
        r"interview time|date|time|day)\]",
        data.subject + data.plain + data.html,
        re.I,
    ):
        raise GmailError("Complete missing contextual fields before sending this email.")
    from .selection_email import reviewed_body

    _ReviewedHTML(convert_charrefs=True).feed(reviewed_body(data))
    if not data.plain.strip() or not data.html.strip():
        raise GmailError("Review both the email preview and subject before sending.")
    result = EmailMessage()
    result["From"] = sender_header(settings)
    if settings.gmail_mode == "live" and recipient is None and recipients is None:
        raise GmailError("Resolve the canonical candidate recipient before live sending.")
    if recipients is not None:
        for kind, header in [("TO", "To"), ("CC", "Cc"), ("BCC", "Bcc")]:
            items = [
                formataddr((r["name"], address(r["email"])), charset="utf-8")
                for r in recipients
                if r["type"] == kind
            ]
            if items:
                result[header] = ", ".join(items)
    else:
        result["To"] = address(
            recipient if recipient is not None else settings.gmail_test_recipient
        )
    result["Subject"] = data.subject
    result["Date"] = formatdate(localtime=False)
    result["Message-ID"] = f"<jobmitra-{reference}@{settings.gmail_sender.split('@')[1]}>"
    result.set_content(data.plain)
    logo = approved_logo()
    rendered = data.html.replace(logo, "cid:jobmitra-logo")
    result.add_alternative(rendered, subtype="html")
    if logo in data.html:
        result.get_payload()[1].add_related(
            base64.b64decode(logo.split(",", 1)[1]),
            maintype="image",
            subtype="jpeg",
            cid="<jobmitra-logo>",
            disposition="inline",
        )
    if attachment:
        source = (
            data._mou_attachment
            if data.template_id == "mou"
            else data._offer_attachment
            if getattr(data, "offer_document_id", None)
            else data.attachment
        )
        blob, mime = source.checked
        maintype, subtype = mime.split("/", 1)
        result.add_attachment(
            blob, maintype=maintype, subtype=subtype, filename=attachment["filename"]
        )
    # Only backend-validated recipients and bounded validated bytes enter MIME.
    return base64.urlsafe_b64encode(result.as_bytes()).decode("ascii")


class _SingleRequestHTTP:
    """No transport-level reconnect/retry: a lost POST response is ambiguous.

    httplib2 itself retries some socket failures even when execute(num_retries=0).
    A one-shot stdlib HTTPS transport avoids that hidden resend path.
    """

    def __init__(self, token):
        self.token = token

    def request(self, uri, method="GET", body=None, headers=None, **kwargs):
        from httplib2 import Response

        url = urlsplit(uri)
        if (
            (url.scheme, url.hostname, method, url.path)
            != ("https", "gmail.googleapis.com", "POST", "/gmail/v1/users/me/messages/send")
            or url.username
            or url.password
            or url.port not in {None, 443}
        ):
            raise GmailError("Unexpected Gmail transport destination.")
        connection = http.client.HTTPSConnection(
            url.hostname, timeout=TIMEOUT, context=ssl.create_default_context()
        )
        try:
            headers = {k.lower(): v for k, v in (headers or {}).items()}
            headers.update({"authorization": "Bearer " + self.token, "accept-encoding": "identity"})
            connection.request(
                method,
                url.path + ("?" + url.query if url.query else ""),
                body=body,
                headers=headers,
            )
            response = connection.getresponse()
            content = response.read(1024 * 1024 + 1)
            if len(content) > 1024 * 1024:
                raise GmailError("Gmail response exceeded the safe limit.", unknown=True)
            metadata = {k.lower(): v for k, v in response.getheaders()}
            encoding = metadata.get("content-encoding", "identity").lower()
            if encoding in {"gzip", "deflate"}:
                decoder = zlib.decompressobj(
                    16 + zlib.MAX_WBITS if encoding == "gzip" else zlib.MAX_WBITS
                )
                content = decoder.decompress(content, 1024 * 1024 + 1)
                if len(content) > 1024 * 1024 or not decoder.eof:
                    raise GmailError(
                        "Gmail compressed response was incomplete or oversized.", unknown=True
                    )
                metadata.pop("content-encoding", None)
                metadata["content-length"] = str(len(content))
            elif encoding != "identity":
                raise GmailError("Unsupported Gmail response encoding.", unknown=True)
            return Response({**metadata, "status": str(response.status)}), content
        finally:
            connection.close()


def send(settings, raw):
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError

    value = credentials(settings)  # OAuth/refresh errors are known pre-send failures.
    try:
        service = build(
            "gmail",
            "v1",
            http=_SingleRequestHTTP(value.token),
            cache_discovery=False,
            static_discovery=True,
        )
        result = (
            service.users().messages().send(userId="me", body={"raw": raw}).execute(num_retries=0)
        )
        if not result.get("id"):
            raise GmailError("Gmail response lacked an acceptance reference.", unknown=True)
        return {"message_id": result["id"], "thread_id": result.get("threadId")}
    except HttpError as error:
        status = error.resp.status
        if status == 401:
            _reconnect_tokens.add(hashlib.sha256(value.token.encode()).hexdigest())
        raise GmailError(
            f"Gmail returned HTTP {status}." + (" Reconnect required." if status == 401 else ""),
            unknown=status >= 500 or status == 408,
            reconnect=status == 401,
        ) from None
    except GmailError:
        raise
    except Exception:
        # Never expose request bodies, Authorization headers or Google's raw errors.
        raise GmailError(
            "Gmail send response was interrupted; do not automatically retry.", unknown=True
        ) from None


def fingerprint(data, *, mode="test"):
    # Snapshot validation is not email content. Preserve old claim hashes across
    # recipient-context API upgrades and do not authorize duplicate deliveries.
    body = data.model_dump(
        mode="json",
        exclude={
            "reference",
            "resend_of",
            "confirm_resend",
            "recipient_context",
            "review_digest",
            "draft_context",
            "acknowledge_recipient_risk",
        },
    )
    if data.attachment is None:
        body.pop("attachment", None)
    else:
        body["attachment"] = data.attachment.metadata()
    if getattr(data, "mou_document_id", None) is None:
        body.pop("mou_document_id", None)
    if getattr(data, "offer_document_id", None) is None:
        body.pop("offer_document_id", None)
    if data.communication is None:
        body.pop("communication", None)
    elif "communication" in body:
        body["communication"].pop("context_hash", None)
    if data.recipients is None:
        body.pop("recipients", None)
        body.pop("context_fields", None)
    else:
        body["recipients"] = sorted(
            [{k: r[k] for k in ("type", "email", "name")} for r in body["recipients"]],
            key=lambda r: (r["type"], r["email"], r["name"]),
        )
        for key in ("intended_recipient", "actual_recipient", "cc", "bcc", "context_fields"):
            body.pop(key, None)
    if mode != "test":
        body["delivery_mode"] = mode
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
