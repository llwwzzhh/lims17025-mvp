"""Controlled document required-reading assignments and immutable acknowledgements."""
from datetime import datetime,timezone
from sqlalchemy import DateTime,ForeignKey,Integer,String,Text,UniqueConstraint,JSON
from sqlalchemy.orm import Mapped,mapped_column
from app.models.base import Base
def utcnow():return datetime.now(timezone.utc)
class DocumentReadAssignment(Base):
 __tablename__="document_read_assignments"
 __table_args__=(UniqueConstraint("document_version_id","user_id",name="uq_document_read_assignment_version_user"),)
 id:Mapped[int]=mapped_column(Integer,primary_key=True)
 document_version_id:Mapped[int]=mapped_column(ForeignKey("document_versions.id",ondelete="RESTRICT"),index=True)
 user_id:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"),index=True)
 assigned_by:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 due_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
 status:Mapped[str]=mapped_column(String(24),default="assigned",index=True)
 acknowledged_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
 acknowledgement_text:Mapped[str|None]=mapped_column(Text)
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)
class DocumentReadAssignmentEvent(Base):
 __tablename__="document_read_assignment_events"
 id:Mapped[int]=mapped_column(Integer,primary_key=True)
 assignment_id:Mapped[int]=mapped_column(ForeignKey("document_read_assignments.id",ondelete="RESTRICT"),index=True)
 event_type:Mapped[str]=mapped_column(String(40))
 details:Mapped[dict]=mapped_column(JSON,default=dict)
 actor_id:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)

from sqlalchemy import event

def _block_document_read_event_mutation(mapper, connection, target):
    raise ValueError("DocumentReadAssignmentEvent is append-only and cannot be updated")

def _block_document_read_event_delete(mapper, connection, target):
    raise ValueError("DocumentReadAssignmentEvent is append-only and cannot be deleted")

event.listen(DocumentReadAssignmentEvent, "before_update", _block_document_read_event_mutation)
event.listen(DocumentReadAssignmentEvent, "before_delete", _block_document_read_event_delete)


def _validate_document_read_acknowledgement_values(target):
    if (
        not isinstance(target.acknowledged_at, datetime)
        or target.acknowledged_at.tzinfo is None
        or target.acknowledged_at.utcoffset() is None
        or target.acknowledged_at.astimezone(timezone.utc) > utcnow()
        or not isinstance(target.created_at, datetime)
        or target.created_at.tzinfo is None
        or target.created_at.utcoffset() is None
        or target.acknowledged_at.astimezone(timezone.utc) < target.created_at.astimezone(timezone.utc)
        or not isinstance(target.acknowledgement_text, str)
        or len(target.acknowledgement_text.strip()) < 15
    ):
        raise ValueError("Document acknowledgement requires substantive text and a valid non-future timestamp")


def _guard_document_read_assignment_update(mapper, connection, target):
    from sqlalchemy import inspect
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    allowed = {"status", "acknowledged_at", "acknowledgement_text"}
    status_history = state.attrs.status.history
    if (
        changed
        and changed.issubset(allowed)
        and status_history.deleted == ["assigned"]
        and status_history.added == ["acknowledged"]
    ):
        _validate_document_read_acknowledgement_values(target)
        return
    raise ValueError("DocumentReadAssignment is immutable except for one complete assigned-to-acknowledged transition")


def _block_document_read_assignment_delete(mapper, connection, target):
    raise ValueError("DocumentReadAssignment cannot be deleted; preserve reading history")


event.listen(DocumentReadAssignment, "before_update", _guard_document_read_assignment_update)
event.listen(DocumentReadAssignment, "before_delete", _block_document_read_assignment_delete)


def _positive_id(value, field_name):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")


def _aware_timestamp(value, field_name):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


def _validate_document_read_assignment_insert(mapper, connection, target):
    for field_name in ("document_version_id", "user_id", "assigned_by"):
        _positive_id(getattr(target, field_name, None), field_name)
    if target.status != "assigned":
        raise ValueError("DocumentReadAssignment must start in assigned status")
    if target.acknowledged_at is not None or target.acknowledgement_text is not None:
        raise ValueError("A new reading assignment cannot contain acknowledgement provenance")
    created_at = target.created_at or utcnow()
    _aware_timestamp(created_at, "created_at")
    if created_at.astimezone(timezone.utc) > utcnow():
        raise ValueError("Document reading assignment creation timestamp cannot be in the future")
    if target.due_at is not None:
        _aware_timestamp(target.due_at, "due_at")
        if target.due_at.astimezone(timezone.utc) <= utcnow():
            raise ValueError("Required-reading due date must be in the future")
    # Enforce the same eligibility rules below the API layer as well: direct ORM
    # writes must not assign obsolete, draft, inactive-document, or inactive-user records.
    from sqlalchemy import text
    eligibility = connection.execute(
        text(
            "SELECT dv.status, cd.status, cd.current_version, dv.version, u.is_active "
            "FROM document_versions dv "
            "JOIN controlled_documents cd ON cd.id = dv.document_id "
            "JOIN users u ON u.id = :user_id "
            "WHERE dv.id = :version_id"
        ),
        {"version_id": target.document_version_id, "user_id": target.user_id},
    ).first()
    if eligibility is None:
        raise ValueError("Required reading must reference an existing document version and user")
    if eligibility[0] != "approved" or eligibility[1] != "active" or eligibility[2] != eligibility[3]:
        raise ValueError("Required reading must reference the current approved version of an active document")
    if not eligibility[4]:
        raise ValueError("Required reading assignee must be an active user")


def _validate_document_read_assignment_event_insert(mapper, connection, target):
    _positive_id(target.assignment_id, "assignment_id")
    _positive_id(target.actor_id, "actor_id")
    _aware_timestamp(target.created_at or utcnow(), "created_at")
    if not isinstance(target.details, dict):
        raise ValueError("Document reading event details must be an object")
    if target.event_type not in {"assigned", "acknowledged"}:
        raise ValueError("Unsupported document reading event type")
    from sqlalchemy import text
    parent = connection.execute(
        text("SELECT user_id, assigned_by, status, acknowledgement_text FROM document_read_assignments WHERE id = :id"),
        {"id": target.assignment_id},
    ).mappings().first()
    if parent is None:
        raise ValueError("Document reading event must reference an existing assignment")
    if target.event_type == "assigned":
        if target.actor_id != parent["assigned_by"] or parent["status"] != "assigned":
            raise ValueError("Assignment event actor and parent state must match the assignment provenance")
        if not isinstance(target.details.get("document_code"), str) or not target.details["document_code"].strip():
            raise ValueError("Assignment event must preserve the controlled document code")
        if not isinstance(target.details.get("version"), str) or not target.details["version"].strip():
            raise ValueError("Assignment event must preserve the controlled document version")
    else:
        if target.actor_id != parent["user_id"] or parent["status"] != "acknowledged":
            raise ValueError("Acknowledgement event actor and parent state must match the assigned user")
        if not isinstance(parent["acknowledgement_text"], str) or target.details.get("acknowledgement_text") != parent["acknowledgement_text"]:
            raise ValueError("Acknowledgement event must exactly preserve the parent acknowledgement")


event.listen(DocumentReadAssignment, "before_insert", _validate_document_read_assignment_insert)
event.listen(DocumentReadAssignmentEvent, "before_insert", _validate_document_read_assignment_event_insert)
