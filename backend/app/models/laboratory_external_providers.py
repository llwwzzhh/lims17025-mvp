"""Control of externally provided products and services under ISO/IEC 17025."""
from datetime import date, datetime, timezone

from sqlalchemy import Date, DateTime, ForeignKey, Integer, String, Text, event, inspect
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LaboratoryExternalProvider(Base):
    """Approved-provider register for calibration, subcontract testing and other external services."""
    __tablename__ = "laboratory_external_providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    provider_name: Mapped[str] = mapped_column(String(200), index=True)
    service_category: Mapped[str] = mapped_column(String(80), index=True)
    supplied_scope: Mapped[str] = mapped_column(Text)
    risk_level: Mapped[str] = mapped_column(String(20), default="medium")
    evaluation_criteria: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspended_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    suspended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    suspension_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryExternalProviderEvaluation(Base):
    """Append-only evidence of external-provider monitoring and re-evaluation."""
    __tablename__ = "laboratory_external_provider_evaluations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider_id: Mapped[int] = mapped_column(ForeignKey("laboratory_external_providers.id", ondelete="RESTRICT"), index=True)
    result: Mapped[str] = mapped_column(String(30), index=True)
    evaluation_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_review_date: Mapped[date | None] = mapped_column(Date)
    criteria_summary: Mapped[str] = mapped_column(Text)
    evidence_reference: Mapped[str | None] = mapped_column(String(500))
    evaluated_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def _block_provider_evaluation_mutation(mapper, connection, target):
    raise ValueError("LaboratoryExternalProviderEvaluation is append-only and cannot be updated")


def _block_provider_evaluation_delete(mapper, connection, target):
    raise ValueError("LaboratoryExternalProviderEvaluation is append-only and cannot be deleted")


event.listen(LaboratoryExternalProviderEvaluation, "before_update", _block_provider_evaluation_mutation)
event.listen(LaboratoryExternalProviderEvaluation, "before_delete", _block_provider_evaluation_delete)


def _guard_external_provider_update(mapper, connection, target):
    state = inspect(target)
    immutable_fields = (
        "provider_code", "provider_name", "service_category", "supplied_scope",
        "risk_level", "evaluation_criteria", "created_by", "created_at",
    )
    changed_immutable = [
        name for name in immutable_fields if state.attrs[name].history.has_changes()
    ]
    if changed_immutable:
        raise ValueError("External provider identity and qualification scope are immutable")

    allowed_transitions = {
        "pending": {"approved", "suspended"},
        "approved": {"suspended"},
        "suspended": {"approved"},
    }
    status_history = state.attrs.status.history
    if not status_history.has_changes():
        raise ValueError("External provider updates require a valid status transition")
    old_status = status_history.deleted[0] if status_history.deleted else None
    new_status = target.status
    if old_status is None or new_status not in allowed_transitions.get(old_status, set()):
        raise ValueError("Invalid external provider status transition")

    if new_status == "approved":
        if target.approved_by is None or target.approved_at is None:
            raise ValueError("Provider approval requires independent actor and timestamp")
        if any((target.suspended_by, target.suspended_at, target.suspension_reason)):
            raise ValueError("Approved provider cannot retain suspension provenance")
    elif new_status == "suspended":
        if target.suspended_by is None or target.suspended_at is None:
            raise ValueError("Provider suspension requires actor and timestamp")
        if not target.suspension_reason or not target.suspension_reason.strip():
            raise ValueError("Provider suspension requires a reason")


def _block_external_provider_delete(mapper, connection, target):
    raise ValueError("External provider records cannot be deleted; suspend them instead")


event.listen(LaboratoryExternalProvider, "before_update", _guard_external_provider_update)
event.listen(LaboratoryExternalProvider, "before_delete", _block_external_provider_delete)
