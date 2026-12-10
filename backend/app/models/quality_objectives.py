"""Quality objectives and immutable periodic KPI measurements."""
from datetime import datetime, timezone
from typing import Any
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, Float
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
    status: Mapped[str] = mapped_column(String(30), default="active", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)



def _block_quality_objective_measurement_mutation(mapper, connection, target):
    raise ValueError("QualityObjectiveMeasurement is append-only; record a new controlled measurement")


def _block_quality_objective_measurement_delete(mapper, connection, target):
    raise ValueError("QualityObjectiveMeasurement is append-only and cannot be deleted")


class QualityObjectiveMeasurement(Base):
    __tablename__ = "quality_objective_measurements"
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

from sqlalchemy import event

event.listen(QualityObjectiveMeasurement, "before_update", _block_quality_objective_measurement_mutation)
event.listen(QualityObjectiveMeasurement, "before_delete", _block_quality_objective_measurement_delete)

from math import isfinite
from sqlalchemy import event, inspect, text


def _objective_valid_id(value):
    return type(value) is int and value > 0


def _objective_aware(value):
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _validate_quality_objective_insert(mapper, connection, target):
    if target.status is None:
        target.status = "active"
    if target.status != "active":
        raise ValueError("New quality objectives must start active")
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


def _block_quality_objective_mutation(mapper, connection, target):
    raise ValueError("Quality objective definitions are immutable; create a new controlled objective revision")


event.listen(QualityObjective, "before_insert", _validate_quality_objective_insert)
event.listen(QualityObjective, "before_update", _block_quality_objective_mutation)
event.listen(QualityObjective, "before_delete", _block_quality_objective_mutation)

