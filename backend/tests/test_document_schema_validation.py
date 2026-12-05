"""Validation for controlled document identity and version metadata."""

import pytest
from pydantic import ValidationError

from app.schemas_core import DocumentCreate, DocumentVersionCreate


def test_document_metadata_is_trimmed_and_required():
    payload = DocumentCreate(
        document_code=" SOP-01 ",
        title=" Method ",
        document_type=" procedure ",
        current_version=" A ",
    )
    assert payload.document_code == "SOP-01"
    assert payload.title == "Method"
    assert payload.document_type == "procedure"
    assert payload.current_version == "A"
    for field in ("document_code", "title", "document_type", "current_version"):
        with pytest.raises(ValidationError):
            DocumentCreate(
                document_code="SOP-01",
                title="Method",
                document_type="procedure",
                current_version="A",
                **{field: "   "},
            )


def test_document_version_requires_trimmed_identity_and_change_summary():
    payload = DocumentVersionCreate(
        version=" B ", change_summary=" Revision details ", file_reference=" file.pdf "
    )
    assert payload.version == "B"
    assert payload.change_summary == "Revision details"
    assert payload.file_reference == "file.pdf"
    assert DocumentVersionCreate(version="C", change_summary="Change", file_reference="  ").file_reference is None
    for field in ("version", "change_summary"):
        with pytest.raises(ValidationError):
            DocumentVersionCreate(version="B", change_summary="Change", **{field: "   "})
