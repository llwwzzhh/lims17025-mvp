"""Independent laboratory impartiality risk register."""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.laboratory_governance import LaboratoryImpartialityRisk

router = APIRouter(prefix="/api/laboratory", tags=["independent laboratory governance"])


async def _load_complete_register_rows(db: AsyncSession, query, batch_size: int = 500):
    """Read the complete register in bounded database batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)


def _locked_impartiality_risk_query(risk_id: int):
    return select(LaboratoryImpartialityRisk).where(LaboratoryImpartialityRisk.id == risk_id).with_for_update()


def _validate_impartiality_risk_review(*, status: str, created_by: int, actor_id: int, decision: str, inherent_likelihood: int, inherent_impact: int, residual_likelihood: int, residual_impact: int) -> None:
    if status in {"controlled", "accepted"}:
        raise HTTPException(409, "A reviewed risk cannot be overwritten; create a new assessment or review cycle")
    if created_by == actor_id:
        raise HTTPException(403, "The risk assessor cannot independently review their own assessment")
    if decision == "controlled" and residual_likelihood * residual_impact > inherent_likelihood * inherent_impact:
        raise HTTPException(422, "A controlled risk cannot have a higher residual score than its inherent score")


class ImpartialityRiskCreate(BaseModel):
    risk_code: str = Field(min_length=1, max_length=80)
    category: str = Field(min_length=1, max_length=60)
    activity_scope: str = Field(min_length=1, max_length=240)
    risk_source: str = Field(min_length=1, max_length=240)
    risk_description: str = Field(min_length=1, max_length=4000)
    affected_party: str | None = Field(default=None, max_length=240)
    inherent_likelihood: int = Field(ge=1, le=5)
    inherent_impact: int = Field(ge=1, le=5)
    existing_controls: str = Field(min_length=1, max_length=4000)
    proposed_actions: str | None = Field(default=None, max_length=4000)
    owner_user_id: int | None = None

    @field_validator("inherent_likelihood", "inherent_impact", "owner_user_id", mode="before")
    @classmethod
    def reject_boolean_numeric_inputs(cls, value):
        if isinstance(value, bool):
            raise ValueError("risk scores and owner_user_id must not be booleans")
        return value

    @field_validator("risk_code", "category", "activity_scope", "risk_source", "risk_description", "existing_controls", mode="before")
    @classmethod
    def trim_required_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("affected_party", "proposed_actions", mode="before")
    @classmethod
    def normalize_optional_text(cls, value):
        if isinstance(value, str):
            return value.strip() or None
        return value


class ImpartialityRiskReview(BaseModel):
    decision: str = Field(pattern="^(action_required|controlled|accepted)$")
    residual_likelihood: int = Field(ge=1, le=5)
    residual_impact: int = Field(ge=1, le=5)
    review_notes: str = Field(min_length=1, max_length=4000)

    @field_validator("residual_likelihood", "residual_impact", mode="before")
    @classmethod
    def reject_boolean_residual_scores(cls, value):
        if isinstance(value, bool):
            raise ValueError("residual risk scores must not be booleans")
        return value

    @field_validator("review_notes", mode="before")
    @classmethod
    def trim_notes(cls, value):
        return value.strip() if isinstance(value, str) else value


class ImpartialityRiskView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    risk_code: str
    category: str
    activity_scope: str
    risk_source: str
    risk_description: str
    affected_party: str | None
    inherent_likelihood: int
    inherent_impact: int
    existing_controls: str
    proposed_actions: str | None
    residual_likelihood: int | None
    residual_impact: int | None
    status: str
    owner_user_id: int | None
    created_by: int
    reviewed_by: int | None
    review_decision: str | None
    review_notes: str | None
    reviewed_at: datetime | None
    created_at: datetime


@router.post("/impartiality-risks", response_model=ImpartialityRiskView, status_code=201)
async def create_impartiality_risk(
    payload: ImpartialityRiskCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.impartiality.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if not payload.risk_code.strip() or not payload.category.strip() or not payload.activity_scope.strip() or not payload.risk_source.strip() or not payload.risk_description.strip() or not payload.existing_controls.strip():
        raise HTTPException(422, "Required text fields cannot be blank")
    if payload.owner_user_id is not None:
        owner = await db.get(User, payload.owner_user_id, with_for_update=True)
        if owner is None or not owner.is_active:
            raise HTTPException(422, "Risk owner must be an active laboratory user")
    if await db.scalar(select(LaboratoryImpartialityRisk.id).where(LaboratoryImpartialityRisk.risk_code == payload.risk_code)):
        raise HTTPException(409, "Risk code already exists")
    item = LaboratoryImpartialityRisk(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Risk code already exists") from exc
    await write_audit(db, actor_user_id=actor.id, action="laboratory.impartiality_risk.create", entity_type="laboratory_impartiality_risk", entity_id=str(item.id), details={"risk_code": item.risk_code, "category": item.category})
    await db.commit()
    await db.refresh(item)
    return item


def _impartiality_risk_register_query(status_filter: str | None = None):
    query = select(LaboratoryImpartialityRisk)
    if status_filter:
        if status_filter not in {"identified", "action_required", "controlled", "accepted"}:
            raise HTTPException(422, "Invalid risk status filter")
        query = query.where(LaboratoryImpartialityRisk.status == status_filter)
    return query


@router.get("/impartiality-risks", response_model=list[ImpartialityRiskView])
async def list_impartiality_risks(
    _: Annotated[User, Depends(require_permission("laboratory.impartiality.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str | None = None,
):
    query = _impartiality_risk_register_query(status_filter).order_by(LaboratoryImpartialityRisk.created_at.desc(), LaboratoryImpartialityRisk.id.desc())
    return await _load_complete_register_rows(db, query)


@router.get("/impartiality-risks/paged")
async def list_impartiality_risks_paged(
    _: Annotated[User, Depends(require_permission("laboratory.impartiality.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    filtered = _impartiality_risk_register_query(status_filter)
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    query = filtered.order_by(LaboratoryImpartialityRisk.created_at.desc(), LaboratoryImpartialityRisk.id.desc()).offset(offset).limit(limit)
    items = list((await db.scalars(query)).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


@router.post("/impartiality-risks/{risk_id}/review", response_model=ImpartialityRiskView)
async def review_impartiality_risk(
    risk_id: int,
    payload: ImpartialityRiskReview,
    actor: Annotated[User, Depends(require_permission("laboratory.impartiality.review"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(_locked_impartiality_risk_query(risk_id))
    if item is None:
        raise HTTPException(404, "Impartiality risk not found")
    if not payload.review_notes:
        raise HTTPException(422, "Review notes cannot be blank")
    _validate_impartiality_risk_review(
        status=item.status,
        created_by=item.created_by,
        actor_id=actor.id,
        decision=payload.decision,
        inherent_likelihood=item.inherent_likelihood,
        inherent_impact=item.inherent_impact,
        residual_likelihood=payload.residual_likelihood,
        residual_impact=payload.residual_impact,
    )
    item.residual_likelihood = payload.residual_likelihood
    item.residual_impact = payload.residual_impact
    item.review_decision = payload.decision
    item.review_notes = payload.review_notes
    item.reviewed_by = actor.id
    item.reviewed_at = datetime.now(timezone.utc)
    item.status = payload.decision
    await write_audit(db, actor_user_id=actor.id, action="laboratory.impartiality_risk.review", entity_type="laboratory_impartiality_risk", entity_id=str(item.id), details={"decision": payload.decision, "inherent_score": item.inherent_likelihood * item.inherent_impact, "residual_score": payload.residual_likelihood * payload.residual_impact})
    await db.commit()
    await db.refresh(item)
    return item
