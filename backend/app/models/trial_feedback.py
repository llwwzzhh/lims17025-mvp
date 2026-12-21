"""Controlled trial feedback and defect verification records."""
from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, event, text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base

def utcnow():
    return datetime.now(timezone.utc)

class TrialFeedback(Base):
    __tablename__ = "laboratory_trial_feedback"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    feedback_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    source: Mapped[str] = mapped_column(String(30), nullable=False)
    trial_reference: Mapped[str | None] = mapped_column(String(120))
    module: Mapped[str] = mapped_column(String(80), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(240), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    reproduction_steps: Mapped[str | None] = mapped_column(Text)
    expected_result: Mapped[str | None] = mapped_column(Text)
    actual_result: Mapped[str | None] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="submitted", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    assigned_to: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    defect_reference: Mapped[str | None] = mapped_column(String(160))
    fix_commit_sha: Mapped[str | None] = mapped_column(String(64))
    fix_version: Mapped[str | None] = mapped_column(String(40))
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verification_result: Mapped[str | None] = mapped_column(String(20))
    verification_evidence: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

class TrialFeedbackEvent(Base):
    __tablename__ = "laboratory_trial_feedback_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    feedback_id: Mapped[int] = mapped_column(ForeignKey("laboratory_trial_feedback.id", ondelete="RESTRICT"), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30), nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=False)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

def _validate_feedback_insert(mapper, connection, target):
    if not target.feedback_code or not target.feedback_code.strip():
        raise ValueError("Feedback code is required")
    if target.source not in {"internal_trial", "user_acceptance", "pilot"}:
        raise ValueError("Unsupported trial feedback source")
    if target.category not in {"bug", "usability", "workflow", "data", "security", "performance", "other"}:
        raise ValueError("Unsupported feedback category")
    if target.severity not in {"low", "medium", "high", "critical"}:
        raise ValueError("Unsupported feedback severity")
    if target.status != "submitted":
        raise ValueError("Trial feedback must begin in submitted state")

def _validate_feedback_event(mapper, connection, target):
    transitions = {
        "triage": ("submitted", "triaged"),
        "defect_opened": ("triaged", "defect_open"),
        "not_a_defect": ("triaged", "not_a_defect"),
        "work_started": ("defect_open", "in_progress"),
        "rework_started": ("reopened", "in_progress"),
        "ready_for_verification": ("in_progress", "ready_for_verification"),
        "verified": ("ready_for_verification", "verified"),
        "reopened": ("ready_for_verification", "reopened"),
        "closed": ("verified", "closed"),
    }
    if target.action not in transitions or transitions[target.action] != (target.from_status, target.to_status):
        raise ValueError("Trial feedback event does not match an allowed transition")
    if not target.notes or len(target.notes.strip()) < 5:
        raise ValueError("Trial feedback event requires substantive notes")
    connection.execute(text("SELECT id FROM laboratory_trial_feedback WHERE id=:id FOR UPDATE"), {"id": target.feedback_id})
    latest = connection.execute(text("SELECT to_status FROM laboratory_trial_feedback_events WHERE feedback_id=:id ORDER BY id DESC LIMIT 1"), {"id": target.feedback_id}).scalar()
    if latest is None and target.action != "triaged":
        raise ValueError("Feedback event history must begin with triage")
    if latest is not None and latest != target.from_status:
        raise ValueError("Feedback event must continue from the latest status")

def _block_event_change(mapper, connection, target):
    raise ValueError("Trial feedback events are append-only")

event.listen(TrialFeedback, "before_insert", _validate_feedback_insert)
event.listen(TrialFeedbackEvent, "before_insert", _validate_feedback_event)
event.listen(TrialFeedbackEvent, "before_update", _block_event_change)
event.listen(TrialFeedbackEvent, "before_delete", _block_event_change)
