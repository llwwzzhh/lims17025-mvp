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


def test_document_read_assignment_model_insert_requires_clean_assigned_state():
 from datetime import datetime, timezone
 from app.models.document_read_assignments import DocumentReadAssignment, _validate_document_read_assignment_insert
 class Result:
  def __init__(self, row): self.row = row
  def first(self): return self.row
 class Connection:
  def __init__(self, row): self.row = row
  def execute(self, statement, params): return Result(self.row)
 now = datetime.now(timezone.utc)
 eligible = ("approved", "active", "A", "A", True)
 connection = Connection(eligible)
 item = DocumentReadAssignment(document_version_id=1, user_id=2, assigned_by=3, status="assigned", created_at=now)
 _validate_document_read_assignment_insert(None, connection, item)
 item.status = "acknowledged"
 with pytest.raises(ValueError, match="start in assigned"):
  _validate_document_read_assignment_insert(None, connection, item)
 item.status = "assigned"
 item.acknowledged_at = now
 with pytest.raises(ValueError, match="cannot contain acknowledgement"):
  _validate_document_read_assignment_insert(None, connection, item)
 item.acknowledged_at = None
 item.user_id = True
 with pytest.raises(ValueError, match="positive integer"):
  _validate_document_read_assignment_insert(None, connection, item)


def test_document_read_assignment_insert_rejects_unapproved_stale_or_inactive_records():
 from datetime import datetime, timezone
 from app.models.document_read_assignments import DocumentReadAssignment, _validate_document_read_assignment_insert
 class Result:
  def __init__(self, row): self.row = row
  def first(self): return self.row
 class Connection:
  def __init__(self, row): self.row = row
  def execute(self, statement, params): return Result(self.row)
 item = DocumentReadAssignment(document_version_id=1, user_id=2, assigned_by=3, status="assigned", created_at=datetime.now(timezone.utc))
 for row, message in (
  (None, "existing document version and user"),
  (("draft", "active", "A", "A", True), "current approved version"),
  (("approved", "draft", "A", "A", True), "current approved version"),
  (("approved", "active", "B", "A", True), "current approved version"),
  (("approved", "active", "A", "A", False), "active user"),
 ):
  with pytest.raises(ValueError, match=message):
   _validate_document_read_assignment_insert(None, Connection(row), item)


def test_document_read_assignment_event_insert_matches_parent_actor_and_state():
 from datetime import datetime, timezone
 from types import SimpleNamespace
 from app.models.document_read_assignments import DocumentReadAssignmentEvent, _validate_document_read_assignment_event_insert

 class Result:
  def __init__(self, row): self.row = row
  def mappings(self): return self
  def first(self): return self.row
 class Connection:
  def __init__(self, row): self.row = row
  def execute(self, statement, params): return Result(self.row)

 now = datetime.now(timezone.utc)
 assigned_parent = {"user_id": 2, "assigned_by": 3, "status": "assigned", "acknowledgement_text": None}
 assigned = DocumentReadAssignmentEvent(assignment_id=10, event_type="assigned", details={"document_code": "SOP-01", "version": "A"}, actor_id=3, created_at=now)
 _validate_document_read_assignment_event_insert(None, Connection(assigned_parent), assigned)
 assigned.actor_id = 2
 with pytest.raises(ValueError, match="actor and parent state"):
  _validate_document_read_assignment_event_insert(None, Connection(assigned_parent), assigned)

 acknowledged_parent = {"user_id": 2, "assigned_by": 3, "status": "acknowledged", "acknowledgement_text": "I have read and understood the controlled procedure."}
 acknowledged = DocumentReadAssignmentEvent(assignment_id=10, event_type="acknowledged", details={"acknowledgement_text": acknowledged_parent["acknowledgement_text"]}, actor_id=2, created_at=now)
 _validate_document_read_assignment_event_insert(None, Connection(acknowledged_parent), acknowledged)
 acknowledged.details["acknowledgement_text"] = "different"
 with pytest.raises(ValueError, match="exactly preserve"):
  _validate_document_read_assignment_event_insert(None, Connection(acknowledged_parent), acknowledged)


def test_document_read_assignment_event_insert_rejects_missing_parent_and_naive_timestamp():
 from datetime import datetime
 from app.models.document_read_assignments import DocumentReadAssignmentEvent, _validate_document_read_assignment_event_insert
 class Result:
  def mappings(self): return self
  def first(self): return None
 class Connection:
  def execute(self, statement, params): return Result()
 item = DocumentReadAssignmentEvent(assignment_id=10, event_type="assigned", details={}, actor_id=3, created_at=datetime(2026, 12, 1))
 with pytest.raises(ValueError, match="timezone-aware"):
  _validate_document_read_assignment_event_insert(None, Connection(), item)



def test_document_read_acknowledgement_requires_valid_time_and_substantive_text():
 from datetime import datetime, timezone, timedelta
 from types import SimpleNamespace
 from app.models.document_read_assignments import _validate_document_read_acknowledgement_values

 now = datetime.now(timezone.utc)
 valid = SimpleNamespace(
  created_at=now - timedelta(minutes=5),
  acknowledged_at=now,
  acknowledgement_text="I have read and understood this controlled procedure.",
 )
 _validate_document_read_acknowledgement_values(valid)
 for ack_at, text in (
  (now + timedelta(minutes=1), "I have read and understood this controlled procedure."),
  (now - timedelta(minutes=10), "I have read and understood this controlled procedure."),
  (now, "ok"),
  (datetime(2026, 12, 1, 12), "I have read and understood this controlled procedure."),
 ):
  candidate = SimpleNamespace(
   created_at=now - timedelta(minutes=5),
   acknowledged_at=ack_at,
   acknowledgement_text=text,
  )
  with pytest.raises(ValueError, match="substantive text"):
   _validate_document_read_acknowledgement_values(candidate)


def test_document_read_assignment_orm_rejects_past_due_date():
 from datetime import datetime, timezone, timedelta
 from app.models.document_read_assignments import DocumentReadAssignment, _validate_document_read_assignment_insert

 class Result:
  def first(self): return ("approved", "active", "A", "A", True)
 class Connection:
  def execute(self, statement, params): return Result()

 now = datetime.now(timezone.utc)
 item = DocumentReadAssignment(
  document_version_id=1, user_id=2, assigned_by=3, status="assigned",
  created_at=now, due_at=now - timedelta(seconds=1),
 )
 with pytest.raises(ValueError, match="due date must be in the future"):
  _validate_document_read_assignment_insert(None, Connection(), item)


def test_overdue_document_reading_query_filters_only_unacknowledged_past_due_assignments():
 from datetime import datetime, timezone
 from sqlalchemy.dialects import postgresql
 from app.api.document_read_assignments import _overdue_document_read_assignments_query

 statement = _overdue_document_read_assignments_query(at=datetime(2026, 12, 12, 12, tzinfo=timezone.utc))
 compiled = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
 assert "document_read_assignments.status = 'assigned'" in compiled
 assert "document_read_assignments.due_at is not null" in compiled
 assert "document_read_assignments.due_at <=" in compiled
 assert "order by document_read_assignments.due_at asc" in compiled
 assert "limit" in compiled


def test_overdue_document_reading_paged_query_has_no_fixed_row_cap_and_stable_order():
 from datetime import datetime, timezone
 from sqlalchemy.dialects import postgresql
 from app.api.document_read_assignments import _overdue_document_read_assignments_base_query

 statement = _overdue_document_read_assignments_base_query(at=datetime(2026, 12, 12, 12, tzinfo=timezone.utc))
 compiled = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
 assert "document_read_assignments.status = 'assigned'" in compiled
 assert "document_read_assignments.due_at is not null" in compiled
 assert "document_read_assignments.due_at <=" in compiled
 assert "order by document_read_assignments.due_at asc, document_read_assignments.id asc" in compiled
 assert " limit " not in compiled
