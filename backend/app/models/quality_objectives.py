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
