"""Traceable execution records for management review decisions."""
from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, JSON, event
from sqlalchemy.orm import Mapped, mapped_column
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
