"""Approved email design, shared clipboard behavior and no database connections."""

import hashlib
from unittest.mock import Mock

import pytest
from email_response_helpers import assert_approved_email_response
from fastapi import Request
from fastapi.testclient import TestClient

from jobmitra.core.config import Settings
from jobmitra.core.pages import templates
from jobmitra.main import create_app
from jobmitra.modules.email_studio.router import PROPOSAL_FILE, SUBMISSION_FILE, UPDATES_FILE


@pytest.fixture
def client(monkeypatch):
    engine = Mock()
    engine.connect.side_effect = AssertionError("Email must never connect to a database")
    monkeypatch.setattr("jobmitra.main.build_engine", lambda _: engine)
    monkeypatch.setattr(
        "jobmitra.core.pages.list_staff", Mock(side_effect=AssertionError("No staff query"))
    )
    settings = Settings(
        _env_file=None,
        db_host="invalid.example",
        db_name="unused",
        db_user="unused",
        db_password="unused",
    )
    app = create_app(settings)

    @app.get("/test-shell")
    def shell(request: Request):
        return templates.TemplateResponse(
            request=request, name="stage2/base.html", context={"staff": []}
        )

    with TestClient(app) as browser:
        yield browser
    engine.connect.assert_not_called()


@pytest.mark.parametrize(
    "route,path",
    [
        ("/email/updates", UPDATES_FILE),
        ("/email/submission", SUBMISSION_FILE),
        ("/email/proposal", PROPOSAL_FILE),
    ],
)
def test_original_bytes_unchanged_and_get_only(client, route, path):
    original = path.read_bytes()
    response = client.get(route)
    assert response.status_code == 200
    assert_approved_email_response(response, path)
    assert hashlib.sha256(path.read_bytes()).digest() == hashlib.sha256(original).digest()
    assert response.headers["content-type"].startswith("text/html")
    assert "attachment" not in response.headers.get("content-disposition", "")
    assert "content-security-policy" not in response.headers  # Do not alter original behavior.
    assert client.post(route, json={"candidate": "Synthetic"}).status_code == 405


def test_landing_page_and_single_navbar_link(client):
    response = client.get("/email", follow_redirects=False)
    assert response.status_code == 200
    assert 'href="/email/updates"' in response.text
    assert 'href="/email/submission"' in response.text
    assert "Recruitment Email Studio" in response.text
    assert response.text.count('class="email-choice"') == 3
    assert 'href="/email/proposal"' in response.text
    assert "Open Company Proposals" in response.text
    assert "Candidate Updates" in response.text
    assert "Candidate Submission" in response.text
    shell = client.get("/test-shell").text
    assert shell.count('href="/email"') == 1
    assert 'href="/email/updates"' not in shell
    assert 'href="/email/submission"' not in shell
    for route in ["/companies", "/requirements", "/candidate-desk"]:
        assert f'href="{route}"' in shell
    assert 'id="recording-as"' in shell


def test_updated_greeting_source_and_existing_actions(client):
    assert UPDATES_FILE.name == "Jobmitra_Email_Studio_Final_Management_Confirmed.html"
    html = client.get("/email/updates").text
    for identity in (
        "candidateName",
        "companyName",
        "interviewMeetingLink",
        "technicalMeetingLink",
        "technicalMeetingId",
        "technicalPasscode",
        "f2fVenue",
        "joiningDate",
        "copySubjectBtn",
        "copyEmailBtn",
        "downloadBtn",
        "sampleBtn",
        "clearBtn",
    ):
        assert f'id="{identity}"' in html
    assert 'value="technical_interview"' in html


def test_simplified_technical_interview_contract(client):
    html = client.get("/email/updates").text
    assert (
        "const TECHNICAL_REQUIRED = ['candidateName','jobPosition',"
        "'technicalDate','technicalTime'];" in html
    )
    assert 'id="technicalPlatform"' not in html
    technical = html.split("case 'technical_interview':", 1)[1].split("case 'f2f_company':", 1)[0]
    assert "${company}" not in technical
    assert "Meeting platform" not in technical
    assert "cleared" not in technical.lower()
    for field in ("technicalMeetingLink", "technicalMeetingId", "technicalPasscode"):
        assert field in technical


def test_final_company_proposal_contract(client):
    assert PROPOSAL_FILE.name == "Jobmitra_Company_Proposal_Final.html"
    html = client.get("/email/proposal").text
    assert "RECRUITMENT SERVICES" in html
    assert "Proposal &amp; Terms of Engagement" in html
    assert "For your review and approval" in html
    assert "Jobmitra.com | Recruitment Services Proposal & Terms of Engagement" in html
    assert "Approval requested" not in html
    for identity in ("clientName", "downloadProposal", "copySubject", "copyEmail", "emailBody"):
        assert f'id="{identity}"' in html


def test_clipboard_adapter_preserves_utf8_crlf_and_embedded_download_html(tmp_path):
    from jobmitra.modules.email_studio.router import copy_document

    source = (
        "<html><body><p>मराठी · ₹ · résumé</p>\r\n<script>\r\n"
        "function validate(){return true;}\r\n"
        "async function copyEmail(){}\r\nconst download='<html><body>Body</body></html>';"
        "\r\n</script></body></html>"
    )
    path = tmp_path / "utf8.html"
    path.write_bytes(source.encode("utf-8"))
    rendered = copy_document(path)
    assert rendered.count('src="/static/ats-v2/standalone-email-copy.mjs"') == 1
    assert "const download='<html><body>Body</body></html>';" in rendered
    assert "मराठी · ₹ · résumé" in rendered
    assert rendered.index('src="/static/ats-v2/standalone-email-copy.mjs"') > rendered.index(
        "</script>"
    )
    assert path.read_bytes() == source.encode("utf-8")


def test_missing_copy_boundary_fails_closed_without_modifying_source(tmp_path):
    from jobmitra.modules.email_studio.router import copy_document

    path = tmp_path / "unexpected.html"
    path.write_text("<html><body>Unexpected document</body></html>", encoding="utf-8")
    with pytest.raises(RuntimeError, match="integration boundary missing"):
        copy_document(path)
