"""Deterministic email and professional evidence extraction. No network calls."""

import json
import re
from datetime import datetime
from email.utils import parseaddr
from pathlib import Path

from .. import parsed_documents, paste_headers
from ..candidate_schemas import CandidateFields
from ..candidates import normalized_phone
from . import document

RULES = json.loads(Path(__file__).with_name("rules.json").read_text(encoding="utf8"))
CATEGORIES = (
    "DIRECT_APPLICATION",
    "JOB_PORTAL_APPLICATION",
    "RESUME_UPDATE",
    "CANDIDATE_FOLLOW_UP",
    "COMPANY_COMMUNICATION",
    "PROMOTIONAL",
    "SYSTEM_EMAIL",
    "UNCLASSIFIED",
)
SOURCES = (
    "Direct Gmail",
    *RULES["domains"],
    "Other Job Portals",
    "Forwarded Applications",
    "Unknown",
)
LABELS = {
    "name": "full_name",
    "full name": "full_name",
    "candidate name": "full_name",
    "location": "current_city",
    "current city": "current_city",
    "current location": "current_city",
    "preferred location": "preferred_cities",
    "preferred locations": "preferred_cities",
    "professional summary": "professional_summary",
    "primary domain": "primary_domain",
    "designation": "job_title",
    "current job title": "job_title",
    "current designation": "job_title",
    "current role": "job_title",
    "current company": "current_employer",
    "current employer": "current_employer",
    "company": "current_employer",
    "experience": "experience_years",
    "total experience": "experience_years",
    "work experience": "experience_years",
    "relevant experience": "relevant_experience",
    "qualification": "qualification",
    "education": "qualification",
    "skills": "skills",
    "key skills": "skills",
    "technical skills": "skills",
    "current ctc": "current_salary_inr",
    "expected ctc": "expected_salary_inr",
    "current salary": "current_salary_inr",
    "expected salary": "expected_salary_inr",
    "notice period": "notice_days",
    "applied role": "applied_role",
    "position applied for": "applied_role",
    "preferred role": "preferred_role",
    "preferred job role": "preferred_role",
    "application id": "external_id",
    "candidate code": "candidate_code",
}
FIELDS = tuple(
    dict.fromkeys(
        [
            "full_name",
            "email",
            "alternative_email",
            "phone",
            "alternative_phone",
            "applied_role",
            "preferred_role",
            *LABELS.values(),
            "current_salary_period",
            "expected_salary_period",
            "current_salary_basis",
            "expected_salary_basis",
        ]
    )
)
LISTS = {"skills", "preferred_cities"}
CORE = set(FIELDS) & CandidateFields.model_fields.keys()
PORTAL_SUBJECT = re.compile(
    r"^([^|\n]{2,100}?)\s+applied\s*\|[^|]*\|\s*(.{2,200}?)\s+position\s*$", re.I
)
FORWARD = re.compile(
    r"(?im)^\s*(?:fw(?:d)?\s*:|-+\s*(?:forwarded|original) message|begin forwarded message)"
)
STOP = re.compile(
    r"(?im)^\s*(?:job description|responsibilities|requirements|references|"
    r"recruiter signature|disclaimer|unsubscribe|on .{1,140} wrote:|"
    r"(?:best |kind |warm )?regards\b|--\s*$)"
)


def portal(address):
    domain = address.lower().partition("@")[2]
    return next(
        (
            name
            for name, domains in RULES["domains"].items()
            if any(domain == d or domain.endswith("." + d) for d in domains)
        ),
        None,
    )


def personal(email, contacts):
    return bool(
        email
        and email.casefold() not in contacts
        and not portal(email)
        and email.split("@")[0].casefold().split("+")[0] not in RULES["blocked"]
    )


def classify(m, files, contacts):
    sender = m["sender"].casefold()
    subject = m["subject"] or ""
    body = m["body"][:20000]
    src = portal(sender)
    forwarded = bool(FORWARD.search(subject + "\n" + body))
    resume = any(f["review"] == "RESUME" for f in files)

    def has(key):
        return bool(re.search(RULES[key], subject + "\n" + body, re.I))

    signals = []
    if src:
        signals.append("Portal sender")
    if resume:
        signals.append("Resume evidence")
    if forwarded:
        signals.append("Forwarded message")
    if has("application"):
        signals.append("Application wording")
    if sender in contacts:
        signals.append("Company contact")
    reply = parseaddr(m.get("reply_to") or "")[1]
    if personal(reply, contacts):
        signals.append("Personal reply address")
    source = src or (
        "Other"
        if forwarded or sender in contacts
        else "Direct Gmail"
        if sender.endswith("@gmail.com")
        else "Unknown"
    )
    if src and (
        has("application")
        or (src == "Foundit" and PORTAL_SUBJECT.match(subject))
        or (resume and "Personal reply address" in signals)
    ):
        category = "JOB_PORTAL_APPLICATION"
    elif not resume and not forwarded and re.match(r"^(mailer-daemon|postmaster)@", sender):
        category = "SYSTEM_EMAIL"
    elif sender in contacts or (
        has("company")
        and not resume
        and not forwarded
        and not re.search(RULES["application"], subject, re.I)
    ):
        category = "COMPANY_COMMUNICATION"
    elif has("promotion") and not resume:
        category = "PROMOTIONAL"
    elif has("update"):
        category = "RESUME_UPDATE"
    elif has("followup"):
        category = "CANDIDATE_FOLLOW_UP"
    elif resume or has("application"):
        category = "DIRECT_APPLICATION"
    elif re.match(r"^no[-_.]?reply@", sender):
        category = "SYSTEM_EMAIL"
    else:
        category = "UNCLASSIFIED"
    if forwarded:
        source = "Forwarded Applications"
    elif src == "Other":
        source = "Other Job Portals"
    if not src and source == "Unknown" and category in CATEGORIES[:4]:
        source = "Other"
    return category, source, signals


def normalize(key, value):
    if key in LISTS:
        return [v.strip() for v in re.split("[,;|•]", value) if v.strip()][:100]
    if key in ("experience_years", "relevant_experience"):
        years = re.search(r"(\d+(?:\.\d+)?)\s*\+?\s*(?:years?|yrs?|y\b)", value, re.I)
        months = re.search(r"(\d+)\s*(?:months?|mos?|m\b)", value, re.I)
        if not years and not months:
            return None
        total = round(float(years[1]) * 12 if years else 0) + (int(months[1]) if months else 0)
        return total / 12 if 0 <= total <= 1200 else None
    if key == "notice_days":
        if re.fullmatch(r"immediate(?:ly)?", value, re.I):
            return 0
        days = re.fullmatch(r"(\d+)\s*days?", value, re.I)
        return int(days[1]) if days else None
    if key.endswith("_salary_inr"):
        amount = re.search(r"(\d[\d,.]*)\s*(lpa|lac(?:kh)?s?|lakhs?|k\b)?", value, re.I)
        if not amount or re.search(r"\d\s*(?:-|to)\s*\d", value):
            return None
        unit = (amount[2] or "").lower()
        return round(
            float(amount[1].replace(",", ""))
            * (100000 if unit.startswith("l") else 1000 if unit else 1)
        )
    if key in ("phone", "alternative_phone"):
        return normalized_phone(value)
    if key in ("email", "alternative_email"):
        return CandidateFields(email=value).email
    return value.strip()


def extract(m, category, source, signals, resume, contacts, multiple):
    fields, evidence = {}, {}

    def add(key, raw, where, confidence="medium"):
        if raw is None or not str(raw).strip():
            return
        raw = str(raw).strip()[:1000]
        try:
            value = normalize(key, raw)
            if key in CORE and value is not None:
                value = getattr(CandidateFields(**{key: value}), key)
        except (ValueError, OverflowError):
            value = None
        ev = evidence.setdefault(key, [])
        ev.append(
            dict(
                raw=raw,
                value=value,
                source=where,
                confidence=confidence if value is not None else "low",
            )
        )
        if value is not None and value != []:
            fields.setdefault(key, value)

    def parse(text, where, structured=False):
        text = STOP.split(text[:50000])[0]
        if not structured:
            found, options = paste_headers.identities(text[:4000])
            for key in ("email", "phone"):
                values = options.get(key, []) or [found.get(key)]
                if key == "email":
                    values = [v for v in values if personal(v, contacts)]
                for i, v in enumerate(values[:3]):
                    add(key if i != 1 else "alternative_" + key, v, where)
            if where == "Resume":
                add("full_name", found.get("full_name"), where, "low")
        for line in text.splitlines()[:500]:
            label, sep, value = line[:1200].partition(":")
            if not sep:
                continue
            label = label.lower().strip()
            key = LABELS.get(label)
            if structured and label in {"email", "email id", "mobile", "phone"}:
                key = "email" if "email" in label else "phone"
                if key == "email" and not personal(value.strip(), contacts):
                    continue
            if not key:
                continue
            add(key, value, where, "high")
            if key.endswith("_salary_inr"):
                prefix = key[:-3]
                if re.search(r"month|p\.?m\.?\b|/mo\b", value, re.I):
                    add(prefix + "period", "MONTHLY", where)
                elif re.search(r"annual|annum|lpa|p\.?a\.?\b|year", value, re.I):
                    add(prefix + "period", "ANNUAL", where)
                if "ctc" in label:
                    add(prefix + "basis", "CTC", where)
        if where == "Resume" and "skills" not in fields:
            hits = [
                k
                for k, names in RULES["skills"].items()
                if any(
                    re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, re.I)
                    for term in [k, *names]
                )
            ]
            if hits:
                add("skills", ", ".join(hits), where, "low")

    if resume:
        parse(resume, "Resume")
        # Supplement the intake labels with the existing ATS parser. Limit it
        # to professional fields and preserve conflicting lines above.
        proposed, labels, _ = parsed_documents.extract_labelled(STOP.split(resume[:50000])[0])
        for key in CORE & proposed.keys() - fields.keys():
            if line := labels[key].get("text"):
                add(key, line.partition(":")[2], "ATS resume parser")
    subject = m["subject"] or ""
    body = m["body"][:30000]
    if category in CATEGORIES[:4]:
        match = PORTAL_SUBJECT.match(subject) if source == "Foundit" else None
        if match:
            add("applied_role", match[2], "Foundit subject", "high")
            if not multiple:
                add("full_name", match[1], "Foundit subject", "high")
        else:
            role = re.search(
                r"(?:application|applying|applied)\s+for\s+(?:the\s+)?"
                r"(?:(?:role|position) of )?([^|\n]{2,140})",
                subject,
                re.I,
            )
            if role:
                add("applied_role", role[1], "Subject")
        if not multiple:
            forwarded = "Forwarded message" in signals
            if forwarded:
                body = re.split(r"(?im)^.*(?:forwarded message|original message).*?$", body)[-1]
                body = re.sub(r"(?im)^\s*(from|to|subject|date|sent|cc|reply-to):.*$", "", body)
            if portal(m["sender"]) and not forwarded:
                # Foundit places employer-written job copy after the short preamble.
                parse(re.split(r"(?im)^\s*(?:dear|hello|hi)\b", body)[0], "Portal fields", True)
                if not forwarded:
                    address = parseaddr(m["reply_to"] or "")[1]
                    if personal(address, contacts):
                        add("email", address, "Reply-To")
            else:
                parse(body, "Email" if not m.get("has_html") else "Email text")
                if not forwarded and personal(m["sender"], contacts):
                    add("email", m["sender"], "From")
                    if not re.search(
                        r"@|\d|hiring|recruit|team|support", m["sender_name"] or "", re.I
                    ):
                        add("full_name", m["sender_name"], "From", "low")
        external = re.search(
            r"application\s*(?:id|no\.?|#)\s*[:#-]?\s*([\w-]+)", subject + "\n" + body[:500], re.I
        )
        if external:
            add("external_id", external[1], "Application reference")
    for key, items in evidence.items():
        conflict = len({str(e["value"]).casefold() for e in items if e["value"] is not None}) > 1
        for e in items:
            e["conflict"] = conflict
    # Use subject/body only for bounded role and exact JD reference evidence.
    context = subject
    if (
        not portal(m["sender"])
        and category in CATEGORIES[:4]
        and "Forwarded message" not in signals
    ):
        context += " " + STOP.split(body)[0][:700]
    return dict(
        category=category,
        source=source,
        signals=signals,
        fields=fields,
        evidence=evidence,
        corrections={},
        context=context[:1100],
        received=m["received"],
    )


def applications(inbox, m, contacts, max_bytes):
    texts = {}
    ambiguous = []
    for f in m["files"]:
        f["review"], content = document.parse(inbox, m["gmail_id"], f, max_bytes)
        if f["review"] == "AMBIGUOUS":
            ambiguous.append((f, content))
        if f["review"] == "RESUME" and f["sha256"] not in texts:
            texts[f["sha256"]] = (f, content)
    category, source, signals = classify(m, m["files"], contacts)
    if category in CATEGORIES[:4] and len(m["files"]) > 1:
        # Retain ambiguous documents as independent review slots until a reviewer decides.
        for f, content in ambiguous:
            texts.setdefault(f["sha256"], (f, content))
    for f, content in list(texts.values()) or [(None, "")]:
        item = extract(m, category, source, signals, content, contacts, len(texts) > 1)
        item.update(
            files=m["files"], suggested_file=f["id"] if f else None, multiple=len(texts) > 1
        )
        item.update(imported=m.get("imported"), thread_id=m.get("thread_id"))
        # Only preserve an explicitly labelled portal instant with an unambiguous offset.
        if portal(m["sender"]) and len(texts) <= 1 and "Forwarded message" not in signals:
            match = re.search(
                r"(?im)^\s*(?:applied (?:on|at)|application (?:time|date))\s*:\s*"
                r"(\d{4}-\d\d-\d\d[T ]\d\d:\d\d(?::\d\d)?(?:Z|[+-]\d\d:\d\d))\s*$",
                m["body"][:2000],
            )
            if match:
                try:
                    instant = int(datetime.fromisoformat(match[1]).timestamp() * 1000)
                    if 0 < instant <= m["received"]:
                        item["portal_application"] = dict(received=instant, source=source)
                except (ValueError, OverflowError, OSError):
                    pass
        item["original"] = dict(category=category, source=source)
        for key, value, where, confidence in (
            ("source", source, "Classification rules", "medium" if source != "Unknown" else "low"),
            ("received", m["received"], "Gmail internalDate", "high"),
            ("resume_reference", item["suggested_file"], "Attachment", "medium"),
        ):
            if value is not None:
                item["evidence"][key] = [
                    dict(
                        raw=value, value=value, source=where, confidence=confidence, conflict=False
                    )
                ]
        yield item
