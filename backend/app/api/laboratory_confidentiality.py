"""Confidentiality commitment and disclosure authorization workflow."""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.laboratory_governance import LaboratoryConfidentialityRecord


router = APIRouter(prefix="/api/laboratory", tags=["independent laboratory governance"])

async def _load_complete_confidentiality_rows(db: AsyncSession, query, batch_size: int = 500):
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)



def _locked_confidentiality_record_query(record_id: int):
    return select(LaboratoryConfidentialityRecord).where(LaboratoryConfidentialityRecord.id == record_id).with_for_update()


class ConfidentialityRecordCreate(BaseModel):
    record_code: str = Field(min_length=1, max_length=80)
    record_type: str = Field(pattern="^(personnel_undertaking|customer_confidentiality_agreement|authorized_disclosure)$")
    subject_name: str = Field(min_length=1, max_length=240)
    subject_reference: str | None = Field(default=None, max_length=160)
    information_scope: str = Field(min_length=1, max_length=4000)
    purpose_or_legal_basis: str | None = Field(default=None, max_length=4000)
    evidence_reference: str = Field(min_length=1, max_length=500)
    effective_at: datetime
    expires_at: datetime | None = None

    @field_validator("record_code", "subject_name", "subject_reference", "information_scope", "purpose_or_legal_basis", "evidence_reference", mode="before")
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("effective_at", "expires_at")
    @classmethod
    def require_timezone_aware_timestamps(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Confidentiality record timestamps must include a timezone")
        return value

    @model_validator(mode="after")
    def validate_record(self):
        for field in ("record_code", "subject_name", "information_scope", "evidence_reference"):
            if not getattr(self, field):
                raise ValueError(f"{field} cannot be blank")
        if self.expires_at is not None and self.expires_at.astimezone(timezone.utc) <= self.effective_at.astimezone(timezone.utc):
            raise ValueError("expires_at must be later than effective_at")
        if self.record_type == "authorized_disclosure" and not (self.purpose_or_legal_basis or "").strip():
            raise ValueError("Authorized disclosure requires a documented purpose or legal basis")
        return self


class ConfidentialityReview(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    review_notes: str = Field(min_length=1, max_length=4000)

    @field_validator("review_notes", mode="before")
    @classmethod
    def trim_notes(cls, value):
        return value.strip() if isinstance(value, str) else value


class ConfidentialityRecordView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    record_code: str
    record_type: str
    subject_name: str
    subject_reference: str | None
    information_scope: str
    purpose_or_legal_basis: str | None
    evidence_reference: str
    effective_at: datetime
    expires_at: datetime | None
    status: str
    created_by: int
    approved_by: int | None
    approved_at: datetime | None
    review_notes: str | None
    created_at: datetime


def _validate_confidentiality_approval(*, status: str, created_by: int, actor_id: int) -> None:
    if status != "draft":
        raise HTTPException(409, "Only draft confidentiality records can be reviewed")
    if created_by == actor_id:
        raise HTTPException(403, "The record creator cannot approve their own confidentiality record")


def _validate_confidentiality_review_period(*, decision: str, effective_at: datetime, expires_at: datetime | None, now: datetime) -> None:
    """Require unambiguous timestamps and prevent approval of expired records."""
    timestamps = (effective_at, now) + ((expires_at,) if expires_at is not None else ())
    if any(value.tzinfo is None or value.utcoffset() is None for value in timestamps):
        raise HTTPException(422, "Confidentiality record timestamps must include a timezone")
    if expires_at is not None and expires_at.astimezone(timezone.utc) <= effective_at.astimezone(timezone.utc):
        raise HTTPException(422, "expires_at must be later than effective_at")
    if decision == "approved" and expires_at is not None:
        if expires_at.astimezone(timezone.utc) <= now.astimezone(timezone.utc):
            raise HTTPException(409, "An expired confidentiality record cannot be approved; create a current record")


@router.post("/confidentiality-records", response_model=ConfidentialityRecordView, status_code=201)
async def create_confidentiality_record(
    payload: ConfidentialityRecordCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.confidentiality.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.scalar(select(LaboratoryConfidentialityRecord.id).where(LaboratoryConfidentialityRecord.record_code == payload.record_code)):
        raise HTTPException(409, "Confidentiality record code already exists")
    item = LaboratoryConfidentialityRecord(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.confidentiality_record.create", entity_type="laboratory_confidentiality_record", entity_id=str(item.id), details={"record_code": item.record_code, "record_type": item.record_type})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/confidentiality-records", response_model=list[ConfidentialityRecordView])
async def list_confidentiality_records(
    _: Annotated[User, Depends(require_permission("laboratory.confidentiality.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str | None = None,
):
    query = select(LaboratoryConfidentialityRecord).order_by(LaboratoryConfidentialityRecord.created_at.desc(), LaboratoryConfidentialityRecord.id.desc())
    if status_filter:
        if status_filter not in {"draft", "approved", "rejected", "expired"}:
            raise HTTPException(422, "Invalid confidentiality record status")
        query = query.where(LaboratoryConfidentialityRecord.status == status_filter)
    return await _load_complete_confidentiality_rows(db, query)


def _confidentiality_records_base_query(status_filter: str | None = None):
    query = select(LaboratoryConfidentialityRecord)
    if status_filter:
        if status_filter not in {"draft", "approved", "rejected", "expired"}:
            raise HTTPException(422, "Invalid confidentiality record status")
        query = query.where(LaboratoryConfidentialityRecord.status == status_filter)
    return query


@router.get("/confidentiality-records/paged")
async def list_confidentiality_records_paged(
    _: Annotated[User, Depends(require_permission("laboratory.confidentiality.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str | None = None,
    limit: int = 100,
    offset: int = 0,
):
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
    query = _confidentiality_records_base_query(status_filter)
    total = await db.scalar(
        select(func.count()).select_from(query.order_by(None).subquery())
    )
    items = (await db.scalars(
        query.order_by(
            LaboratoryConfidentialityRecord.created_at.desc(),
            LaboratoryConfidentialityRecord.id.desc(),
        ).limit(limit).offset(offset)
    )).all()
    return {
        "items": items,
        "total": int(total or 0),
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < int(total or 0),
    }


@router.post("/confidentiality-records/{record_id}/review", response_model=ConfidentialityRecordView)
async def review_confidentiality_record(
    record_id: int,
    payload: ConfidentialityReview,
    actor: Annotated[User, Depends(require_permission("laboratory.confidentiality.review"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(_locked_confidentiality_record_query(record_id))
    if item is None:
        raise HTTPException(404, "Confidentiality record not found")
    if not payload.review_notes:
        raise HTTPException(422, "Review notes cannot be blank")
    _validate_confidentiality_approval(status=item.status, created_by=item.created_by, actor_id=actor.id)
    review_at = datetime.now(timezone.utc)
    _validate_confidentiality_review_period(decision=payload.decision, effective_at=item.effective_at, expires_at=item.expires_at, now=review_at)
    item.status = payload.decision
    item.review_notes = payload.review_notes
    if payload.decision == "approved":
        item.approved_by = actor.id
        item.approved_at = review_at
    await write_audit(db, actor_user_id=actor.id, action="laboratory.confidentiality_record.review", entity_type="laboratory_confidentiality_record", entity_id=str(item.id), details={"decision": payload.decision})
    await db.commit()
    await db.refresh(item)
    return item
