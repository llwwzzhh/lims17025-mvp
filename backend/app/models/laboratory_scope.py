"""Controlled technical capability scope for an independent testing laboratory."""
from datetime import datetime, timezone
from sqlalchemy import DateTime, Float, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base

def utcnow() -> datetime:
    return datetime.now(timezone.utc)

class LaboratoryTechnicalScope(Base):
    """Versioned internal register of test capabilities; not an accreditation claim."""
    __tablename__ = "laboratory_technical_scopes"
    __table_args__ = (UniqueConstraint("scope_code", "revision", name="uq_laboratory_scope_code_revision"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scope_code: Mapped[str] = mapped_column(String(80), index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    product_family: Mapped[str] = mapped_column(String(120), index=True)
    test_stage: Mapped[str] = mapped_column(String(60), index=True)
    test_item: Mapped[str] = mapped_column(String(160))
    parameter_code: Mapped[str] = mapped_column(String(80), index=True)
    method_document_id: Mapped[int] = mapped_column(ForeignKey("controlled_documents.id"))
    method_version: Mapped[str] = mapped_column(String(40))
    range_min: Mapped[float | None] = mapped_column(Float)
    range_max: Mapped[float | None] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(40))
    facility: Mapped[str] = mapped_column(String(200))
    measurement_uncertainty: Mapped[str | None] = mapped_column(Text)
    decision_rule: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    change_reason: Mapped[str] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


from sqlalchemy import event


def _scope_positive_id(value, field_name):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")


def _scope_aware_timestamp(value, field_name):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


def _validate_technical_scope_insert(target):
    for field_name in ("revision", "method_document_id", "created_by"):
        _scope_positive_id(getattr(target, field_name, None), field_name)
    for field_name in ("scope_code", "product_family", "test_stage", "test_item", "parameter_code", "method_version", "unit", "facility", "decision_rule", "change_reason"):
        value = getattr(target, field_name, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} cannot be blank")
    if target.test_stage not in {"final", "reliability", "fa", "electrical", "package", "other"}:
        raise ValueError("Unsupported technical scope test stage")
    if target.status != "draft":
        raise ValueError("Technical scope must start in draft status")
    if target.approved_by is not None or target.approved_at is not None:
        raise ValueError("New technical scope cannot contain approval provenance")
    for field_name in ("range_min", "range_max"):
        value = getattr(target, field_name, None)
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float)) or not __import__("math").isfinite(value)):
            raise ValueError(f"{field_name} must be a finite number")
    if target.range_min is None and target.range_max is None:
        raise ValueError("At least one technical range boundary is required")
    if target.range_min is not None and target.range_max is not None and target.range_min > target.range_max:
        raise ValueError("range_min cannot exceed range_max")
    target.created_at = target.created_at or utcnow()
    _scope_aware_timestamp(target.created_at, "created_at")


def _validate_technical_scope_update(mapper, connection, target):
    from sqlalchemy import inspect
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    status_history = state.attrs.status.history
    if status_history.deleted == ["draft"] and status_history.added == ["active"]:
        if not changed.issubset({"status", "approved_by", "approved_at"}):
            raise ValueError("Approved technical scope definitions are immutable; create a new revision")
        _scope_positive_id(target.approved_by, "approved_by")
        _scope_aware_timestamp(target.approved_at, "approved_at")
        if target.approved_by == target.created_by:
            raise ValueError("Technical scope author cannot approve their own scope")
        return
    if status_history.deleted == ["active"] and status_history.added == ["superseded"]:
        if changed != {"status"}:
            raise ValueError("Superseding a technical scope cannot alter its approved provenance or definition")
        if target.approved_by is None or target.approved_at is None:
            raise ValueError("Only an approved technical scope can be superseded")
        return
    raise ValueError("Technical scope permits only draft-to-active approval and active-to-superseded transitions")


def _block_technical_scope_delete(mapper, connection, target):
    raise ValueError("Technical scope history cannot be deleted; create a new controlled revision")


event.listen(LaboratoryTechnicalScope, "before_insert", lambda mapper, connection, target: _validate_technical_scope_insert(target))
event.listen(LaboratoryTechnicalScope, "before_update", _validate_technical_scope_update)
event.listen(LaboratoryTechnicalScope, "before_delete", _block_technical_scope_delete)
