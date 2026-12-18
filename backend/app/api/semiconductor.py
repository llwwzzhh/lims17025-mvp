"""Semiconductor IC product, lot and test execution endpoints."""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from app.models.quality import Nonconformity
from app.models.optocoupler import ICOptocouplerSpecification, ICOptocouplerTestRecord
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.personnel import require_current_authorization
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import ControlledDocument, DocumentVersion, Equipment
from app.models.identity import User
from app.models.semiconductor import ICProduct, ICProductLifecycleEvent, ICLot, ICTestProgram, ICTestRun, ICTestResult
from app.models.semiconductor_quality import ICReliabilityObservation, ICReliabilityStudy
from app.schemas_semiconductor import ICProductCreate, ICLotCreate, ICTestProgramCreate, ICTestRunCreate, ICTestResultCreate

class LotHoldRequest(BaseModel):
    nonconformity_id: int = Field(gt=0)
    reason: str = Field(min_length=5, max_length=2000)

    @field_validator("nonconformity_id", mode="before")
    @classmethod
    def reject_boolean_nonconformity_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("nonconformity_id must be an integer identifier")
        return value

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        if len(value.strip()) < 5:
            raise ValueError("A meaningful hold reason is required")
        return value


class LotQualityReleaseRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        if len(value.strip()) < 5:
            raise ValueError("A meaningful quality release reason is required")
        return value


class LotReleaseRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        if len(value.strip()) < 5:
            raise ValueError("A meaningful release reason is required")
        return value


class ICProductLifecycleRequest(BaseModel):
    lifecycle_status: str = Field(pattern="^(qualification|production|obsolete)$")
    reason: str = Field(min_length=10, max_length=2000)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        if len(value.strip()) < 10:
            raise ValueError("A meaningful product lifecycle change reason is required")
        return value


def _validate_lot_hold_release(*, lot_status: str, hold_nc_id: int | None, nc_status: str | None, nc_closed_by: int | None, actor_id: int, nc_created_by: int) -> None:
    if lot_status != "hold" or hold_nc_id is None:
        raise HTTPException(409, "Lot is not on a controlled quality hold")
    if nc_status != "closed" or nc_closed_by is None:
        raise HTTPException(409, "The linked nonconformity must be formally closed before lot release")
    if nc_created_by == actor_id or nc_closed_by == actor_id:
        raise HTTPException(403, "The nonconformity creator and closer cannot authorize lot release")


def _validate_lot_quality_release(
    *,
    lot_status: str,
    has_test_data: bool,
    untracked_failure_id: int | None,
    open_issue_id: int | None,
    issue_actors: list[tuple[int, int | None]],
    actor_id: int,
) -> None:
    if lot_status == "hold":
        raise HTTPException(409, "A lot on quality hold cannot be released")
    if lot_status != "tested":
        raise HTTPException(409, "Only a completed and tested lot can enter final quality release")
    if not has_test_data:
        raise HTTPException(409, "At least one optocoupler test record is required before quality release")
    if untracked_failure_id is not None:
        raise HTTPException(409, f"Failed measurement #{untracked_failure_id} has no linked quality nonconformity")
    if open_issue_id is not None:
        raise HTTPException(409, f"Open quality nonconformity #{open_issue_id} prevents lot release")
    if any(creator_id == actor_id or closer_id == actor_id for creator_id, closer_id in issue_actors):
        raise HTTPException(403, "Final quality release must be approved by a person independent of every linked issue creator and closer")


router = APIRouter(prefix="/api/ic", tags=["semiconductor IC"])


@router.post("/products", status_code=201)
async def create_product(payload: ICProductCreate, actor: Annotated[User, Depends(require_permission("ic.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = ICProduct(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="ic.product.create", entity_type="ic_product", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/products")
async def list_products(_: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(ICProduct).order_by(ICProduct.id.desc()))).all())


@router.post("/products/{product_id}/lifecycle")
async def change_product_lifecycle(
    product_id: int,
    payload: ICProductLifecycleRequest,
    actor: Annotated[User, Depends(require_permission("ic.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    product = await db.scalar(
        select(ICProduct).where(ICProduct.id == product_id).with_for_update()
    )
    if product is None:
        raise HTTPException(404, "IC product not found")
    allowed = {
        "development": {"qualification", "obsolete"},
        "qualification": {"production", "obsolete"},
        "production": {"obsolete"},
        "obsolete": set(),
    }
    if payload.lifecycle_status not in allowed.get(product.lifecycle_status, set()):
        raise HTTPException(409, "IC product lifecycle transition is not permitted")
    if actor.id == product.created_by:
        raise HTTPException(403, "The IC product creator cannot independently authorize its lifecycle transition")

    previous_status = product.lifecycle_status
    changed_at = datetime.now(timezone.utc)
    reason = payload.reason.strip()
    product.lifecycle_status = payload.lifecycle_status
    product.lifecycle_changed_by = actor.id
    product.lifecycle_changed_at = changed_at
    product.lifecycle_change_reason = reason
    await db.flush()

    db.add(ICProductLifecycleEvent(
        product_id=product.id,
        previous_status=previous_status,
        new_status=payload.lifecycle_status,
        reason=reason,
        actor_user_id=actor.id,
        created_at=changed_at,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="ic.product.lifecycle_change",
        entity_type="ic_product", entity_id=str(product.id),
        details={"previous_status": previous_status, "new_status": payload.lifecycle_status, "reason": reason},
    )
    await db.commit()
    await db.refresh(product)
    return product


@router.get("/products/{product_id}/lifecycle")
async def list_product_lifecycle_events(
    product_id: int,
    _: Annotated[User, Depends(require_permission("ic.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(ICProduct, product_id) is None:
        raise HTTPException(404, "IC product not found")
    return list((await db.scalars(
        select(ICProductLifecycleEvent)
        .where(ICProductLifecycleEvent.product_id == product_id)
        .order_by(ICProductLifecycleEvent.id)
    )).all())


@router.post("/lots", status_code=201)
async def create_lot(payload: ICLotCreate, actor: Annotated[User, Depends(require_permission("ic.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(ICProduct, payload.product_id) is None:
        raise HTTPException(404, "IC product not found")
    item = ICLot(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="ic.lot.create", entity_type="ic_lot", entity_id=str(item.id), details={"lot_number": item.lot_number, "product_id": item.product_id})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/lots")
async def list_lots(_: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(ICLot).order_by(ICLot.id.desc()))).all())


@router.post("/lots/{lot_id}/hold")
async def hold_lot(
    lot_id: int,
    payload: LotHoldRequest,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    lot = await db.scalar(
        select(ICLot).where(ICLot.id == lot_id).with_for_update()
    )
    if lot is None:
        raise HTTPException(404, "IC lot not found")
    if lot.status == "hold":
        raise HTTPException(409, "Lot is already on quality hold")
    if lot.status not in {"received", "in_testing", "tested", "released"}:
        raise HTTPException(409, f"Lot status {lot.status} cannot be put on hold")
    nc = await db.get(Nonconformity, payload.nonconformity_id)
    if nc is None or nc.status == "closed":
        raise HTTPException(422, "An open nonconformity is required to hold this lot")
    belongs_to_lot = False
    if nc.optocoupler_test_record_id is not None:
        test_record = await db.get(ICOptocouplerTestRecord, nc.optocoupler_test_record_id)
        belongs_to_lot = test_record is not None and test_record.lot_id == lot.id
    if nc.reliability_observation_id is not None:
        observation = await db.get(ICReliabilityObservation, nc.reliability_observation_id)
        study = await db.get(ICReliabilityStudy, observation.study_id) if observation else None
        belongs_to_lot = belongs_to_lot or (study is not None and study.lot_id == lot.id)
    if not belongs_to_lot:
        raise HTTPException(422, "The selected nonconformity must be linked to a test or reliability record from this lot")
    lot.hold_previous_status = lot.status
    lot.hold_reason = payload.reason.strip()
    lot.hold_nc_id = nc.id
    lot.held_by = actor.id
    lot.held_at = datetime.now(timezone.utc)
    lot.status = "hold"
    await write_audit(
        db, actor_user_id=actor.id, action="ic.lot.hold",
        entity_type="ic_lot", entity_id=str(lot.id),
        details={"lot_number": lot.lot_number, "nonconformity_id": nc.id, "reason": lot.hold_reason, "previous_status": lot.hold_previous_status},
    )
    await db.commit()
    await db.refresh(lot)
    return lot


@router.post("/lots/{lot_id}/release-hold")
async def release_lot_hold(
    lot_id: int,
    payload: LotReleaseRequest,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    lot = await db.scalar(
        select(ICLot).where(ICLot.id == lot_id).with_for_update()
    )
    if lot is None:
        raise HTTPException(404, "IC lot not found")
    nc = await db.get(Nonconformity, lot.hold_nc_id) if lot.hold_nc_id is not None else None
    _validate_lot_hold_release(
        lot_status=lot.status,
        hold_nc_id=lot.hold_nc_id,
        nc_status=nc.status if nc else None,
        nc_closed_by=nc.closed_by if nc else None,
        actor_id=actor.id,
        nc_created_by=nc.created_by if nc else -1,
    )
    other_open_nc = await db.scalar(
        select(Nonconformity.id)
        .where(
            Nonconformity.status != "closed",
            or_(
                Nonconformity.optocoupler_test_record_id.in_(
                    select(ICOptocouplerTestRecord.id).where(ICOptocouplerTestRecord.lot_id == lot.id)
                ),
                Nonconformity.reliability_observation_id.in_(
                    select(ICReliabilityObservation.id)
                    .join(ICReliabilityStudy, ICReliabilityStudy.id == ICReliabilityObservation.study_id)
                    .where(ICReliabilityStudy.lot_id == lot.id)
                ),
            ),
        )
        .limit(1)
    )
    if other_open_nc is not None:
        raise HTTPException(409, "Other open optocoupler nonconformities remain on this lot")
    previous_status = lot.hold_previous_status
    if previous_status not in {"received", "in_testing", "tested", "released"}:
        raise HTTPException(409, "The lot's pre-hold status is invalid; quality administrator review is required")
    lot.status = previous_status
    lot.release_reason = payload.reason.strip()
    lot.released_by = actor.id
    lot.released_at = datetime.now(timezone.utc)
    await write_audit(
        db, actor_user_id=actor.id, action="ic.lot.release_hold",
        entity_type="ic_lot", entity_id=str(lot.id),
        details={"lot_number": lot.lot_number, "nonconformity_id": nc.id, "reason": lot.release_reason, "restored_status": previous_status},
    )
    await db.commit()
    await db.refresh(lot)
    return lot


@router.post("/lots/{lot_id}/quality-release")
async def quality_release_lot(
    lot_id: int,
    payload: LotQualityReleaseRequest,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    lot = await db.scalar(
        select(ICLot).where(ICLot.id == lot_id).with_for_update()
    )
    if lot is None:
        raise HTTPException(404, "IC lot not found")
    approved_spec = await db.scalar(
        select(ICOptocouplerSpecification)
        .where(
            ICOptocouplerSpecification.product_id == lot.product_id,
            ICOptocouplerSpecification.status == "approved",
        )
        .order_by(ICOptocouplerSpecification.approved_at.desc(), ICOptocouplerSpecification.id.desc())
    )
    if approved_spec is None or not approved_spec.required_test_parameters or approved_spec.required_sample_quantity < 1:
        raise HTTPException(409, "A current approved optocoupler sampling plan is required before final release")
    if approved_spec.required_sample_quantity > lot.quantity:
        raise HTTPException(409, "The approved sample quantity exceeds the lot quantity")
    coverage_rows = (await db.execute(
        select(ICOptocouplerTestRecord.unit_identifier, ICOptocouplerTestRecord.parameter_code)
        .where(
            ICOptocouplerTestRecord.lot_id == lot.id,
            ICOptocouplerTestRecord.specification_revision == approved_spec.specification_revision,
        )
    )).all()
    coverage: dict[str, set[str]] = {}
    for unit_identifier, parameter_code in coverage_rows:
        coverage.setdefault(unit_identifier, set()).add(parameter_code.strip().upper())
    required_parameters = {code.strip().upper() for code in approved_spec.required_test_parameters}
    completed_units = [
        unit for unit, codes in coverage.items()
        if required_parameters.issubset(codes)
    ]
    if len(completed_units) < approved_spec.required_sample_quantity:
        raise HTTPException(
            409,
            f"Approved sampling plan incomplete: {len(completed_units)} complete units; {approved_spec.required_sample_quantity} required",
        )

    has_test_data = await db.scalar(
        select(ICOptocouplerTestRecord.id).where(ICOptocouplerTestRecord.lot_id == lot.id).limit(1)
    )
    untracked_opto_failure = await db.scalar(
        select(ICOptocouplerTestRecord.id)
        .outerjoin(Nonconformity, Nonconformity.optocoupler_test_record_id == ICOptocouplerTestRecord.id)
        .where(
            ICOptocouplerTestRecord.lot_id == lot.id,
            ICOptocouplerTestRecord.verdict == "fail",
            Nonconformity.id.is_(None),
        )
        .limit(1)
    )
    untracked_reliability_failure = await db.scalar(
        select(ICReliabilityObservation.id)
        .join(ICReliabilityStudy, ICReliabilityStudy.id == ICReliabilityObservation.study_id)
        .outerjoin(Nonconformity, Nonconformity.reliability_observation_id == ICReliabilityObservation.id)
        .where(
            ICReliabilityStudy.lot_id == lot.id,
            ICReliabilityObservation.result == "fail",
            Nonconformity.id.is_(None),
        )
        .limit(1)
    )
    untracked_failure = untracked_opto_failure or untracked_reliability_failure
    open_issue = await db.scalar(
        select(Nonconformity.id)
        .where(
            Nonconformity.status != "closed",
            or_(
                Nonconformity.optocoupler_test_record_id.in_(
                    select(ICOptocouplerTestRecord.id).where(ICOptocouplerTestRecord.lot_id == lot.id)
                ),
                Nonconformity.reliability_observation_id.in_(
                    select(ICReliabilityObservation.id)
                    .join(ICReliabilityStudy, ICReliabilityStudy.id == ICReliabilityObservation.study_id)
                    .where(ICReliabilityStudy.lot_id == lot.id)
                ),
            ),
        )
        .limit(1)
    )
    issues = list((await db.scalars(
        select(Nonconformity).where(
            or_(
                Nonconformity.optocoupler_test_record_id.in_(
                    select(ICOptocouplerTestRecord.id).where(ICOptocouplerTestRecord.lot_id == lot.id)
                ),
                Nonconformity.reliability_observation_id.in_(
                    select(ICReliabilityObservation.id)
                    .join(ICReliabilityStudy, ICReliabilityStudy.id == ICReliabilityObservation.study_id)
                    .where(ICReliabilityStudy.lot_id == lot.id)
                ),
            )
        )
    )).all())
    _validate_lot_quality_release(
        lot_status=lot.status,
        has_test_data=has_test_data is not None,
        untracked_failure_id=untracked_failure,
        open_issue_id=open_issue,
        issue_actors=[(issue.created_by, issue.closed_by) for issue in issues],
        actor_id=actor.id,
    )

    lot.status = "released"
    lot.quality_release_reason = payload.reason.strip()
    lot.quality_released_by = actor.id
    lot.quality_released_at = datetime.now(timezone.utc)
    await write_audit(
        db, actor_user_id=actor.id, action="ic.lot.quality_release",
        entity_type="ic_lot", entity_id=str(lot.id),
        details={"lot_number": lot.lot_number, "reason": lot.quality_release_reason, "linked_nonconformity_ids": [issue.id for issue in issues]},
    )
    await db.commit()
    await db.refresh(lot)
    return lot


@router.post("/test-programs", status_code=201)
async def create_test_program(payload: ICTestProgramCreate, actor: Annotated[User, Depends(require_permission("ic.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(ICProduct, payload.product_id) is None:
        raise HTTPException(404, "IC product not found")
    method = await db.scalar(
        select(ControlledDocument)
        .where(ControlledDocument.id == payload.method_document_id)
        .with_for_update()
    )
    if method is None or method.status != "active" or method.current_version != payload.method_version:
        raise HTTPException(409, "Test method must be active and its current version must match the program")
    method_version = await db.scalar(
        select(DocumentVersion)
        .where(
            DocumentVersion.document_id == payload.method_document_id,
            DocumentVersion.version == payload.method_version,
        )
        .with_for_update()
    )
    if (
        method_version is None or method_version.status != "approved"
        or method_version.approved_by is None or method_version.approved_at is None
        or method_version.approved_by == method_version.created_by
    ):
        raise HTTPException(409, "Test program requires an independently approved controlled method version")
    item = ICTestProgram(**payload.model_dump(), created_by=actor.id, status="draft")
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="ic.test_program.create", entity_type="ic_test_program", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/test-programs")
async def list_test_programs(_: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(ICTestProgram).order_by(ICTestProgram.id.desc()))).all())


@router.post("/test-programs/{program_id}/activate")
async def activate_test_program(program_id: int, actor: Annotated[User, Depends(require_permission("ic.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.scalar(
        select(ICTestProgram)
        .where(ICTestProgram.id == program_id)
        .with_for_update()
    )
    if item is None:
        raise HTTPException(404, "Test program not found")
    if item.status != "draft":
        raise HTTPException(409, "Only draft test program revisions can be activated")
    if item.created_by == actor.id:
        raise HTTPException(403, "The test program creator cannot independently activate the same revision")
    method = await db.scalar(
        select(ControlledDocument)
        .where(ControlledDocument.id == item.method_document_id)
        .with_for_update()
    )
    if method is None or method.status != "active" or method.current_version != item.method_version:
        raise HTTPException(409, "The controlled method version is not active")
    method_version = await db.scalar(
        select(DocumentVersion)
        .where(
            DocumentVersion.document_id == item.method_document_id,
            DocumentVersion.version == item.method_version,
        )
        .with_for_update()
    )
    if (
        method_version is None or method_version.status != "approved"
        or method_version.approved_by is None or method_version.approved_at is None
        or method_version.approved_by == method_version.created_by
        or method_version.approved_by == actor.id
    ):
        raise HTTPException(409, "The test program controlled method version lacks independent approval or requires a separate activation authority")
    item.activated_by = actor.id
    item.activated_at = datetime.now(timezone.utc)
    item.status = "active"
    await write_audit(db, actor_user_id=actor.id, action="ic.test_program.activate", entity_type="ic_test_program", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/test-runs", status_code=201)
async def create_test_run(payload: ICTestRunCreate, actor: Annotated[User, Depends(require_permission("ic.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    lot = await db.get(ICLot, payload.lot_id)
    program = await db.get(ICTestProgram, payload.program_id)
    if lot is None or program is None or lot.product_id != program.product_id:
        raise HTTPException(422, "Lot and test program must exist and belong to the same IC product")
    if lot.status not in {"received", "in_testing", "tested"}:
        raise HTTPException(409, "Lot is not eligible for testing; final-released or held lots are locked")
    if program.status != "active":
        raise HTTPException(409, "An active test program is required")
    method = await db.get(ControlledDocument, program.method_document_id)
    if method is None or method.status != "active" or method.current_version != program.method_version:
        raise HTTPException(409, "The controlled method version is no longer current")
    equipment_ids = [payload.tester_equipment_id, payload.handler_or_prober_id, payload.loadboard_or_probecard_id]
    for equipment_id in set(x for x in equipment_ids if x is not None):
        equipment = await db.get(Equipment, equipment_id)
        now = datetime.now(timezone.utc)
        if equipment is None or equipment.status != "available" or equipment.calibration_due_at is None or equipment.calibration_due_at < now or (equipment.maintenance_due_at and equipment.maintenance_due_at < now):
            raise HTTPException(409, f"Equipment {equipment_id} is unavailable, uncalibrated or overdue")
    await require_current_authorization(db, user_id=actor.id, test_type=program.test_stage, method_code=method.document_code)
    item = ICTestRun(**payload.model_dump(), operator_user_id=actor.id, status="planned")
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="ic.test_run.create", entity_type="ic_test_run", entity_id=str(item.id), details={"lot_id": lot.id, "program_id": program.id})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/test-runs/{run_id}/start")
async def start_test_run(run_id: int, actor: Annotated[User, Depends(require_permission("ic.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    # Match result recording/completion: lock the run first, then its parent lot.
    # The lot lock serializes this transition with concurrent quality-hold actions.
    item = await db.scalar(
        select(ICTestRun).where(ICTestRun.id == run_id).with_for_update()
    )
    if item is None:
        raise HTTPException(404, "Test run not found")
    if item.status != "planned":
        raise HTTPException(409, "Only planned test runs can be started")
    program = await db.get(ICTestProgram, item.program_id)
    method = await db.get(ControlledDocument, program.method_document_id) if program else None
    if program is None or program.status != "active" or method is None or method.status != "active" or method.current_version != program.method_version:
        raise HTTPException(409, "Active test program and controlled method version are required")
    lot = await db.scalar(
        select(ICLot).where(ICLot.id == item.lot_id).with_for_update()
    )
    if lot is None or lot.status not in {"received", "in_testing", "tested"}:
        raise HTTPException(409, "Lot is on hold or already quality-released; test run cannot start")
    await require_current_authorization(db, user_id=actor.id, test_type=program.test_stage, method_code=method.document_code)
    for equipment_id in {item.tester_equipment_id, item.handler_or_prober_id, item.loadboard_or_probecard_id} - {None}:
        equipment = await db.get(Equipment, equipment_id)
        now = datetime.now(timezone.utc)
        due = equipment.calibration_due_at if equipment else None
        maintenance = equipment.maintenance_due_at if equipment else None
        if due is not None and due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        if maintenance is not None and maintenance.tzinfo is None:
            maintenance = maintenance.replace(tzinfo=timezone.utc)
        if equipment is None or equipment.status != "available" or due is None or due < now or (maintenance and maintenance < now):
            raise HTTPException(409, f"Equipment {equipment_id} became unavailable, uncalibrated or overdue")
    item.operator_user_id = actor.id
    item.status = "in_progress"
    item.started_at = datetime.now(timezone.utc)
    lot.status = "in_testing"
    await write_audit(db, actor_user_id=actor.id, action="ic.test_run.start", entity_type="ic_test_run", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/test-runs/{run_id}/results", status_code=201)
async def add_test_result(run_id: int, payload: ICTestResultCreate, actor: Annotated[User, Depends(require_permission("ic.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    run = await db.scalar(select(ICTestRun).where(ICTestRun.id == run_id).with_for_update())
    if run is None:
        raise HTTPException(404, "Test run not found")
    if run.status != "in_progress":
        raise HTTPException(409, "Results can only be recorded for an in-progress test run")
    program = await db.get(ICTestProgram, run.program_id)
    method = await db.get(ControlledDocument, program.method_document_id) if program else None
    if program is None or program.status != "active" or method is None or method.status != "active" or method.current_version != program.method_version:
        raise HTTPException(409, "Active test program and current controlled method version are required to record results")
    await require_current_authorization(db, user_id=actor.id, test_type=program.test_stage, method_code=method.document_code)
    run_lot = await db.scalar(select(ICLot).where(ICLot.id == run.lot_id).with_for_update())
    if run_lot is None or run_lot.status not in {"received", "in_testing", "tested"}:
        raise HTTPException(409, "The lot is on hold, released or scrapped; no additional test results can be recorded")
    existing = await db.scalar(select(ICTestResult).where(
        ICTestResult.test_run_id == run.id,
        ICTestResult.unit_identifier == payload.unit_identifier,
    ))
    if existing is not None:
        raise HTTPException(409, "This unit already has a result in the current test run")
    item = ICTestResult(test_run_id=run.id, **payload.model_dump())
    db.add(item)
    run.tested_quantity += 1
    if payload.overall_result == "pass":
        run.pass_quantity += 1
    elif payload.overall_result == "fail":
        run.fail_quantity += 1
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="ic.test_result.record", entity_type="ic_test_result", entity_id=str(item.id), details={"run_id": run.id, "unit_identifier": item.unit_identifier, "result": item.overall_result})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/test-runs/{run_id}/complete")
async def complete_test_run(run_id: int, actor: Annotated[User, Depends(require_permission("ic.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    run = await db.scalar(select(ICTestRun).where(ICTestRun.id == run_id).with_for_update())
    if run is None:
        raise HTTPException(404, "Test run not found")
    if run.status != "in_progress":
        raise HTTPException(409, "Only in-progress test runs can be completed")
    program = await db.get(ICTestProgram, run.program_id)
    method = await db.get(ControlledDocument, program.method_document_id) if program else None
    if program is None or program.status != "active" or method is None or method.status != "active" or method.current_version != program.method_version:
        raise HTTPException(409, "Active test program and current controlled method version are required to complete the run")
    await require_current_authorization(db, user_id=actor.id, test_type=program.test_stage, method_code=method.document_code)
    if run.tested_quantity <= 0:
        raise HTTPException(409, "At least one unit result is required before completion")
    lot = await db.scalar(select(ICLot).where(ICLot.id == run.lot_id).with_for_update())
    if lot is None:
        raise HTTPException(404, "Lot not found")
    if lot.status not in {"received", "in_testing", "tested"}:
        raise HTTPException(409, "The lot is on hold, released or scrapped; resolve its lifecycle state before completing the run")
    run.yield_percent = round(run.pass_quantity * 100.0 / run.tested_quantity, 4)
    run.status = "completed"
    run.completed_at = datetime.now(timezone.utc)
    lot.status = "tested"
    await write_audit(db, actor_user_id=actor.id, action="ic.test_run.complete", entity_type="ic_test_run", entity_id=str(run.id), details={"tested_quantity": run.tested_quantity, "pass_quantity": run.pass_quantity, "fail_quantity": run.fail_quantity, "yield_percent": run.yield_percent})
    await db.commit()
    await db.refresh(run)
    return run


@router.get("/test-runs/{run_id}/results")
async def list_test_results(run_id: int, _: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(ICTestRun, run_id) is None:
        raise HTTPException(404, "Test run not found")
    return list((await db.scalars(select(ICTestResult).where(ICTestResult.test_run_id == run_id).order_by(ICTestResult.id))).all())


@router.get("/test-runs")
async def list_test_runs(_: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(ICTestRun).order_by(ICTestRun.id.desc()))).all())
