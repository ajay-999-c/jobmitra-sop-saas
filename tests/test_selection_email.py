"""The approved template passes strict Gmail HTML validation; arbitrary CSS does not."""

import base64
from email import policy
from email.parser import BytesParser
from pathlib import Path
from uuid import uuid4

import pytest
import test_offer_letter as fixtures

from jobmitra.modules.email_studio import gmail_service as gmail
from jobmitra.modules.email_studio.selection_email import stylesheet

multi, fixture_store, live, settings = (
    fixtures.multi,
    fixtures.fixture_store,
    fixtures.live,
    fixtures.settings,
)
store, v2, pg_store = fixtures.store, fixtures.v2, fixtures.pg_store


def test_approved_selection_mime_and_styles(multi):
    _, config, _, _ = multi
    original = fixtures.fixtures.draft(multi, template="selected")
    html = Path("src/jobmitra/static/ats_v2/selection-email.html").read_text(encoding="utf-8")
    for key in ["candidate_name", "company_name", "job_title", "job_location"]:
        html = html.replace("{{ " + key + " }}", "Synthetic value")
    data = original.model_copy(
        update={
            "template_id": "selected",
            "html": html,
            "plain": "Congratulations on your selection! 🎉",
        }
    )
    raw = gmail.message(config, data, uuid4(), recipient="candidate@example.test")
    mime = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw))
    content = mime.get_body(preferencelist=("html",)).get_content()
    assert stylesheet() in content and "🎉" in content and "cid:jobmitra-logo" in content
    assert "Google Review" in content and "recruitment facilitator" in content
    for modified in [
        html.replace("18px !important", "19px !important"),
        html + "<style>body{display:none}</style>",
    ]:
        with pytest.raises(gmail.GmailError, match="unsupported HTML"):
            gmail.message(
                config,
                data.model_copy(update={"html": modified}),
                uuid4(),
                recipient="candidate@example.test",
            )
