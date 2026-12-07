"""Quality objective and KPI tracking endpoints."""
from datetime import datetime, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.quality_objectives import QualityObjective, QualityObjectiveMeasurement
from app.schemas_quality_objectives import QualityObjectiveCreate, QualityObjectiveMeasurementCreate, QualityObjectiveView, QualityObjectiveMeasurementView

router = APIRouter(prefix="/api/quality-objectives", tags=["quality objectives and KPIs"])


def _locked_quality_objective_query(objective_id: int):
    return select(QualityObjective).where(QualityObjective.id == objective_id).with_for_update()


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _target_met(operator: str, target: float, measured: float) -> bool:
    return measured >= target if operator == "gte" else measured <= target if operator == "lte" else measured == target


def _validate_quality_objective_measurement_time(measured_at: datetime, now: datetime) -> None:
    if measured_at.tzinfo is None or measured_at.utcoffset() is None:
        raise HTTPException(422, "Measurement timestamp must include timezone")
    if _as_utc(measured_at) > _as_utc(now):
        raise HTTPException(422, "A quality objective measurement cannot be recorded before it occurs")


def _quality_objective_measurement_audit_details(*, objective: QualityObjective, item: QualityObjectiveMeasurement, target_met: bool) -> dict:
    return {
        "objective_id": objective.id,
        "objective_code": objective.objective_code,
        "objective_title": objective.title,
        "metric_name": objective.metric_name,
        "unit": objective.unit,
        "target_operator": objective.target_operator,
        "target_value": objective.target_value,
        "measurement_frequency": objective.measurement_frequency,
        "objective_period_start": _as_utc(objective.period_start).isoformat(),
        "objective_period_end": _as_utc(objective.period_end).isoformat(),
        "measurement_id": item.id,
        "period_label": item.period_label,
        "measured_value": item.measured_value,
        "measured_at": _as_utc(item.measured_at).isoformat(),
        "data_reference": item.data_reference,
        "analysis": item.analysis,
        "target_met": target_met,
        "corrective_action_required": item.corrective_action_required,
        "recorded_by": item.recorded_by,
        "recorded_at": _as_utc(item.recorded_at).isoformat() if item.recorded_at else None,
        "objective_snapshot": dict(item.snapshot or {}),
    }


@router.post("", response_model=QualityObjectiveView, status_code=201)
async def create_objective(payload: QualityObjectiveCreate, actor: Annotated[User, Depends(require_permission("laboratory.quality_objectives.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    owner = await db.get(User, payload.owner_id, with_for_update=True)
    if owner is None or not owner.is_active:
        raise HTTPException(422, "Quality objective owner must be an active user")
    if await db.scalar(select(QualityObjective.id).where(QualityObjective.objective_code == payload.objective_code)):
        raise HTTPException(409, "Quality objective code already exists")
    item = QualityObjective(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Quality objective code already exists") from exc
    await write_audit(db, actor_user_id=actor.id, action="quality.objective.create", entity_type="quality_objective", entity_id=str(item.id), details={"objective_code": item.objective_code, "metric_name": item.metric_name})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("", response_model=list[QualityObjectiveView])
async def list_objectives(_: Annotated[User, Depends(require_permission("laboratory.quality_objectives.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(QualityObjective).order_by(QualityObjective.period_start.desc()).limit(500))).all())


@router.post("/{objective_id}/measurements", response_model=QualityObjectiveMeasurementView, status_code=201)
async def record_measurement(objective_id: int, payload: QualityObjectiveMeasurementCreate, actor: Annotated[User, Depends(require_permission("laboratory.quality_objectives.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    objective = await db.scalar(_locked_quality_objective_query(objective_id))
    if objective is None:
        raise HTTPException(404, "Quality objective not found")
    if objective.status != "active":
        raise HTTPException(409, "Only active quality objectives accept measurements")
    measured_at = payload.measured_at
    _validate_quality_objective_measurement_time(measured_at, datetime.now(timezone.utc))
    if _as_utc(measured_at) < _as_utc(objective.period_start) or _as_utc(measured_at) > _as_utc(objective.period_end):
        raise HTTPException(422, "Measurement timestamp must be within the objective period")
    previous = await db.scalar(select(QualityObjectiveMeasurement.id).where(QualityObjectiveMeasurement.objective_id == objective_id, QualityObjectiveMeasurement.period_label == payload.period_label))
    if previous:
        raise HTTPException(409, "A measurement for this objective and period already exists; corrections require a separate controlled process")
    met = _target_met(objective.target_operator, objective.target_value, payload.measured_value)
    snapshot = {"objective_code": objective.objective_code, "metric_name": objective.metric_name, "unit": objective.unit, "target_operator": objective.target_operator, "target_value": objective.target_value, "target_met": met}
    item = QualityObjectiveMeasurement(objective_id=objective.id, recorded_by=actor.id, snapshot=snapshot, **payload.model_dump())
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="quality.objective.measurement.create", entity_type="quality_objective_measurement", entity_id=str(item.id), details=_quality_objective_measurement_audit_details(objective=objective, item=item, target_met=met))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/{objective_id}/measurements", response_model=list[QualityObjectiveMeasurementView])
async def list_measurements(objective_id: int, _: Annotated[User, Depends(require_permission("laboratory.quality_objectives.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(QualityObjective, objective_id) is None:
        raise HTTPException(404, "Quality objective not found")
    return list((await db.scalars(select(QualityObjectiveMeasurement).where(QualityObjectiveMeasurement.objective_id == objective_id).order_by(QualityObjectiveMeasurement.measured_at.desc()).limit(1000))).all())
