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


def test_document_version_archive_verifies_size_and_sha256(tmp_path):
    import hashlib
    from app.api.core import _verify_document_version_archive

    root = tmp_path / "controlled-documents"
    root.mkdir()
    payload = b"%PDF-1.7\ncontrolled procedure"
    key = "c" * 32
    (root / key).write_bytes(payload)
    archive = valid_archive(
        storage_key=key,
        size_bytes=len(payload),
        sha256=hashlib.sha256(payload).hexdigest(),
    )
    assert _verify_document_version_archive(archive, storage_root=tmp_path) == root / key


def test_document_version_archive_rejects_tampering_and_missing_file(tmp_path):
    import hashlib
    from fastapi import HTTPException
    from app.api.core import _verify_document_version_archive

    root = tmp_path / "controlled-documents"
    root.mkdir()
    payload = b"%PDF-1.7\noriginal"
    key = "d" * 32
    path = root / key
    path.write_bytes(payload)
    archive = valid_archive(
        storage_key=key,
        size_bytes=len(payload),
        sha256=hashlib.sha256(payload).hexdigest(),
    )
    path.write_bytes(b"%PDF-1.7\nmodified")
    with pytest.raises(HTTPException) as error:
        _verify_document_version_archive(archive, storage_root=tmp_path)
    assert error.value.status_code == 409
    path.unlink()
    with pytest.raises(HTTPException) as missing:
        _verify_document_version_archive(archive, storage_root=tmp_path)
    assert missing.value.status_code == 409


def test_document_version_archive_rejects_symlink_escape(tmp_path):
    import hashlib
    from fastapi import HTTPException
    from app.api.core import _verify_document_version_archive

    root = tmp_path / "controlled-documents"
    root.mkdir()
    outside = tmp_path / "outside.pdf"
    payload = b"%PDF-1.7\\noutside"
    outside.write_bytes(payload)
    key = "e" * 32
    (root / key).symlink_to(outside)
    archive = valid_archive(
        storage_key=key,
        size_bytes=len(payload),
        sha256=hashlib.sha256(payload).hexdigest(),
    )
    with pytest.raises(HTTPException) as error:
        _verify_document_version_archive(archive, storage_root=tmp_path)
    assert error.value.status_code == 409


def test_document_version_archive_rejects_invalid_content_type_metadata(tmp_path):
    from fastapi import HTTPException
    from app.api.core import _verify_document_version_archive

    archive = valid_archive(content_type="application/octet-stream")
    with pytest.raises(HTTPException) as error:
        _verify_document_version_archive(archive, storage_root=tmp_path)
    assert error.value.status_code == 409
