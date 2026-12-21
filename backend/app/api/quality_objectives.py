"""Quality objective and KPI tracking endpoints."""
from datetime import datetime, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.quality import Nonconformity
from app.models.quality_objectives import QualityObjective, QualityObjectiveMeasurement, QualityObjectiveNonconformityLink
from app.schemas_quality_objectives import QualityObjectiveCreate, QualityObjectiveMeasurementCreate, QualityObjectiveView, QualityObjectiveMeasurementView, QualityObjectiveNonconformityLinkCreate, QualityObjectiveLifecycleAction

router = APIRouter(prefix="/api/quality-objectives", tags=["quality objectives and KPIs"])

async def _load_complete_objective_rows(db: AsyncSession, query, batch_size: int = 500):
    """Read complete objective registers and measurement histories in batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)



def _locked_quality_objective_query(objective_id: int):
    return select(QualityObjective).where(QualityObjective.id == objective_id).with_for_update()

def _is_measurement_period_unique_violation(exc: IntegrityError) -> bool:
    """Return true only for the KPI objective/period unique constraint."""
    original = getattr(exc, "orig", None)
    diagnostic = getattr(original, "diag", None)
    return getattr(diagnostic, "constraint_name", None) == "uq_quality_objective_measurement_period"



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
    item = QualityObjective(**payload.model_dump(), status="draft", created_by=actor.id)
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


@router.post("/{objective_id}/approve", response_model=QualityObjectiveView)
async def approve_objective(
    objective_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.quality_objectives.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(QualityObjective).where(QualityObjective.id == objective_id).with_for_update())
    if item is None:
        raise HTTPException(404, "Quality objective not found")
    if item.status != "draft":
        raise HTTPException(409, "Only a draft quality objective can be approved")
    if item.created_by == actor.id:
        raise HTTPException(409, "The quality objective creator cannot approve their own objective")
    item.status = "active"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    await write_audit(
        db, actor_user_id=actor.id, action="quality.objective.approve",
        entity_type="quality_objective", entity_id=str(item.id),
        details={"objective_code": item.objective_code, "created_by": item.created_by,
                 "approved_by": actor.id, "approved_at": item.approved_at.isoformat()},
    )
    await db.commit()
    await db.refresh(item)
    return item


async def _transition_quality_objective(
    objective_id: int,
    *,
    target_status: str,
    allowed_current_statuses: set[str],
    rationale: str,
    actor: User,
    db: AsyncSession,
):
    item = await db.scalar(_locked_quality_objective_query(objective_id))
    if item is None:
        raise HTTPException(404, "Quality objective not found")
    if item.status not in allowed_current_statuses:
        raise HTTPException(
            409,
            f"Quality objective cannot transition from {item.status} to {target_status}",
        )
    if item.approved_by is None or item.approved_at is None:
        raise HTTPException(409, "Only an independently approved quality objective can be paused or closed")
    previous_status = item.status
    item.status = target_status
    await write_audit(
        db,
        actor_user_id=actor.id,
        action=f"quality.objective.{target_status}",
        entity_type="quality_objective",
        entity_id=str(item.id),
        details={
            "objective_code": item.objective_code,
            "previous_status": previous_status,
            "new_status": target_status,
            "approved_by": item.approved_by,
            "rationale": rationale,
        },
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/{objective_id}/pause", response_model=QualityObjectiveView)
async def pause_objective(
    objective_id: int,
    payload: QualityObjectiveLifecycleAction,
    actor: Annotated[User, Depends(require_permission("laboratory.quality_objectives.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await _transition_quality_objective(
        objective_id,
        target_status="paused",
        allowed_current_statuses={"active"},
        rationale=payload.rationale,
        actor=actor,
        db=db,
    )


@router.post("/{objective_id}/close", response_model=QualityObjectiveView)
async def close_objective(
    objective_id: int,
    payload: QualityObjectiveLifecycleAction,
    actor: Annotated[User, Depends(require_permission("laboratory.quality_objectives.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await _transition_quality_objective(
        objective_id,
        target_status="closed",
        allowed_current_statuses={"active", "paused"},
        rationale=payload.rationale,
        actor=actor,
        db=db,
    )


@router.get("", response_model=list[QualityObjectiveView])
async def list_objectives(_: Annotated[User, Depends(require_permission("laboratory.quality_objectives.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return await _load_complete_objective_rows(db, select(QualityObjective).order_by(QualityObjective.period_start.desc(), QualityObjective.id.desc()))


@router.get("/paged")
async def list_objectives_paged(
    _: Annotated[User, Depends(require_permission("laboratory.quality_objectives.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    total = await db.scalar(select(func.count(QualityObjective.id)))
    items = list((await db.scalars(select(QualityObjective).order_by(
        QualityObjective.period_start.desc(), QualityObjective.id.desc()
    ).offset(offset).limit(limit))).all())
    return {"items": items, "total": total or 0, "limit": limit, "offset": offset,
            "has_more": offset + len(items) < (total or 0)}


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
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        if not _is_measurement_period_unique_violation(exc):
            raise
        raise HTTPException(
            409,
            "A measurement for this objective and period already exists; corrections require a separate controlled process",
        ) from exc
    await write_audit(db, actor_user_id=actor.id, action="quality.objective.measurement.create", entity_type="quality_objective_measurement", entity_id=str(item.id), details=_quality_objective_measurement_audit_details(objective=objective, item=item, target_met=met))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/{objective_id}/measurements", response_model=list[QualityObjectiveMeasurementView])
async def list_measurements(objective_id: int, _: Annotated[User, Depends(require_permission("laboratory.quality_objectives.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(QualityObjective, objective_id) is None:
        raise HTTPException(404, "Quality objective not found")
    return await _load_complete_objective_rows(db, select(QualityObjectiveMeasurement).where(QualityObjectiveMeasurement.objective_id == objective_id).order_by(QualityObjectiveMeasurement.measured_at.desc(), QualityObjectiveMeasurement.id.desc()))



@router.get("/{objective_id}/measurements/paged")
async def list_measurements_paged(
    objective_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.quality_objectives.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    if await db.get(QualityObjective, objective_id) is None:
        raise HTTPException(404, "Quality objective not found")
    filters = (QualityObjectiveMeasurement.objective_id == objective_id,)
    total = await db.scalar(select(func.count(QualityObjectiveMeasurement.id)).where(*filters))
    items = list((await db.scalars(select(QualityObjectiveMeasurement).where(*filters).order_by(
        QualityObjectiveMeasurement.measured_at.desc(), QualityObjectiveMeasurement.id.desc()
    ).offset(offset).limit(limit))).all())
    return {"items": items, "total": total or 0, "limit": limit, "offset": offset,
            "has_more": offset + len(items) < (total or 0)}


@router.post("/{objective_id}/measurements/{measurement_id}/nonconformity-links", status_code=201)
async def link_measurement_to_nonconformity(
    objective_id: int,
    measurement_id: int,
    payload: QualityObjectiveNonconformityLinkCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.quality_objectives.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Create an immutable formal link from an exceptional KPI measurement to an NC."""
    objective = await db.scalar(_locked_quality_objective_query(objective_id))
    if objective is None:
        raise HTTPException(404, "Quality objective not found")
    measurement = await db.scalar(
        select(QualityObjectiveMeasurement)
        .where(
            QualityObjectiveMeasurement.id == measurement_id,
            QualityObjectiveMeasurement.objective_id == objective_id,
        )
        .with_for_update()
    )
    if measurement is None:
        raise HTTPException(404, "KPI measurement not found for this objective")
    if (measurement.snapshot or {}).get("target_met") is not False and not measurement.corrective_action_required:
        raise HTTPException(409, "Only a missed-target or corrective-action-required KPI measurement may be linked to an NC")
    nonconformity = await db.get(Nonconformity, payload.nonconformity_id)
    if nonconformity is None:
        raise HTTPException(404, "Nonconformity not found")
    existing = await db.scalar(
        select(QualityObjectiveNonconformityLink.id).where(
            QualityObjectiveNonconformityLink.measurement_id == measurement.id,
            QualityObjectiveNonconformityLink.nonconformity_id == nonconformity.id,
        )
    )
    if existing is not None:
        raise HTTPException(409, "This KPI measurement is already linked to the selected nonconformity")
    link = QualityObjectiveNonconformityLink(
        measurement_id=measurement.id,
        nonconformity_id=nonconformity.id,
        linked_by=actor.id,
        rationale=payload.rationale,
    )
    db.add(link)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "The KPI-to-NC link already exists or failed database validation") from exc
    await write_audit(
        db,
        actor_user_id=actor.id,
        action="quality.objective.measurement.nonconformity_link",
        entity_type="quality_objective_measurement",
        entity_id=str(measurement.id),
        details={
            "objective_id": objective.id,
            "objective_code": objective.objective_code,
            "measurement_id": measurement.id,
            "nonconformity_id": nonconformity.id,
            "nonconformity_code": nonconformity.nc_code,
            "linked_at": _as_utc(link.linked_at).isoformat(),
            "rationale": link.rationale,
        },
    )
    await db.commit()
    await db.refresh(link)
    return {
        "id": link.id,
        "objective_id": objective.id,
        "measurement_id": measurement.id,
        "nonconformity_id": nonconformity.id,
        "nonconformity_code": nonconformity.nc_code,
        "linked_by": link.linked_by,
        "linked_at": link.linked_at,
        "rationale": link.rationale,
        "append_only": True,
    }


@router.get("/{objective_id}/measurements/{measurement_id}/nonconformity-links")
async def list_measurement_nonconformity_links(
    objective_id: int,
    measurement_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.quality_objectives.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    measurement = await db.scalar(
        select(QualityObjectiveMeasurement).where(
            QualityObjectiveMeasurement.id == measurement_id,
            QualityObjectiveMeasurement.objective_id == objective_id,
        )
    )
    if measurement is None:
        raise HTTPException(404, "KPI measurement not found for this objective")
    rows = (await db.execute(
        select(QualityObjectiveNonconformityLink, Nonconformity.nc_code)
        .join(Nonconformity, Nonconformity.id == QualityObjectiveNonconformityLink.nonconformity_id)
        .where(QualityObjectiveNonconformityLink.measurement_id == measurement.id)
        .order_by(QualityObjectiveNonconformityLink.linked_at.asc(), QualityObjectiveNonconformityLink.id.asc())
    )).all()
    return {
        "measurement_id": measurement.id,
        "items": [
            {
                "id": link.id,
                "nonconformity_id": link.nonconformity_id,
                "nonconformity_code": nc_code,
                "linked_by": link.linked_by,
                "linked_at": link.linked_at,
                "rationale": link.rationale,
            }
            for link, nc_code in rows
        ],
        "append_only": True,
    }
