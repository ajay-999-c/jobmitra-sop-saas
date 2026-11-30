"""Conservative identity/header adaptation around the existing Foundit grammar."""

import re

from jobmitra.modules.candidates.foundit import PLACEHOLDER

from .candidate_schemas import CandidateFields
from .candidates import normalized_phone

EMAIL = re.compile(r"[A-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Z0-9-]+(?:\.[A-Z0-9-]+)+", re.I)
PHONE = re.compile(r"(?<![\w+])(?:\+\d{1,3}[ .-]*)?\(?\d{2,5}\)?(?:[ .-]*\d){5,12}(?!\w)")
NAME = re.compile(
    r"(?im)^\s*(?:full\s+name|candidate(?:'s)?\s+name|name(?:\s+of\s+candidate)?)\s*[:：]\s*([^\n|;]+)"
)
NON_NAME = re.compile(
    r"\b(?:resume|curriculum|vitae|profile|foundit|naukri|contact|mobile|phone|email|"
    r"address|location|skills?|experience|education|qualification|summary|objective|"
    r"engineer|developer|executive|manager|analyst|consultant|sales|company|limited|"
    r"pvt|ltd|motors|university|college|india|available|notice|salary|ctc|preferred)\b",
    re.I,
)


def prepare(raw, requested):
    format_name = requested
    if requested == "AUTO":
        format_name = (
            "NAUKRI"
            if re.search(r"naukri|resume\s+headline", raw, re.I)
            else (
                "FOUNDIT"
                if re.search(
                    r"foundit|monster|current\s+industry|preferred\s+locations?", raw, re.I
                )
                else "RESUME_HEADER"
            )
        )
    # Retain the original separately; only the parser's working copy is adapted.
    text = re.sub(r"(?im)^\s*Resume\s+Headline\s*:", "Designation:", raw)
    text = re.sub(
        r"(?im)^\s*Annual\s+(?:Salary|CTC)\s*:\s*([^\n]+)", r"Current CTC: \1 per annum", text
    )
    return text, format_name


def identities(raw):
    options = {"email": {}, "phone": {}}
    for match in EMAIL.finditer(raw):
        value = match.group().rstrip(".")
        try:
            email = CandidateFields(email=value).email
            options["email"][email] = email
        except ValueError:
            pass
    for match in PHONE.finditer(raw):
        value = match.group().strip()
        line = raw[raw.rfind("\n", 0, match.start()) + 1 : match.start()]
        if re.match(
            r"\s*(?:(?:current|expected|annual|monthly|total)\s+)?(?:salary|ctc|experience|dob|date|id)\b",
            line,
            re.I,
        ):
            continue
        # Dates, amounts and short/incomplete numbers are not mobile evidence.
        digits = re.sub(r"\D", "", value)
        if re.fullmatch(r"\d{4}[-./]\d{1,2}[-./]\d{1,2}", value):
            continue
        if not (8 <= len(digits) <= 15) or (
            not value.startswith("+") and len(digits) not in {10, 12}
        ):
            continue
        if not value.startswith("+") and not re.fullmatch(r"(?:91)?[6-9]\d{9}", digits):
            continue
        try:
            CandidateFields(phone=value)
            options["phone"][normalized_phone(value)] = value
        except ValueError:
            pass
    names = []
    for match in NAME.finditer(raw):
        labelled = re.split(
            r"\b(?:mobile|phone|e-?mail|contact)\b\s*(?:number|no\.?|address|id)?\s*[:：]",
            match[1],
            maxsplit=1,
            flags=re.I,
        )[0]
        value = EMAIL.sub("", PHONE.sub("", labelled)).strip(" |,;:-\t")
        if (
            value
            and len(value) <= 300
            and not PLACEHOLDER.fullmatch(value)
            and value.casefold() not in {"unknown", "not provided", "not recorded"}
            and ":" not in value
            and not any(c.isdigit() for c in value)
        ):
            names.append(" ".join(value.split()))
    if not names:
        for line in raw.splitlines()[:20]:
            value = EMAIL.sub("", PHONE.sub("", line)).strip(" |,;:-\t")
            value = re.sub(r"^(?:Mr|Mrs|Ms|Dr)\.?\s+", "", value, flags=re.I)
            words = value.split()
            if (
                2 <= len(words) <= 5
                and not NON_NAME.search(value)
                and all(all(c.isalpha() or c in "'-.’" for c in word) for word in words)
            ):
                names.append(value)
    names = list({name.casefold(): name for name in names}.values())
    contacts = {key: list(values.values()) for key, values in options.items()}
    fields = {key: values[0] for key, values in contacts.items() if len(values) == 1}
    if len(names) == 1:
        fields["full_name"] = names[0]
    return fields, {key: values for key, values in contacts.items() if len(values) > 1}
