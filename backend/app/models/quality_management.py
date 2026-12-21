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



def _positive_user_id(value: Any) -> bool:
    return type(value) is int and value > 0


def _aware_timestamp(value: datetime | None) -> bool:
    return (
        isinstance(value, datetime)
        and value.tzinfo is not None
        and value.utcoffset() is not None
    )


def _validate_internal_audit_insert(mapper, connection, target) -> None:
    if target.status not in (None, "planned"):
        raise ValueError("New internal audits must start in planned status")
    if not _positive_user_id(target.created_by):
        raise ValueError("Internal audit creator must be a positive user identifier")
    if not _positive_user_id(target.lead_auditor_id):
        raise ValueError("Internal audit lead auditor must be a positive user identifier")
    if not isinstance(target.auditor_ids, list) or any(
        not _positive_user_id(uid) for uid in target.auditor_ids
    ) or len(target.auditor_ids) != len(set(target.auditor_ids)):
        raise ValueError("Internal audit roster must contain unique positive user identifiers")
    if target.lead_auditor_id in (target.auditor_ids or []):
        raise ValueError("Internal audit lead auditor cannot also appear in the auditor roster")
    if not _aware_timestamp(target.planned_start) or not _aware_timestamp(target.planned_end):
        raise ValueError("Internal audit planned timestamps must be timezone-aware")
    if target.planned_end <= target.planned_start:
        raise ValueError("Internal audit planned end must be after its planned start")
    if any(getattr(target, field) is not None for field in ("completed_at", "approved_by", "approved_at")):
        raise ValueError("A new internal audit cannot contain completion or approval provenance")


def _valid_internal_audit_findings(findings: list[Any]) -> bool:
    """Enforce structured, uniquely coded objective findings at the persistence boundary."""
    if not isinstance(findings, list):
        return False
    allowed = {"conformity", "observation", "minor_nc", "major_nc"}
    required = ("finding_code", "classification", "requirement", "objective_evidence", "description")
    codes: set[str] = set()
    for finding in findings:
        if not isinstance(finding, dict):
            return False
        if any(
            not isinstance(finding.get(field), str) or not finding[field].strip()
            for field in required
        ):
            return False
        if finding["classification"] not in allowed:
            return False
        code = finding["finding_code"].strip().casefold()
        if code in codes:
            return False
        codes.add(code)
    return True


def _protect_completed_internal_audit(mapper, connection, target) -> None:
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    if not changed:
        return

    status_history = state.attrs.status.history
    old_status = status_history.deleted[0] if status_history.deleted else target.status
    new_status = status_history.added[0] if status_history.added else target.status

    if old_status == "planned" and new_status == "completed":
        allowed = {"status", "findings", "conclusion", "completed_at"}
        if (
            changed.issubset(allowed)
            and {"status", "conclusion", "completed_at"}.issubset(changed)
            and isinstance(target.findings, list)
            and _valid_internal_audit_findings(target.findings)
            and isinstance(target.conclusion, str)
            and bool(target.conclusion.strip())
            and _aware_timestamp(target.completed_at)
            and target.approved_by is None
            and target.approved_at is None
        ):
            return
        raise ValueError("Internal audit completion requires findings, a conclusion and timezone-aware completion provenance while preserving the approved plan and without approval")

    if old_status == "completed" and new_status == "approved":
        allowed = {"status", "approved_by", "approved_at"}
        if (
            changed.issubset(allowed)
            and _positive_user_id(target.approved_by)
            and target.approved_by not in (target.auditor_ids or [])
            and target.approved_by != target.lead_auditor_id
            and target.approved_by != target.created_by
            and _aware_timestamp(target.approved_at)
            and _aware_timestamp(target.completed_at)
        ):
            return
        raise ValueError("Internal audit approval requires a distinct positive reviewer and timezone-aware provenance")
    raise ValueError("Internal audit plan and completed findings are immutable outside planned-to-completed and completed-to-approved transitions")


def _validate_management_review_insert(mapper, connection, target) -> None:
    if target.status not in (None, "draft"):
        raise ValueError("New management reviews must start in draft status")
    if not _positive_user_id(target.prepared_by):
        raise ValueError("Management review preparer must be a positive user identifier")
    if not isinstance(target.participants, list) or any(
        not _positive_user_id(uid) for uid in target.participants
    ) or len(target.participants) != len(set(target.participants)):
        raise ValueError("Management review participants must be unique positive user identifiers")
    if target.prepared_by in (target.participants or []):
        raise ValueError("Management review preparer cannot be a listed participant")
    if any(getattr(target, field) is not None for field in ("approved_by", "approved_at")):
        raise ValueError("A new management review cannot contain approval provenance")
    if not _aware_timestamp(target.review_date) or not _aware_timestamp(target.period_start) or not _aware_timestamp(target.period_end):
        raise ValueError("Management review dates must be timezone-aware")
    if target.period_end < target.period_start:
        raise ValueError("Management review period end cannot precede its start")
    if not isinstance(target.inputs, dict) or not target.inputs:
        raise ValueError("Management review inputs are required")
    if not isinstance(target.outputs, dict) or not target.outputs:
        raise ValueError("Management review outputs are required")
    if not isinstance(target.action_items, list) or not target.action_items:
        raise ValueError("Management review action items are required")
    if not isinstance(target.conclusion, str) or not target.conclusion.strip():
        raise ValueError("Management review conclusion is required")


def _protect_approved_management_review(mapper, connection, target) -> None:
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    if not changed:
        return
    status_history = state.attrs.status.history
    if (
        changed.issubset({"status", "approved_by", "approved_at"})
        and status_history.deleted == ["draft"]
        and status_history.added == ["approved"]
        and _positive_user_id(target.approved_by)
        and target.approved_by != target.prepared_by
        and target.approved_by not in (target.participants or [])
        and _aware_timestamp(target.approved_at)
    ):
        return
    raise ValueError("Management review content is immutable; approval requires a distinct positive reviewer and timezone-aware provenance")


event.listen(InternalAudit, "before_insert", _validate_internal_audit_insert)
event.listen(InternalAudit, "before_update", _protect_completed_internal_audit)
event.listen(ManagementReview, "before_insert", _validate_management_review_insert)
event.listen(ManagementReview, "before_update", _protect_approved_management_review)
