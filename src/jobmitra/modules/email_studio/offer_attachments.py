"""Bounded, transient offer uploads. No filenames are used as filesystem paths."""

import base64
import binascii
import hashlib
import zlib
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from pydantic import BaseModel, ConfigDict, Field

from jobmitra.modules.ats_v2.common import AtsError

MAX_BYTES = 5 * 1024 * 1024
MAX_REQUEST = 8 * 1024 * 1024


class OfferAttachment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    candidate_id: int = Field(gt=0)
    job_id: int = Field(gt=0)
    filename: str = Field(min_length=1, max_length=200)
    file_base64: str = Field(min_length=1, max_length=7_000_000, repr=False)

    @property
    def checked(self):
        from jobmitra.modules.ats_v2.proposal_documents import validate_pdf
        from jobmitra.modules.ats_v2.resumes import _filename, _validate

        _filename(self.filename)
        try:
            blob = base64.b64decode(self.file_base64, validate=True)
        except (ValueError, binascii.Error):
            raise AtsError("Offer letter upload is not valid base64.") from None
        if not 0 < len(blob) <= MAX_BYTES:
            raise AtsError("Choose an offer letter up to 5 MB.", 413)
        suffix = Path(self.filename).suffix.casefold()
        if suffix == ".pdf":
            validate_pdf(blob, self.filename)
            mime = "application/pdf"
        elif suffix == ".docx":
            _validate(blob, self.filename, MAX_BYTES)
            # Retain the original bytes; reject active/externally linked packages.
            try:
                with ZipFile(BytesIO(blob)) as archive:
                    for entry in archive.infolist():
                        name = entry.filename.casefold()
                        if any(x in name for x in ["/embeddings/", "/activex/", "vbaproject"]):
                            raise ValueError
                        if name.endswith(".rels"):
                            if entry.file_size > 2 * 1024 * 1024:
                                raise ValueError
                            xml = archive.read(entry)
                            if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():
                                raise ValueError
                            tree = ElementTree.fromstring(xml)
                            if any(
                                n.get("TargetMode", "").casefold() == "external"
                                for n in tree.iter()
                            ):
                                raise ValueError
            except (
                ValueError,
                ElementTree.ParseError,
                BadZipFile,
                RuntimeError,
                EOFError,
                NotImplementedError,
                zlib.error,
            ):
                raise AtsError("Offer DOCX must not contain active or external content.") from None
            mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        else:
            raise AtsError("Choose a PDF or DOCX offer letter.")
        return blob, mime

    def metadata(self):
        blob, mime = self.checked
        return {
            "filename": self.filename,
            "size": len(blob),
            "sha256": hashlib.sha256(blob).hexdigest(),
            "content_type": mime,
        }


def for_draft(data):
    attachment = getattr(data, "attachment", None)
    if getattr(data, "offer_document_id", None) is not None:
        resolved = getattr(data, "_offer_attachment", None)
        if (
            data.template_id != "offer_letter"
            or attachment is not None
            or resolved is None
            or getattr(data, "mou_document_id", None)
        ):
            raise AtsError("Choose and review a saved Offer Letter PDF.")
        return {**resolved.metadata(), "document_id": str(data.offer_document_id)}
    if getattr(data, "template_id", None) == "mou":
        resolved = getattr(data, "_mou_attachment", None)
        if attachment is not None or not getattr(data, "mou_document_id", None) or resolved is None:
            raise AtsError("Choose a generated MoU and review its canonical recipient first.")
        return {**resolved.metadata(), "document_id": str(data.mou_document_id)}
    if getattr(data, "mou_document_id", None) is not None:
        raise AtsError("Generated MoU attachments apply only to the MoU template.")
    if getattr(data, "template_id", None) == "offer_letter":
        if attachment is None:
            raise AtsError("Attach a valid offer letter before sending this template.")
        if (attachment.candidate_id, attachment.job_id) != (data.candidate_id, data.job_id):
            raise AtsError("The offer attachment belongs to a different candidate or JD.", 409)
        return attachment.metadata()
    if attachment is not None:
        raise AtsError("Offer attachments apply only to the Offer Letter template.")
    return None
