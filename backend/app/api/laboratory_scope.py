"""Independent laboratory technical scope and capability register."""
from datetime import datetime, timezone
import math
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import ControlledDocument, DocumentVersion
from app.models.identity import User
from app.models.laboratory_scope import LaboratoryTechnicalScope
from app.models.optocoupler import LaboratoryOptocouplerTestRecord
from app.models.semiconductor import ICProduct

router = APIRouter(prefix="/api/laboratory", tags=["independent laboratory technical scope"])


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

def _locked_technical_scope_revisions_query(scope_code: str):
    return select(LaboratoryTechnicalScope).where(LaboratoryTechnicalScope.scope_code == scope_code).order_by(LaboratoryTechnicalScope.id).with_for_update()

def _locked_scope_method_query(document_id: int):
    return select(ControlledDocument).where(ControlledDocument.id == document_id).with_for_update()

def _active_scope_coverage_query():
    """Only current active controlled-method revisions may support scope coverage."""
    return (
        select(LaboratoryTechnicalScope)
        .distinct()
        .join(ControlledDocument, ControlledDocument.id == LaboratoryTechnicalScope.method_document_id)
        .join(
            DocumentVersion,
            (DocumentVersion.document_id == LaboratoryTechnicalScope.method_document_id)
            & (DocumentVersion.version == LaboratoryTechnicalScope.method_version),
        )
        .where(
            LaboratoryTechnicalScope.status == "active",
            ControlledDocument.status == "active",
            ControlledDocument.current_version == LaboratoryTechnicalScope.method_version,
            DocumentVersion.status == "approved",
        )
        .order_by(LaboratoryTechnicalScope.scope_code, LaboratoryTechnicalScope.revision.desc())
    )


def _locked_scope_method_version_query(document_id: int, version: str):
    return select(DocumentVersion).where(
        DocumentVersion.document_id == document_id,
        DocumentVersion.version == version,
    ).with_for_update()


def _technical_scope_covers_observation(*, scope, product_family: str, test_stage: str, parameter_code: str, method_document_id: int, method_version: str, unit: str, measured_value: float) -> bool:
    """Exact approved-scope match; limits are inclusive and absent bounds are open-ended."""
    if scope.status != "active" or not math.isfinite(measured_value):
        return False
    if scope.product_family.strip().casefold() != product_family.strip().casefold():
        return False
    if scope.test_stage != test_stage or scope.parameter_code.strip().upper() != parameter_code.strip().upper():
        return False
    if scope.method_document_id != method_document_id or scope.method_version != method_version:
        return False
    if scope.unit.strip().casefold() != unit.strip().casefold():
        return False
    if scope.range_min is not None and measured_value < scope.range_min:
        return False
    if scope.range_max is not None and measured_value > scope.range_max:
        return False
    return True


class TechnicalScopeCreate(BaseModel):
    scope_code: str = Field(min_length=1, max_length=80)
    revision: int = Field(default=1, ge=1)
    product_family: str = Field(min_length=1, max_length=120)
    test_stage: str = Field(min_length=1, max_length=60)
    test_item: str = Field(min_length=1, max_length=160)
    parameter_code: str = Field(min_length=1, max_length=80)
    method_document_id: int = Field(gt=0)
    method_version: str = Field(min_length=1, max_length=40)
    range_min: float | None = None
    range_max: float | None = None
    unit: str = Field(min_length=1, max_length=40)
    facility: str = Field(min_length=1, max_length=200)
    measurement_uncertainty: str | None = Field(default=None, max_length=2000)
    decision_rule: str = Field(min_length=1, max_length=2000)
    change_reason: str = Field(min_length=5, max_length=2000)

    @field_validator("scope_code", "product_family", "test_stage", "test_item", "parameter_code", "method_version", "unit", "facility", "measurement_uncertainty", "decision_rule", "change_reason", mode="before")
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("revision", "method_document_id", mode="before")
    @classmethod
    def reject_boolean_identifiers(cls, value):
        if isinstance(value, bool):
            raise ValueError("revision and method_document_id must be integer values, not booleans")
        return value

    @field_validator("range_min", "range_max", mode="before")
    @classmethod
    def validate_finite_range_bound(cls, value):
        if value is None:
            return value
        if isinstance(value, bool):
            raise ValueError("range bounds must be finite numbers, not booleans")
        try:
            numeric_value = float(value)
        except (TypeError, ValueError):
            return value
        if not math.isfinite(numeric_value):
            raise ValueError("range bounds must be finite numbers")
        return value

    @model_validator(mode="after")
    def validate_range(self):
        if self.range_min is None and self.range_max is None:
            raise ValueError("at least one technical range boundary is required")
        if self.range_min is not None and self.range_max is not None and self.range_min > self.range_max:
            raise ValueError("range_min cannot exceed range_max")
        if self.test_stage not in {"final", "reliability", "fa", "electrical", "package", "other"}:
            raise ValueError("test_stage must be a supported laboratory test category")
        for name in ("scope_code", "product_family", "test_stage", "test_item", "parameter_code", "method_version", "unit", "facility", "decision_rule", "change_reason"):
            if not getattr(self, name):
                raise ValueError(f"{name} cannot be blank")
        return self

class TechnicalScopeView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    scope_code: str
    revision: int
    product_family: str
    test_stage: str
    test_item: str
    parameter_code: str
    method_document_id: int
    method_version: str
    range_min: float | None
    range_max: float | None
    unit: str
    facility: str
    measurement_uncertainty: str | None
    decision_rule: str
    status: str
    change_reason: str
    created_by: int
    approved_by: int | None
    approved_at: datetime | None
    created_at: datetime

def _validate_scope_revision_sequence(*, revision: int, previously_approved_revisions: list[int]) -> None:
    """Prevent an older draft from replacing a newer approved technical scope revision."""
    latest_approved_revision = max(previously_approved_revisions, default=0)
    if revision <= latest_approved_revision:
        raise HTTPException(
            409,
            f"Technical scope revision must be newer than the latest approved revision ({latest_approved_revision})",
        )


def _validate_scope_approval(*, status: str, created_by: int, actor_id: int) -> None:
    if status != "draft":
        raise HTTPException(409, "Only draft technical scopes can be approved")
    if created_by == actor_id:
        raise HTTPException(403, "Technical scope author cannot approve their own scope")

@router.post("/technical-scopes", response_model=TechnicalScopeView, status_code=201)
async def create_technical_scope(payload: TechnicalScopeCreate, actor: Annotated[User, Depends(require_permission("laboratory.scope.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.scalar(select(LaboratoryTechnicalScope.id).where(LaboratoryTechnicalScope.scope_code == payload.scope_code, LaboratoryTechnicalScope.revision == payload.revision)):
        raise HTTPException(409, "Technical scope code and revision already exist")
    method = await db.scalar(_locked_scope_method_query(payload.method_document_id))
    if method is None or method.status != "active" or method.current_version != payload.method_version:
        raise HTTPException(409, "Technical scope must reference the exact current active controlled method version")
    method_version = await db.scalar(_locked_scope_method_version_query(method.id, payload.method_version))
    if method_version is None or method_version.status != "approved":
        raise HTTPException(409, "Technical scope must reference an approved controlled method version")
    item = LaboratoryTechnicalScope(**payload.model_dump(), created_by=actor.id, status="draft")
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Technical scope code and revision already exist") from exc
    await write_audit(db, actor_user_id=actor.id, action="laboratory.technical_scope.create", entity_type="laboratory_technical_scope", entity_id=str(item.id), details={"scope_code": item.scope_code, "revision": item.revision, "method_version": item.method_version})
    await db.commit()
    await db.refresh(item)
    return item

@router.get("/technical-scopes", response_model=list[TechnicalScopeView])
async def list_technical_scopes(_: Annotated[User, Depends(require_permission("laboratory.scope.read"))], db: Annotated[AsyncSession, Depends(get_db)], status_filter: str | None = None, product_family: str | None = None):
    query = select(LaboratoryTechnicalScope).order_by(LaboratoryTechnicalScope.scope_code, LaboratoryTechnicalScope.revision.desc(), LaboratoryTechnicalScope.id.desc())
    if status_filter:
        if status_filter not in {"draft", "active", "superseded"}:
            raise HTTPException(422, "Invalid technical scope status")
        query = query.where(LaboratoryTechnicalScope.status == status_filter)
    if product_family:
        query = query.where(LaboratoryTechnicalScope.product_family == product_family.strip())
    return await _load_complete_register_rows(db, query)

@router.post("/technical-scopes/{scope_id}/approve", response_model=TechnicalScopeView)
async def approve_technical_scope(scope_id: int, actor: Annotated[User, Depends(require_permission("laboratory.scope.approve"))], db: Annotated[AsyncSession, Depends(get_db)]):
    candidate = await db.get(LaboratoryTechnicalScope, scope_id)
    if candidate is None:
        raise HTTPException(404, "Technical scope not found")
    revisions = list((await db.scalars(_locked_technical_scope_revisions_query(candidate.scope_code))).all())
    item = next((row for row in revisions if row.id == scope_id), None)
    if item is None:
        raise HTTPException(404, "Technical scope not found")
    _validate_scope_approval(status=item.status, created_by=item.created_by, actor_id=actor.id)
    _validate_scope_revision_sequence(
        revision=item.revision,
        previously_approved_revisions=[row.revision for row in revisions if row.status in {"active", "superseded"}],
    )
    method = await db.scalar(_locked_scope_method_query(item.method_document_id))
    if method is None or method.status != "active" or method.current_version != item.method_version:
        raise HTTPException(409, "The referenced controlled method is no longer the current active version")
    method_version = await db.scalar(_locked_scope_method_version_query(method.id, item.method_version))
    if method_version is None or method_version.status != "approved":
        raise HTTPException(409, "The referenced controlled method version is no longer approved")
    active = [row for row in revisions if row.status == "active"]
    now = datetime.now(timezone.utc)
    for previous in active:
        previous.status = "superseded"
    item.status = "active"
    item.approved_by = actor.id
    item.approved_at = now
    await write_audit(db, actor_user_id=actor.id, action="laboratory.technical_scope.approve", entity_type="laboratory_technical_scope", entity_id=str(item.id), details={"scope_code": item.scope_code, "revision": item.revision, "superseded_ids": [old.id for old in active]})
    await db.commit()
    await db.refresh(item)
    return item

@router.get("/technical-scopes/coverage/{test_record_id}")
async def check_optocoupler_record_scope_coverage(
    test_record_id: int,
    test_stage: str,
    _: Annotated[User, Depends(require_permission("laboratory.scope.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Check an existing customer-sample result against the currently approved internal capability register."""
    if test_stage not in {"final", "reliability", "fa", "electrical", "package", "other"}:
        raise HTTPException(422, "Unsupported laboratory test category")
    record = await db.get(LaboratoryOptocouplerTestRecord, test_record_id)
    if record is None:
        raise HTTPException(404, "Optocoupler laboratory test record not found")
    product = await db.get(ICProduct, record.product_id)
    if product is None:
        raise HTTPException(409, "The product linked to this test record no longer exists")
    scopes = list((await db.scalars(_active_scope_coverage_query())).all())
    matches = [
        scope for scope in scopes
        if _technical_scope_covers_observation(
            scope=scope,
            product_family=product.device_family,
            test_stage=test_stage,
            parameter_code=record.parameter_code,
            method_document_id=record.method_document_id,
            method_version=record.method_version,
            unit=record.unit,
            measured_value=record.measured_value,
        )
    ]
    return {
        "test_record_id": record.id,
        "covered": bool(matches),
        "assessment": "covered_by_active_internal_scope" if matches else "not_covered_by_active_internal_scope",
        "accreditation_claim": False,
        "message": (
            "The result matches an active internal technical-scope entry; this check does not establish CNAS or other accreditation."
            if matches else
            "No active internal technical-scope entry exactly covers this result. This is a scope traceability finding, not a prohibition on non-accredited laboratory work."
        ),
        "matched_scopes": [
            {"scope_id": scope.id, "scope_code": scope.scope_code, "revision": scope.revision,
             "test_item": scope.test_item, "facility": scope.facility,
             "measurement_uncertainty": scope.measurement_uncertainty,
             "decision_rule": scope.decision_rule}
            for scope in matches
        ],
    }

