"""Approved standalone email designs plus the shared clipboard adapter; no DB reads."""

import re
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from jobmitra.core.pages import templates

router = APIRouter(tags=["Email"])
PROJECT_ROOT = Path(__file__).resolve().parents[4]
UPDATES_FILE = PROJECT_ROOT / "Jobmitra_Email_Studio_Final_Management_Confirmed.html"
PROPOSAL_FILE = PROJECT_ROOT / "Jobmitra_Company_Proposal_Final.html"
SUBMISSION_FILE = PROJECT_ROOT / "Jobmitra_candidate_submission_final (1).html"


def copy_document(path: Path) -> str:
    """Inject behavior only; approved files, email markup and wording stay untouched."""
    source = path.read_bytes().decode("utf-8")
    # Keep the exact existing content validation in its original lexical scope.
    allowed = "()=>true" if path == PROPOSAL_FILE else "()=>validate()"
    marker = re.search(r"\basync function copyEmail\s*\(", source)
    if marker is None:
        raise RuntimeError("Approved email clipboard integration boundary missing")
    source = (
        source[: marker.start()]
        + "window.JobmitraStandaloneCopyAllowed="
        + allowed
        + ";\n"
        + source[marker.start() :]
    )
    module = '<script type="module" src="/static/ats-v2/standalone-email-copy.mjs"></script>'
    before, closing, after = source.rpartition("</body>")
    if not closing:
        raise RuntimeError("Approved email document boundary missing")
    return before + module + "\n" + closing + after


@router.get("/email", include_in_schema=False)
def email_home(request: Request):
    return templates.TemplateResponse(
        request=request,
        name="email_studio/index.html",
        context={"staff": []},
        headers={"Cache-Control": "no-store"},
    )


@router.get("/email/updates", include_in_schema=False)
def candidate_updates():
    return HTMLResponse(copy_document(UPDATES_FILE), headers={"Cache-Control": "no-store"})


@router.get("/email/submission", include_in_schema=False)
def candidate_submission():
    return HTMLResponse(copy_document(SUBMISSION_FILE), headers={"Cache-Control": "no-store"})


@router.get("/email/proposal", include_in_schema=False)
def company_proposal():
    return HTMLResponse(copy_document(PROPOSAL_FILE), headers={"Cache-Control": "no-store"})
