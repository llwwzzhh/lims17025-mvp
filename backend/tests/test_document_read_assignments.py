import pytest
from pydantic import ValidationError
from app.schemas_document_read_assignments import DocumentReadAssignmentCreate,DocumentReadAcknowledge

def test_document_read_assignment_due_date_requires_timezone():
 DocumentReadAssignmentCreate(document_version_id=1,user_id=2,due_at="2026-12-31T12:00:00Z")
 with pytest.raises(ValidationError):
  DocumentReadAssignmentCreate(document_version_id=1,user_id=2,due_at="2026-12-31T12:00:00")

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
