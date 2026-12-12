"""Immutable metadata validation for controlled document PDF archives."""

from types import SimpleNamespace

import pytest

from app.models.core import (
    _validate_document_version_file_insert,
    _block_document_version_file_mutation,
)


def valid_archive(**changes):
    values = dict(
        document_version_id=12,
        storage_key="a" * 32,
        file_name="controlled-procedure.pdf",
        content_type="application/pdf",
        size_bytes=4096,
        sha256="b" * 64,
        uploaded_by=7,
    )
    values.update(changes)
    return SimpleNamespace(**values)


def test_document_version_file_requires_server_key_pdf_and_sha256():
    _validate_document_version_file_insert(None, None, valid_archive())
    invalid = (
        {"document_version_id": True},
        {"storage_key": "../unsafe"},
        {"storage_key": "A" * 32},
        {"file_name": " "},
        {"content_type": "text/plain"},
        {"size_bytes": 0},
        {"sha256": "g" * 64},
        {"uploaded_by": False},
    )
    for change in invalid:
        with pytest.raises(ValueError):
            _validate_document_version_file_insert(None, None, valid_archive(**change))


def test_document_version_file_archive_cannot_be_updated_or_deleted():
    with pytest.raises(ValueError, match="immutable"):
        _block_document_version_file_mutation(None, None, valid_archive())
