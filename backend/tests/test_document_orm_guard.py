"""ORM-level immutability and independent approval controls for controlled documents."""

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy.orm.attributes import set_committed_value

from app.models.core import (
    ControlledDocument,
    DocumentVersion,
    _validate_controlled_document_insert,
    _guard_controlled_document_update,
    _block_controlled_document_delete,
    _validate_document_version_insert,
    _guard_document_version_update,
    _block_document_version_delete,
)


class Result:
    def __init__(self, row):
        self.row = row

    def first(self):
        return self.row


class Connection:
    def __init__(self, rows):
        self.rows = list(rows)

    def execute(self, *args, **kwargs):
        return Result(self.rows.pop(0))


def committed_document(**changes):
    values = dict(
        id=1, document_code="SOP-001", title="Test method",
        document_type="procedure", current_version="A",
        status="draft", created_by=7,
        created_at=datetime.now(timezone.utc),
    )
    values.update(changes)
    item = ControlledDocument(**values)
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    return item


def committed_version(**changes):
    values = dict(
        id=2, document_id=1, version="B",
        change_summary="Updated acceptance criteria",
        file_reference=None, status="draft",
        approved_by=None, approved_at=None, created_by=7,
        created_at=datetime.now(timezone.utc),
    )
    values.update(changes)
    item = DocumentVersion(**values)
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    return item


def test_controlled_document_insert_requires_draft_and_traceable_identity():
    now = datetime.now(timezone.utc)
    base = dict(
        document_code=" SOP-001 ", title=" Test method ",
        document_type=" procedure ", current_version=" A ",
        status="draft", created_by=7, created_at=now,
    )
    item = SimpleNamespace(**base)
    _validate_controlled_document_insert(None, None, item)
    assert item.document_code == "SOP-001"
    assert item.title == "Test method"

    for field, value in (
        ("document_code", " "),
        ("title", ""),
        ("document_type", " "),
        ("current_version", " "),
        ("status", "active"),
        ("created_by", True),
        ("created_at", datetime(2026, 12, 1)),
        ("created_at", datetime.now(timezone.utc).replace(year=2030)),
    ):
        with pytest.raises(ValueError):
            _validate_controlled_document_insert(
                None, None, SimpleNamespace(**{**base, field: value})
            )


def test_controlled_document_update_only_allows_version_or_lifecycle_changes():
    item = committed_document()
    item.title = "Uncontrolled title edit"
    with pytest.raises(ValueError, match="immutable"):
        _guard_controlled_document_update(None, None, item)

    item = committed_document(status="active")
    item.current_version = "C"
    with pytest.raises(ValueError, match="return the document to draft status"):
        _guard_controlled_document_update(None, None, item)

    item = committed_document(status="active")
    item.status = "draft"
    item.current_version = "B"
    _guard_controlled_document_update(None, None, item)

    unchanged_revision = committed_document(status="active")
    unchanged_revision.status = "draft"
    with pytest.raises(ValueError, match="with a new version"):
        _guard_controlled_document_update(None, None, unchanged_revision)


def test_controlled_document_cannot_be_deleted():
    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_controlled_document_delete(None, None, SimpleNamespace())


def test_document_version_insert_requires_existing_parent_and_draft_state():
    now = datetime.now(timezone.utc)
    base = dict(
        document_id=1, version=" B ",
        change_summary=" Revision ", file_reference=None,
        status="draft", approved_by=None, approved_at=None,
        created_by=7, created_at=now,
    )
    item = SimpleNamespace(**base)
    _validate_document_version_insert(None, Connection([(1,)]), item)
    assert item.version == "B"
    assert item.change_summary == "Revision"

    for field, value in (
        ("document_id", True),
        ("created_by", 0),
        ("version", " "),
        ("change_summary", " "),
        ("status", "approved"),
        ("approved_by", 9),
        ("created_at", datetime(2026, 12, 1)),
    ):
        with pytest.raises(ValueError):
            _validate_document_version_insert(
                None, Connection([(1,)]),
                SimpleNamespace(**{**base, field: value}),
            )

    with pytest.raises(ValueError, match="existing controlled document"):
        _validate_document_version_insert(None, Connection([None]), SimpleNamespace(**base))


def test_document_version_requires_independent_approval_of_current_version():
    item = committed_version()
    item.status = "approved"
    item.approved_by = 9
    item.approved_at = datetime.now(timezone.utc)
    _guard_document_version_update(None, Connection([("B",)]), item)

    author_approval = committed_version()
    author_approval.status = "approved"
    author_approval.approved_by = 7
    author_approval.approved_at = datetime.now(timezone.utc)
    with pytest.raises(ValueError, match="cannot independently approve"):
        _guard_document_version_update(None, Connection([("B",)]), author_approval)

    stale = committed_version()
    stale.status = "approved"
    stale.approved_by = 9
    stale.approved_at = datetime.now(timezone.utc)
    with pytest.raises(ValueError, match="current controlled document version"):
        _guard_document_version_update(None, Connection([("C",)]), stale)


def test_document_version_content_and_approval_provenance_are_immutable():
    item = committed_version(status="approved", approved_by=9, approved_at=datetime.now(timezone.utc))
    item.change_summary = "Tampered after approval"
    with pytest.raises(ValueError, match="content and identity are immutable"):
        _guard_document_version_update(None, Connection([]), item)

    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_document_version_delete(None, None, SimpleNamespace())

def test_document_version_approval_timestamp_must_follow_creation_and_not_be_future():
    item = committed_version()
    item.status = "approved"
    item.approved_by = 9
    item.approved_at = item.created_at.replace(year=item.created_at.year - 1)
    with pytest.raises(ValueError, match="cannot precede creation"):
        _guard_document_version_update(None, Connection([("B",)]), item)

    item = committed_version()
    item.status = "approved"
    item.approved_by = 9
    item.approved_at = datetime.now(timezone.utc).replace(year=2030)
    with pytest.raises(ValueError, match="cannot be in the future"):
        _guard_document_version_update(None, Connection([("B",)]), item)




def test_document_version_approval_requires_archived_pdf():
    from fastapi import HTTPException
    from app.api.core import _validate_document_version_archive_for_approval

    _validate_document_version_archive_for_approval(True)
    with pytest.raises(HTTPException) as error:
        _validate_document_version_archive_for_approval(False)
    assert error.value.status_code == 409
