import pytest
from pydantic import ValidationError
from app.schemas_document_read_assignments import DocumentReadAssignmentCreate,DocumentReadAcknowledge

def test_document_read_assignment_due_date_requires_timezone():
 DocumentReadAssignmentCreate(document_version_id=1,user_id=2,due_at="2026-12-31T12:00:00Z")
 with pytest.raises(ValidationError):
  DocumentReadAssignmentCreate(document_version_id=1,user_id=2,due_at="2026-12-31T12:00:00")

def test_document_read_assignment_rejects_boolean_identifiers():
 for field in ("document_version_id", "user_id"):
  values={"document_version_id":1,"user_id":2}
  values[field]=True
  with pytest.raises(ValidationError):
   DocumentReadAssignmentCreate(**values)


def test_document_acknowledgement_requires_substantive_confirmation():
 DocumentReadAcknowledge(acknowledgement_text="I have read and understood the currently approved controlled procedure.")
 with pytest.raises(ValidationError):
  DocumentReadAcknowledge(acknowledgement_text="ok")


def test_required_reading_due_date_must_be_future():
 from datetime import datetime, timezone, timedelta
 from fastapi import HTTPException
 from app.api.document_read_assignments import _validate_document_read_due_at
 now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
 _validate_document_read_due_at(now + timedelta(seconds=1), now=now)
 with pytest.raises(HTTPException) as exc:
  _validate_document_read_due_at(now, now=now)
 assert exc.value.status_code == 422
 with pytest.raises(HTTPException):
  _validate_document_read_due_at(now - timedelta(days=1), now=now)


def test_document_read_assignment_only_allows_one_complete_acknowledgement():
 from datetime import datetime, timezone
 from app.models.document_read_assignments import (
  DocumentReadAssignment,
  _guard_document_read_assignment_update,
  _block_document_read_assignment_delete,
 )
 item = DocumentReadAssignment(
  id=1, document_version_id=2, user_id=3, assigned_by=4,
  status="acknowledged", acknowledged_at=datetime.now(timezone.utc),
  acknowledgement_text="I have read and understood the controlled procedure.",
 )
 with pytest.raises(ValueError, match="immutable"):
  _guard_document_read_assignment_update(None, None, item)
 with pytest.raises(ValueError, match="cannot be deleted"):
  _block_document_read_assignment_delete(None, None, item)


def test_document_read_assignment_event_is_append_only():
 from app.models.document_read_assignments import (
  DocumentReadAssignmentEvent,
  _block_document_read_event_mutation,
  _block_document_read_event_delete,
 )
 event = DocumentReadAssignmentEvent(id=1, assignment_id=2, event_type="assigned")
 with pytest.raises(ValueError, match="append-only"):
  _block_document_read_event_mutation(None, None, event)
 with pytest.raises(ValueError, match="append-only"):
  _block_document_read_event_delete(None, None, event)
