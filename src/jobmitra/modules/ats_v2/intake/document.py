"""Isolated, bounded text-only reader. No rendering, external requests or OCR."""

import io
import json
import logging
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from xml.etree import ElementTree


def extract(data, ext):
    if ext == "pdf":
        from pypdf import PdfReader

        pdf = PdfReader(io.BytesIO(data), strict=False)
        if pdf.is_encrypted:
            return "PASSWORD_PROTECTED", ""
        parts = []
        for index, page in enumerate(pdf.pages):
            if index >= 12:
                break
            parts.append(page.extract_text()[:16000])
        content = "\n".join(parts)
    else:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml")
        if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
            return "CORRUPT", ""
        tree = ElementTree.fromstring(xml)
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        content = "\n".join(
            "".join(t.text or "" for t in p.iter(ns + "t")) for p in tree.iter(ns + "p")
        )
    content = content[:50000].replace("\x00", "").strip()
    if not content:
        return "SCANNED_OR_EMPTY", ""
    return "READABLE", content


PARSER_VERSION = "v1"


def parse(inbox, mid, file, limit):
    from .. import resumes
    from ..common import AtsError

    if file["validation"] == "unsupported":
        return "UNSUPPORTED", ""
    if file["status"] != "saved" or file["validation"] != "validated":
        return "QUARANTINED" if file["status"] == "quarantined" else "UNAVAILABLE", ""
    if file["extension"] not in ("pdf", "docx"):
        return "UNSUPPORTED", ""
    if file["size"] > limit:
        return "TOO_LARGE", ""
    try:
        data = inbox.attachment(mid, file, limit)
        resumes._validate(data, file["filename"], limit)
        # Verify the current file and its ownership even on a cache hit.
        status, content = cached_text(inbox, file, data)
    except (AtsError, ValueError, subprocess.SubprocessError, OSError):
        return "CORRUPT_OR_UNREADABLE", ""
    return classify(file, status, content)


def cached_text(inbox, file, data):
    from .inbound.config import Problem, atomic, checked, read

    digest = file["sha256"]
    cache = None
    if re.fullmatch("[a-f0-9]{64}", digest):
        try:
            cache = checked(
                inbox.root
                / "parsed"
                / PARSER_VERSION
                / (digest + "." + file["extension"] + ".json")
            )
            if cache.exists() and cache.stat().st_size < 1024**2:
                result = json.loads(read(cache))
                if (
                    isinstance(result, dict)
                    and result.get("digest") == digest
                    and isinstance(result.get("text"), str)
                    and result.get("status")
                    in {"READABLE", "SCANNED_OR_EMPTY", "PASSWORD_PROTECTED", "CORRUPT"}
                ):
                    return result["status"], result["text"]
        except (Problem, ValueError, OSError):
            cache = None
    proc = subprocess.run(
        [sys.executable, "-I", str(Path(__file__).resolve()), file["extension"]],
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=10,
        check=True,
        env={
            k: v
            for k, v in os.environ.items()
            if k.upper() in {"SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG", "PATH"}
        },
    )
    status, content = json.loads(proc.stdout)
    if cache:
        try:
            atomic(cache, dict(digest=digest, status=status, text=content))
        except (Problem, OSError):
            pass  # A read-only source may still be previewed.
    return status, content


def classify(file, status, content):
    if status == "READABLE":
        first = (file["filename"] + " " + content[:150]).lower()
        if re.search(
            r"\b(?:brochure|certificate of|job description|invoice|"
            r"offer letter|requirements for)\b|^jd[_. -]",
            first,
        ):
            return "OTHER_DOCUMENT", content
        if re.search(r"resume|curriculum vitae|(?:^|\W)cv(?:\W|$)", first) or (
            re.search(r"experience|education|skills|professional summary", content, re.I)
            and re.search(r"@|\d{10}|qualification", content, re.I)
        ):
            return "RESUME", content
        return "AMBIGUOUS", content
    return status, content


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    if sys.platform.startswith("linux"):
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (384 * 1024**2, 384 * 1024**2))
    try:
        print(json.dumps(extract(sys.stdin.buffer.read(), sys.argv[1])))
    except Exception:
        print(json.dumps(["CORRUPT", ""]))
