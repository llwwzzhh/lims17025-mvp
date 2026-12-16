"""Quality objectives and immutable periodic KPI measurements."""
from datetime import datetime, timezone
from typing import Any
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, Float, UniqueConstraint, event
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class QualityObjective(Base):
    __tablename__ = "quality_objectives"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    objective_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(240))
    description: Mapped[str] = mapped_column(Text)
    metric_name: Mapped[str] = mapped_column(String(160))
    unit: Mapped[str] = mapped_column(String(40))
    target_operator: Mapped[str] = mapped_column(String(10))
    target_value: Mapped[float] = mapped_column(Float)
    measurement_frequency: Mapped[str] = mapped_column(String(30))
    data_source: Mapped[str] = mapped_column(String(240))
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    period_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    period_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)



def _validate_quality_objective_measurement_insert(mapper, connection, target):
    if type(target.objective_id) is not int or target.objective_id <= 0:
        raise ValueError("Quality objective measurement objective_id must be a positive integer")
    if type(target.recorded_by) is not int or target.recorded_by <= 0:
        raise ValueError("Quality objective measurement recorder must be a positive integer")
    if not isinstance(target.period_label, str) or not target.period_label.strip():
        raise ValueError("Quality objective measurement period label is required")
    if isinstance(target.measured_value, bool) or not isinstance(target.measured_value, (int, float)) or not isfinite(target.measured_value):
        raise ValueError("Quality objective measured value must be finite numeric data")
    if not _objective_aware(target.measured_at):
        raise ValueError("Quality objective measurement timestamp must be timezone-aware")
    if target.measured_at.astimezone(timezone.utc) > utcnow():
        raise ValueError("Quality objective measurement cannot be future-dated")
    if not isinstance(target.data_reference, str) or not target.data_reference.strip():
        raise ValueError("Quality objective measurement requires a traceable data reference")
    if not isinstance(target.analysis, str) or not target.analysis.strip():
        raise ValueError("Quality objective measurement requires an analysis")
    if not isinstance(target.snapshot, dict):
        raise ValueError("Quality objective measurement snapshot must be an object")
    row = connection.execute(text(
        "SELECT objective_code, metric_name, unit, target_operator, target_value, period_start, period_end, status "
        "FROM quality_objectives WHERE id = :objective_id"
    ), {"objective_id": target.objective_id}).mappings().one_or_none()
    if row is None or row["status"] != "active":
        raise ValueError("Quality objective measurement must reference an existing active objective")
    start, end = row["period_start"], row["period_end"]
    measured_at = target.measured_at
    if start.tzinfo is None:
        start = start.replace(tzinfo=timezone.utc)
    if end.tzinfo is None:
        end = end.replace(tzinfo=timezone.utc)
    if measured_at.astimezone(timezone.utc) < start.astimezone(timezone.utc) or measured_at.astimezone(timezone.utc) > end.astimezone(timezone.utc):
        raise ValueError("Quality objective measurement timestamp must be within the objective period")
    operator, target_value = row["target_operator"], row["target_value"]
    if operator not in {"gte", "lte", "eq"} or isinstance(target_value, bool) or not isinstance(target_value, (int, float)) or not isfinite(target_value):
        raise ValueError("Referenced quality objective has an invalid target definition")
    met = target.measured_value >= target_value if operator == "gte" else target.measured_value <= target_value if operator == "lte" else target.measured_value == target_value
    expected = {
        "objective_code": row["objective_code"], "metric_name": row["metric_name"],
        "unit": row["unit"], "target_operator": operator,
        "target_value": target_value, "target_met": met,
    }
    if target.snapshot != expected:
        raise ValueError("Quality objective measurement snapshot must exactly match the frozen objective definition and result")
    duplicate = connection.execute(text(
        "SELECT id FROM quality_objective_measurements WHERE objective_id = :objective_id AND period_label = :period_label"
    ), {"objective_id": target.objective_id, "period_label": target.period_label}).scalar_one_or_none()
    if duplicate is not None:
        raise ValueError("A measurement for this objective and period already exists")


def _block_quality_objective_measurement_mutation(mapper, connection, target):
    raise ValueError("QualityObjectiveMeasurement is append-only; record a new controlled measurement")


def _block_quality_objective_measurement_delete(mapper, connection, target):
    raise ValueError("QualityObjectiveMeasurement is append-only and cannot be deleted")


class QualityObjectiveMeasurement(Base):
    __tablename__ = "quality_objective_measurements"
    __table_args__ = (
        UniqueConstraint(
            "objective_id", "period_label",
            name="uq_quality_objective_measurement_period",
        ),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    objective_id: Mapped[int] = mapped_column(ForeignKey("quality_objectives.id", ondelete="RESTRICT"), index=True)
    period_label: Mapped[str] = mapped_column(String(80))
    measured_value: Mapped[float] = mapped_column(Float)
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    data_reference: Mapped[str] = mapped_column(String(1000))
    analysis: Mapped[str] = mapped_column(Text)
    corrective_action_required: Mapped[bool] = mapped_column(default=False)
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)


class QualityObjectiveNonconformityLink(Base):
    """Append-only formal link from an out-of-target KPI measurement to an NC."""
    __tablename__ = "quality_objective_nonconformity_links"
    __table_args__ = (
        UniqueConstraint("measurement_id", "nonconformity_id", name="uq_quality_objective_measurement_nc"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    measurement_id: Mapped[int] = mapped_column(
        ForeignKey("quality_objective_measurements.id", ondelete="RESTRICT"), index=True
    )
    nonconformity_id: Mapped[int] = mapped_column(
        ForeignKey("nonconformities.id", ondelete="RESTRICT"), index=True
    )
    linked_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    rationale: Mapped[str] = mapped_column(Text)


def _validate_quality_objective_nc_link_insert(mapper, connection, target):
    for field in ("measurement_id", "nonconformity_id", "linked_by"):
        value = getattr(target, field)
        if type(value) is not int or value <= 0:
            raise ValueError(f"Quality objective NC link {field} must be a positive integer")
    if not isinstance(target.rationale, str) or len(target.rationale.strip()) < 20:
        raise ValueError("Quality objective NC link requires a substantive rationale")
    if target.linked_at is None:
        target.linked_at = utcnow()
    if not _objective_aware(target.linked_at) or target.linked_at > utcnow():
        raise ValueError("Quality objective NC link timestamp must be timezone-aware and non-future")


def _block_quality_objective_nc_link_mutation(mapper, connection, target):
    raise ValueError("Quality objective NC links are append-only and cannot be changed")


event.listen(QualityObjectiveNonconformityLink, "before_insert", _validate_quality_objective_nc_link_insert)
event.listen(QualityObjectiveNonconformityLink, "before_update", _block_quality_objective_nc_link_mutation)
event.listen(QualityObjectiveNonconformityLink, "before_delete", _block_quality_objective_nc_link_mutation)


from sqlalchemy import event

event.listen(QualityObjectiveMeasurement, "before_insert", _validate_quality_objective_measurement_insert)
event.listen(QualityObjectiveMeasurement, "before_update", _block_quality_objective_measurement_mutation)
event.listen(QualityObjectiveMeasurement, "before_delete", _block_quality_objective_measurement_delete)

from math import isfinite
from sqlalchemy import event, text


def _objective_valid_id(value):
    return type(value) is int and value > 0


def _objective_aware(value):
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _validate_quality_objective_insert(mapper, connection, target):
    if target.status is None:
        target.status = "draft"
    if target.status != "draft":
        raise ValueError("New quality objectives must start in draft status")
    if target.approved_by is not None or target.approved_at is not None:
        raise ValueError("Draft quality objectives cannot carry approval provenance")
    if not _objective_valid_id(target.owner_id) or not _objective_valid_id(target.created_by):
        raise ValueError("Quality objective owner and creator must be positive integer identifiers")
    if isinstance(target.target_value, bool) or not isinstance(target.target_value, (int, float)) or not isfinite(target.target_value):
        raise ValueError("Quality objective target must be a finite numeric value")
    if target.target_operator not in {"gte", "lte", "eq"}:
        raise ValueError("Unsupported quality objective target operator")
    if target.measurement_frequency not in {"weekly", "monthly", "quarterly", "annually"}:
        raise ValueError("Unsupported quality objective measurement frequency")
    required = ("objective_code", "title", "description", "metric_name", "unit", "data_source")
    if any(not isinstance(getattr(target, field), str) or not getattr(target, field).strip() for field in required):
        raise ValueError("Quality objective identity and measurement definition fields are required")
    if not _objective_aware(target.period_start) or not _objective_aware(target.period_end):
        raise ValueError("Quality objective period timestamps must be timezone-aware")
    if target.period_end <= target.period_start:
        raise ValueError("Quality objective period end must be after period start")
    if target.created_at is None:
        target.created_at = utcnow()
    if not _objective_aware(target.created_at):
        raise ValueError("Quality objective creation timestamp must be timezone-aware")


def _guard_quality_objective_update(mapper, connection, target):
    from sqlalchemy import inspect
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    approval_fields = {"status", "approved_by", "approved_at"}
    if changed != approval_fields:
        raise ValueError("Quality objective definitions are immutable; create a new controlled objective revision")
    history = state.attrs.status.history
    previous_status = history.deleted[0] if len(history.deleted) == 1 else None
    if previous_status == "draft" and target.status == "active":
        if not _objective_valid_id(target.approved_by) or target.approved_by == target.created_by:
            raise ValueError("Quality objective approval requires an independent positive user identifier")
        if not _objective_aware(target.approved_at) or target.approved_at > utcnow():
            raise ValueError("Quality objective approval timestamp must be timezone-aware and non-future")
        return
    allowed_transitions = {
        ("active", "paused"),
        ("active", "closed"),
        ("paused", "closed"),
    }
    if (previous_status, target.status) not in allowed_transitions:
        raise ValueError("Quality objective permits approval, controlled pause, or controlled closure only")
    if target.approved_by is None or target.approved_at is None:
        raise ValueError("Only an independently approved quality objective can be paused or closed")


def _block_quality_objective_mutation(mapper, connection, target):
    raise ValueError("Quality objective definitions are immutable; create a new controlled objective revision")


event.listen(QualityObjective, "before_insert", _validate_quality_objective_insert)
event.listen(QualityObjective, "before_update", _guard_quality_objective_update)
event.listen(QualityObjective, "before_delete", _block_quality_objective_mutation)

