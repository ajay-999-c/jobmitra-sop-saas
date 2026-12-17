"""Gmail full messages to portable metadata and private, inert files."""

import base64
import hashlib
import io
import json
import re
import zipfile
from datetime import UTC, datetime
from email import policy
from email.message import EmailMessage
from email.utils import parseaddr
from html.parser import HTMLParser
from urllib.parse import urlsplit

from .config import Problem, atomic, checked, read

MAX_BODY = 8 * 1024 * 1024


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text = []
        self.hidden = 0
        self.links = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "template", "head", "iframe", "object"):
            self.hidden += 1
        if self.hidden:
            return
        if tag in ("br", "p", "div", "li", "tr", "blockquote"):
            self.text.append("\n")
        if tag == "a":
            href = dict(attrs).get("href") or ""
            try:
                if urlsplit(href).hostname in (
                    "drive.google.com",
                    "docs.google.com",
                ) and href.startswith("https://"):
                    self.links.append(href)
            except ValueError:
                pass

    def handle_endtag(self, tag):
        if tag in ("script", "style", "template", "head", "iframe", "object"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.text.append(data)


def headers(part):
    message = EmailMessage(policy=policy.default)
    for header in part.get("headers", []):
        key = header["name"]
        if key.lower() in (
            "from",
            "subject",
            "message-id",
            "content-type",
            "content-disposition",
            "reply-to",
            "to",
            "cc",
            "content-id",
        ):
            message.set_raw(key, re.sub(r"[\r\n]+", " ", header["value"]))
    return message


def decode_bytes(data, charset=None):
    for codec in (charset, "utf-8-sig", "cp1252"):
        if codec:
            try:
                return data.decode(codec)
            except (LookupError, UnicodeError, ValueError):
                pass
    return data.decode("utf-8", errors="replace")


def load_bytes(gmail, mid, body, limit):
    source = gmail.attachment(mid, body["attachmentId"]) if body.get("attachmentId") else body
    data = source.get("data", "")
    if len(data) > 4 * ((limit + 2) // 3) or (
        not data and "data" not in source and body.get("size") != 0
    ):
        raise Problem("Missing or oversized MIME content.")
    raw = base64.b64decode(data + "=" * (-len(data) % 4), altchars=b"-_", validate=True)
    if len(raw) > limit or any(
        int(item.get("size", len(raw))) != len(raw) for item in (body, source)
    ):
        raise Problem("Incomplete attachment or body. Retry the message.")
    return raw


def validate_file(ext, raw):
    if ext == "pdf":
        valid = raw.startswith(b"%PDF-") and b"%%EOF" in raw[-2048:]
    elif ext == "doc":
        valid = (
            raw.startswith(bytes.fromhex("d0cf11e0a1b11ae1"))
            and len(raw) >= 512
            and "WordDocument".encode("utf-16le") in raw
        )
    elif ext == "rtf":
        valid = raw.lstrip().startswith(b"{\\rtf") and raw.rstrip().endswith(b"}")
    elif ext == "txt":
        valid = b"\0" not in raw and not raw.startswith(
            (b"MZ", b"PK\x03\x04", b"%PDF-", b"\x7fELF")
        )
    elif ext == "docx":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as doc:
                names = doc.namelist()
                valid = (
                    "[Content_Types].xml" in names
                    and "word/document.xml" in names
                    and not any(n.lower().endswith("vbaproject.bin") for n in names)
                )
        except (ValueError, zipfile.BadZipFile, UnicodeError):
            valid = False
    else:
        return "unsupported"
    return "validated" if valid and raw else "suspicious"


def save_file(settings, gmail, folder, mid, part, key, filename, mime, inline):
    body = part["body"]
    ext = filename.rpartition(".")[2].lower() if "." in filename else ""
    if not re.fullmatch("[a-z0-9]{1,12}", ext):
        ext = ""
    info = dict(
        part=key,
        attachment_id=body.get("attachmentId"),
        filename=filename,
        extension=ext,
        mime=mime,
        size=int(body.get("size", 0)),
        inline=int(inline),
        sha256=None,
        path=None,
        stored_name=None,
    )
    limit = settings.max_mb * 1024 * 1024
    if info["size"] > limit:
        return dict(info, status="skipped", validation="over limit")
    identity = hashlib.sha256(json.dumps(info, sort_keys=True).encode()).hexdigest()
    receipt = checked(settings.data / "temporary" / mid / (identity + ".json"))
    if receipt.exists():
        previous = json.loads(read(receipt))
        path = checked(settings.data / previous["path"])
        if (
            path.is_relative_to(settings.data)
            and path.exists()
            and hashlib.sha256(read(path)).hexdigest() == previous["sha256"]
        ):
            return previous
    raw = load_bytes(gmail, mid, body, limit)
    digest = hashlib.sha256(raw).hexdigest()
    validation = "inline" if inline else validate_file(ext, raw)
    unsafe = re.search(r"[/\\:\x00-\x1f\u202a-\u202e\u2066-\u2069]", filename)
    if unsafe:
        validation = "unsafe filename"
    ok = validation == "validated"
    name = identity[:16] + "-" + digest[:16] + ("." + ext if ok else ".bin")
    path = (folder / "attachments" if ok else settings.data / "quarantine" / mid) / name
    atomic(path, raw)
    info.update(
        size=len(raw),
        sha256=digest,
        validation=validation,
        stored_name=name,
        path=path.relative_to(settings.data).as_posix(),
        status="saved" if ok else "quarantined",
    )
    atomic(receipt, info)
    return info


def extract(settings, gmail, message, mailbox, run_id, imported):
    mid = message["id"]
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}", mid):
        raise Problem("Invalid Gmail message identifier.")
    received = int(message["internalDate"])
    date = datetime.fromtimestamp(received / 1000, UTC).date().isoformat()
    folder = settings.data / "emails" / date / mid
    payload = message["payload"]
    top = headers(payload)
    sender_name, sender = parseaddr(str(top.get("From", "")))
    plain, html, files = [], [], []
    total = 0
    seen = {}

    def visit(part, index, depth):
        nonlocal total
        if depth > 40 or len(seen) >= 1000:
            raise Problem("MIME structure exceeds safety limits.")
        key = part.get("partId") or index
        if key in seen:
            if seen[key] != part:
                raise Problem("Conflicting MIME parts have the same ID.")
            return
        seen[key] = part
        h = headers(part)
        mime = (part.get("mimeType") or h.get_content_type()).lower().split(";")[0]
        body = part.get("body") or {}
        filename = part.get("filename") or h.get_filename() or ""
        disposition = h.get_content_disposition()
        if part.get("parts"):
            for i, child in enumerate(part["parts"]):
                visit(child, f"{index}.{i}", depth + 1)
            return
        if mime.startswith("multipart/"):
            raise Problem("Malformed multipart message.")
        if mime in ("text/plain", "text/html") and not filename and disposition != "attachment":
            if body.get("size", 0) + total > MAX_BODY:
                raise Problem("Email text exceeds the 8 MB safety limit.")
            raw = load_bytes(gmail, mid, body, MAX_BODY - total)
            total += len(raw)
            (plain if mime == "text/plain" else html).append(
                decode_bytes(raw, h.get_content_charset())
            )
            return
        inline = mime.startswith("image/") and (
            disposition == "inline" or (disposition != "attachment" and bool(h.get("Content-ID")))
        )
        files.append(save_file(settings, gmail, folder, mid, part, key, filename, mime, inline))

    visit(payload, "root", 0)
    original = "\n".join(html)
    parser = Text()
    parser.feed(original)
    parser.close()
    text = "\n".join(plain)
    if not text.strip():
        text = "".join(parser.text).strip()
    links = [link for link in dict.fromkeys(parser.links) if link not in text]
    if links:
        text += "\n" + "\n".join(links)

    def field(name):
        return ", ".join(str(value) for value in top.get_all(name, []))

    record = dict(
        mailbox=mailbox,
        gmail_id=mid,
        thread_id=message["threadId"],
        message_id=field("Message-ID"),
        received=received,
        sender_name=sender_name,
        sender=sender,
        reply_to=field("Reply-To"),
        recipient=field("To"),
        cc=field("Cc"),
        subject=field("Subject"),
        body_path=(folder / "body.txt").relative_to(settings.data).as_posix(),
        html_path=(folder / "body.html").relative_to(settings.data).as_posix() if html else None,
        attachment_count=sum(not f["inline"] for f in files),
        labels=json.dumps(message.get("labelIds", [])),
        imported=imported,
        run_id=run_id,
        status="review"
        if any(not f["inline"] and f["status"] != "saved" for f in files)
        else "imported",
    )
    atomic(folder / "body.txt", text)
    if html:
        atomic(folder / "body.html", original)
    if plain and text != "\n".join(plain):
        atomic(folder / "original.txt", "\n".join(plain))
    return record, files, text
