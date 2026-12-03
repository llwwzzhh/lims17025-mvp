"""Internal audit and management review records for ISO/IEC 17025."""
from datetime import datetime, timezone
from typing import Any
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, event, inspect
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class InternalAudit(Base):
    __tablename__ = "internal_audits"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    audit_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(240))
    scope: Mapped[str] = mapped_column(Text)
    criteria: Mapped[str] = mapped_column(Text)
    audit_type: Mapped[str] = mapped_column(String(40))
    planned_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    planned_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lead_auditor_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    auditor_ids: Mapped[list[Any]] = mapped_column(JSON, default=list)
    checklist: Mapped[list[Any]] = mapped_column(JSON, default=list)
    findings: Mapped[list[Any]] = mapped_column(JSON, default=list)
    conclusion: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="planned", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ManagementReview(Base):
    __tablename__ = "management_reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    review_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    review_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    participants: Mapped[list[Any]] = mapped_column(JSON, default=list)
    inputs: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    outputs: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    action_items: Mapped[list[Any]] = mapped_column(JSON, default=list)
    conclusion: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    prepared_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))



def _protect_completed_internal_audit(mapper, connection, target) -> None:
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    if not changed:
        return
    old_status = state.attrs.status.history.deleted
    new_status = state.attrs.status.history.added
    if old_status == ["completed"] and new_status == ["approved"]:
        allowed = {"status", "approved_by", "approved_at"}
        if changed.issubset(allowed) and target.approved_by is not None and target.approved_at is not None:
            return
    raise ValueError("Completed internal audit findings and evidence are immutable; create a controlled follow-up record")


def _protect_approved_management_review(mapper, connection, target) -> None:
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    if not changed:
        return
    raise ValueError("Approved management review is immutable; record follow-up actions separately")


event.listen(InternalAudit, "before_update", _protect_completed_internal_audit)
event.listen(ManagementReview, "before_update", _protect_approved_management_review)
