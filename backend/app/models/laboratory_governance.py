"""Impartiality risk records for an independent testing laboratory."""
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, event, inspect
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LaboratoryImpartialityRisk(Base):
    __tablename__ = "laboratory_impartiality_risks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    risk_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    category: Mapped[str] = mapped_column(String(60), index=True)
    activity_scope: Mapped[str] = mapped_column(String(240))
    risk_source: Mapped[str] = mapped_column(String(240))
    risk_description: Mapped[str] = mapped_column(Text)
    affected_party: Mapped[str | None] = mapped_column(String(240))
    inherent_likelihood: Mapped[int] = mapped_column(Integer)
    inherent_impact: Mapped[int] = mapped_column(Integer)
    existing_controls: Mapped[str] = mapped_column(Text)
    proposed_actions: Mapped[str | None] = mapped_column(Text)
    residual_likelihood: Mapped[int | None] = mapped_column(Integer)
    residual_impact: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(30), default="identified", index=True)
    owner_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    review_decision: Mapped[str | None] = mapped_column(String(30))
    review_notes: Mapped[str | None] = mapped_column(Text)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryConfidentialityRecord(Base):
    __tablename__ = "laboratory_confidentiality_records"
    __table_args__ = (UniqueConstraint("record_code", name="uq_laboratory_confidentiality_record_code"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_code: Mapped[str] = mapped_column(String(80), index=True)
    record_type: Mapped[str] = mapped_column(String(50), index=True)
    subject_name: Mapped[str] = mapped_column(String(240))
    subject_reference: Mapped[str | None] = mapped_column(String(160))
    information_scope: Mapped[str] = mapped_column(Text)
    purpose_or_legal_basis: Mapped[str | None] = mapped_column(Text)
    evidence_reference: Mapped[str] = mapped_column(String(500))
    effective_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

def _guard_confidentiality_record_update(mapper, connection, target):
    """Confidentiality commitments are immutable after creation and review is one-way."""
    state = inspect(target)
    immutable_fields = (
        "record_code", "record_type", "subject_name", "subject_reference",
        "information_scope", "purpose_or_legal_basis", "evidence_reference",
        "effective_at", "expires_at", "created_by", "created_at",
    )
    if any(state.attrs[name].history.has_changes() for name in immutable_fields):
        raise ValueError("Confidentiality record content and evidence are immutable")
    status_history = state.attrs.status.history
    if not status_history.has_changes():
        raise ValueError("Confidentiality record updates require a one-way review transition")
    old_status = status_history.deleted[0] if status_history.deleted else None
    if old_status != "draft" or target.status not in {"approved", "rejected"}:
        raise ValueError("Confidentiality record review is final and cannot be reopened or overwritten")
    if target.review_notes is None or not target.review_notes.strip():
        raise ValueError("Confidentiality review requires documented notes")
    if target.status == "approved":
        if target.approved_by is None or target.approved_at is None:
            raise ValueError("Approved confidentiality record requires reviewer and timestamp")
    elif target.approved_by is not None or target.approved_at is not None:
        raise ValueError("Rejected confidentiality record cannot contain approval provenance")

def _block_confidentiality_record_delete(mapper, connection, target):
    raise ValueError("Confidentiality records cannot be deleted; retain the audit trail")

event.listen(LaboratoryConfidentialityRecord, "before_update", _guard_confidentiality_record_update)
event.listen(LaboratoryConfidentialityRecord, "before_delete", _block_confidentiality_record_delete)


def _guard_impartiality_risk_update(mapper, connection, target):
    """Freeze the original risk assessment; permit only documented independent reviews."""
    state = inspect(target)
    immutable_fields = (
        "risk_code", "category", "activity_scope", "risk_source",
        "risk_description", "affected_party", "inherent_likelihood",
        "inherent_impact", "existing_controls", "proposed_actions",
        "owner_user_id", "created_by", "created_at",
    )
    if any(state.attrs[name].history.has_changes() for name in immutable_fields):
        raise ValueError("Original impartiality risk assessment is immutable")

    review_fields = {
        "residual_likelihood", "residual_impact", "status",
        "reviewed_by", "review_decision", "review_notes", "reviewed_at",
    }
    changed_review_fields = {
        name for name in review_fields if state.attrs[name].history.has_changes()
    }
    if not changed_review_fields:
        raise ValueError("Impartiality risk updates require a documented review")
    if state.attrs.status.history.has_changes():
        old_status = state.attrs.status.history.deleted[0] if state.attrs.status.history.deleted else None
    else:
        old_status = target.status
    if old_status in {"controlled", "accepted"}:
        raise ValueError("A finalized impartiality risk review cannot be overwritten")
    if target.status not in {"action_required", "controlled", "accepted"}:
        raise ValueError("Invalid impartiality risk review status")
    if target.review_decision != target.status:
        raise ValueError("Impartiality risk status must match the review decision")
    if target.reviewed_by is None or target.reviewed_by == target.created_by:
        raise ValueError("Impartiality risk review requires an independent reviewer")
    if target.reviewed_at is None or target.reviewed_at.tzinfo is None or target.reviewed_at.utcoffset() is None:
        raise ValueError("Impartiality risk review requires a timezone-aware timestamp")
    if target.review_notes is None or not target.review_notes.strip():
        raise ValueError("Impartiality risk review requires documented notes")
    for score in (target.residual_likelihood, target.residual_impact):
        if isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 5:
            raise ValueError("Residual risk scores must be integers between 1 and 5")


def _block_impartiality_risk_delete(mapper, connection, target):
    raise ValueError("Impartiality risk records cannot be deleted; retain the assessment history")


event.listen(LaboratoryImpartialityRisk, "before_update", _guard_impartiality_risk_update)
event.listen(LaboratoryImpartialityRisk, "before_delete", _block_impartiality_risk_delete)
