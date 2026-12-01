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
