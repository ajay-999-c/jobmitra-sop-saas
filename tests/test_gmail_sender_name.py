"""Inspect generated MIME only; never call Google or send an email."""

import base64
from email import policy
from email.parser import BytesParser

import pytest
from test_gmail_phase1 import draft
from test_gmail_phase1 import settings as settings

from jobmitra.modules.email_studio import gmail_service as gmail


@pytest.mark.parametrize(
    "name", ["Jobmitra", "Jobmitra Recruitment", "Jobmitra – भर्ती", "Jobmitra, Recruitment", ""]
)
def test_configurable_sender_roundtrips_through_mime_without_changing_mailbox(settings, name):
    settings = settings.model_copy(
        update={"gmail_sender": "hr@jobmitra.com", "gmail_sender_name": name}
    )
    data = draft(1)
    raw = gmail.message(settings, data, str(data.reference))
    message = BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw))
    assert message["From"].addresses[0].display_name == name
    assert message["From"].addresses[0].addr_spec == "hr@jobmitra.com"
    assert len(message["From"].addresses) == 1
    assert len(message.get_all("From")) == 1
    assert not message["Bcc"] and not message["Cc"]
    if name == "Jobmitra":
        assert str(message["From"]) == "Jobmitra <hr@jobmitra.com>"


def test_default_display_name_is_jobmitra(settings):
    assert settings.gmail_sender_name == "Jobmitra"
    assert gmail.sender_header(settings) == "Jobmitra <jobmitra@gmail.com>"


@pytest.mark.parametrize(
    "name", ["Jobmitra\r\nBcc: other@example.test", "\n", "\x00", "\x7f", "x" * 201]
)
def test_invalid_names_are_rejected_by_config_and_mime_without_header_injection(settings, name):
    settings = settings.model_copy(update={"gmail_sender_name": name})
    with pytest.raises(gmail.GmailError, match="display name"):
        gmail.validate_configuration(settings)
    data = draft(1)
    with pytest.raises(gmail.GmailError, match="display name"):
        gmail.message(settings, data, str(data.reference))
