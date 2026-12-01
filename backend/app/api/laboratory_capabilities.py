"""Controlled testing capability scope for an independent laboratory."""
from datetime import datetime, timezone
import math
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import ControlledDocument, DocumentVersion
from app.models.identity import User
from app.models.laboratory_capability import LaboratoryTestCapability

router = APIRouter(prefix="/api/laboratory", tags=["independent laboratory capability"])


class CapabilityCreate(BaseModel):
    capability_code: str = Field(min_length=1, max_length=80)
    test_item_code: str = Field(min_length=1, max_length=80)
    test_item_name: str = Field(min_length=1, max_length=200)
    product_family: str = Field(min_length=1, max_length=120)
    package_type: str | None = Field(default=None, max_length=120)
    method_document_id: int = Field(gt=0)
    method_version: str = Field(min_length=1, max_length=40)
    range_min: float | None = Field(default=None, allow_inf_nan=False)
    range_max: float | None = Field(default=None, allow_inf_nan=False)
    range_unit: str | None = Field(default=None, max_length=40)
    uncertainty_statement: str | None = Field(default=None, max_length=1000)
    test_site: str = Field(min_length=1, max_length=240)
    accreditation_status: str = Field(pattern="^(accredited|non_accredited|pending_extension)$")
    accreditation_body: str | None = Field(default=None, max_length=120)
    accreditation_certificate_no: str | None = Field(default=None, max_length=120)
    accreditation_scope_reference: str | None = Field(default=None, max_length=500)
    evidence_reference: str | None = Field(default=None, max_length=500)
    valid_from: datetime
    valid_until: datetime | None = None

    @field_validator(
        "capability_code", "test_item_code", "test_item_name", "product_family",
        "package_type", "method_version", "range_unit", "uncertainty_statement",
        "test_site", "accreditation_body", "accreditation_certificate_no",
        "accreditation_scope_reference", "evidence_reference", mode="before",
    )
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_scope(self):
        required = ("capability_code", "test_item_code", "test_item_name", "product_family", "method_version", "test_site")
        if any(not (getattr(self, field) or "").strip() for field in required):
            raise ValueError("Capability identifiers, product family, method version and test site are required")
        if self.range_min is not None and self.range_max is not None and self.range_min > self.range_max:
            raise ValueError("Capability range minimum cannot exceed maximum")
        if self.valid_until is not None and self.valid_until <= self.valid_from:
            raise ValueError("Capability validity end must be later than its start")
        if self.accreditation_status == "accredited":
            if not self.accreditation_certificate_no or not self.accreditation_scope_reference:
                raise ValueError("Accredited scope requires the certificate number and exact scope reference")
        return self


class CapabilityReview(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    review_notes: str = Field(min_length=1, max_length=4000)

    @field_validator("review_notes", mode="before")
    @classmethod
    def trim_notes(cls, value):
        return value.strip() if isinstance(value, str) else value


class CapabilityView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    capability_code: str
    test_item_code: str
    test_item_name: str
    product_family: str
    package_type: str | None
    method_document_id: int
    method_version: str
    range_min: float | None
    range_max: float | None
    range_unit: str | None
    uncertainty_statement: str | None
    test_site: str
    accreditation_status: str
    accreditation_body: str | None
    accreditation_certificate_no: str | None
    accreditation_scope_reference: str | None
    evidence_reference: str | None
    valid_from: datetime
    valid_until: datetime | None
    status: str
    review_notes: str | None
    created_by: int
    approved_by: int | None
    approved_at: datetime | None
    created_at: datetime


def _validate_capability_approval(*, status: str, created_by: int, actor_id: int, valid_until: datetime | None, now: datetime) -> None:
    if status != "draft":
        raise HTTPException(409, "Only draft laboratory capabilities can be reviewed")
    if created_by == actor_id:
        raise HTTPException(403, "The capability author cannot approve their own scope")
    if valid_until is not None and valid_until <= now:
        raise HTTPException(409, "An expired capability cannot be approved")


async def _validate_active_method(db: AsyncSession, document_id: int, version: str) -> None:
    document = await db.get(ControlledDocument, document_id)
    if document is None or document.status != "active":
        raise HTTPException(409, "Capability must reference an active controlled method")
    method_version = await db.scalar(select(DocumentVersion).where(
        DocumentVersion.document_id == document_id,
        DocumentVersion.version == version,
        DocumentVersion.status == "active",
    ))
    if method_version is None:
        raise HTTPException(409, "Capability method version is not an approved active version")


@router.post("/capabilities", response_model=CapabilityView, status_code=201)
async def create_capability(
    payload: CapabilityCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.capabilities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.scalar(select(LaboratoryTestCapability.id).where(LaboratoryTestCapability.capability_code == payload.capability_code)):
        raise HTTPException(409, "Capability code already exists")
    await _validate_active_method(db, payload.method_document_id, payload.method_version)
    item = LaboratoryTestCapability(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.capability.create", entity_type="laboratory_test_capability", entity_id=str(item.id), details={"capability_code": item.capability_code, "test_item_code": item.test_item_code, "accreditation_status": item.accreditation_status})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/capabilities", response_model=list[CapabilityView])
async def list_capabilities(
    _: Annotated[User, Depends(require_permission("laboratory.capabilities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str | None = None,
    product_family: str | None = None,
):
    query = select(LaboratoryTestCapability).order_by(LaboratoryTestCapability.created_at.desc()).limit(500)
    if status_filter:
        if status_filter not in {"draft", "active", "rejected", "suspended"}:
            raise HTTPException(422, "Invalid capability status filter")
        query = query.where(LaboratoryTestCapability.status == status_filter)
    if product_family:
        query = query.where(LaboratoryTestCapability.product_family == product_family.strip())
    return list((await db.scalars(query)).all())


@router.post("/capabilities/{capability_id}/review", response_model=CapabilityView)
async def review_capability(
    capability_id: int,
    payload: CapabilityReview,
    actor: Annotated[User, Depends(require_permission("laboratory.capabilities.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(LaboratoryTestCapability, capability_id)
    if item is None:
        raise HTTPException(404, "Laboratory capability not found")
    _validate_capability_approval(status=item.status, created_by=item.created_by, actor_id=actor.id, valid_until=item.valid_until, now=datetime.now(timezone.utc))
    await _validate_active_method(db, item.method_document_id, item.method_version)
    item.status = "active" if payload.decision == "approved" else "rejected"
    item.review_notes = payload.review_notes
    if payload.decision == "approved":
        item.approved_by = actor.id
        item.approved_at = datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="laboratory.capability.review", entity_type="laboratory_test_capability", entity_id=str(item.id), details={"decision": payload.decision, "capability_code": item.capability_code})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/capabilities/{capability_id}/suspend", response_model=CapabilityView)
async def suspend_capability(
    capability_id: int,
    payload: CapabilityReview,
    actor: Annotated[User, Depends(require_permission("laboratory.capabilities.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(LaboratoryTestCapability, capability_id)
    if item is None:
        raise HTTPException(404, "Laboratory capability not found")
    if item.status != "active":
        raise HTTPException(409, "Only active capabilities can be suspended")
    item.status = "suspended"
    item.review_notes = payload.review_notes
    await write_audit(db, actor_user_id=actor.id, action="laboratory.capability.suspend", entity_type="laboratory_test_capability", entity_id=str(item.id), details={"reason": payload.review_notes})
    await db.commit()
    await db.refresh(item)
    return item
