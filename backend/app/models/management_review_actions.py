"""Traceable execution records for management review decisions."""
from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, JSON, event
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import inspect
from app.models.base import Base

def utcnow():
    return datetime.now(timezone.utc)

class ManagementReviewAction(Base):
    __tablename__ = "management_review_actions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    review_id: Mapped[int] = mapped_column(ForeignKey("management_reviews.id", ondelete="RESTRICT"), index=True)
    action_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    description: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(24), default="open", index=True)
    completion_evidence: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class ManagementReviewActionEvent(Base):
    __tablename__ = "management_review_action_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    action_id: Mapped[int] = mapped_column(ForeignKey("management_review_actions.id", ondelete="RESTRICT"), index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

def _block_management_review_action_event_mutation(mapper, connection, target):
    raise ValueError("ManagementReviewActionEvent is append-only and cannot be updated")

def _block_management_review_action_event_delete(mapper, connection, target):
    raise ValueError("ManagementReviewActionEvent is append-only and cannot be deleted")

event.listen(ManagementReviewActionEvent, "before_update", _block_management_review_action_event_mutation)
event.listen(ManagementReviewActionEvent, "before_delete", _block_management_review_action_event_delete)
from sqlalchemy import select


def _valid_id(value):
    return type(value) is int and value > 0


def _aware(value):
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _validate_action_insert(mapper, connection, target):
    if not _valid_id(target.review_id) or not _valid_id(target.owner_id) or not _valid_id(target.created_by):
        raise ValueError("Management review action identifiers must be positive integers")
    if target.status is None:
        target.status = "open"
    if target.status != "open":
        raise ValueError("New management review actions must start open")
    if not isinstance(target.action_code, str) or not target.action_code.strip():
        raise ValueError("Management review action code is required")
    if not isinstance(target.description, str) or len(target.description.strip()) < 10:
        raise ValueError("Management review action description must be traceable")
    if target.created_at is None:
        target.created_at = utcnow()
    if target.updated_at is None:
        target.updated_at = target.created_at
    if not _aware(target.due_at) or not _aware(target.created_at) or not _aware(target.updated_at):
        raise ValueError("Management review action timestamps must be timezone-aware")
    if target.completion_evidence is not None:
        raise ValueError("New management review actions cannot contain completion evidence")
    review_status = connection.execute(
        __import__("sqlalchemy").text("SELECT status FROM management_reviews WHERE id = :review_id"),
        {"review_id": target.review_id},
    ).scalar_one_or_none()
    if review_status != "approved":
        raise ValueError("Management review actions must belong to an approved review")


def _validate_action_update(mapper, connection, target):
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    if not changed:
        return
    allowed = {"status", "completion_evidence", "updated_at"}
    if not changed.issubset(allowed):
        raise ValueError("Management review action identity, owner, due date and description are immutable")
    old_status = state.attrs.status.history.deleted
    new_status = state.attrs.status.history.added
    if len(old_status) != 1 or len(new_status) != 1:
        raise ValueError("Management review action status transition must be explicit")
    transitions = {"open": {"in_progress", "cancelled"}, "in_progress": {"completed", "cancelled"}}
    if new_status[0] not in transitions.get(old_status[0], set()):
        raise ValueError("Invalid management review action lifecycle transition")
    if not _aware(target.updated_at):
        raise ValueError("Management review action update timestamp must be timezone-aware")
    if new_status[0] == "completed" and (
        not isinstance(target.completion_evidence, str) or len(target.completion_evidence.strip()) < 10
    ):
        raise ValueError("Completed management review actions require traceable evidence")
    if new_status[0] == "cancelled" and target.completion_evidence is not None:
        raise ValueError("Cancelled management review actions cannot contain completion evidence")


def _block_action_mutation(mapper, connection, target):
    raise ValueError("Management review actions cannot be deleted; use a controlled cancellation")


def _validate_action_event_insert(mapper, connection, target):
    if not _valid_id(target.action_id) or not _valid_id(target.actor_id):
        raise ValueError("Management review action event identifiers must be positive integers")
    if target.created_at is None:
        target.created_at = utcnow()
    if not isinstance(target.details, dict) or not _aware(target.created_at):
        raise ValueError("Management review action event details and timestamp are required")
    if target.event_type == "created":
        if target.details.get("review_id") is None or target.details.get("owner_id") is None:
            raise ValueError("Action creation event must preserve review and owner provenance")
    elif target.event_type == "status_changed":
        previous, requested = target.details.get("from"), target.details.get("to")
        transitions = {"open": {"in_progress", "cancelled"}, "in_progress": {"completed", "cancelled"}}
        if requested not in transitions.get(previous, set()):
            raise ValueError("Action event records an invalid lifecycle transition")
        if requested == "completed" and (
            not isinstance(target.details.get("evidence"), str)
            or len(target.details["evidence"].strip()) < 10
        ):
            raise ValueError("Completion event must preserve traceable evidence")
        if requested == "cancelled" and (
            not isinstance(target.details.get("cancellation_reason"), str)
            or len(target.details["cancellation_reason"].strip()) < 10
        ):
            raise ValueError("Cancellation event must preserve a traceable cancellation reason")
    else:
        raise ValueError("Unsupported management review action event type")


event.listen(ManagementReviewAction, "before_insert", _validate_action_insert)
event.listen(ManagementReviewAction, "before_update", _validate_action_update)
event.listen(ManagementReviewAction, "before_delete", _block_action_mutation)
event.listen(ManagementReviewActionEvent, "before_insert", _validate_action_event_insert)

