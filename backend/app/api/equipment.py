"""Equipment calibration, intermediate verification and maintenance endpoints."""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import Equipment, EquipmentCalibration, EquipmentCheck, EquipmentMaintenance
from app.models.identity import User

router = APIRouter(prefix="/api/equipment", tags=["equipment lifecycle"])


class CalibrationCreate(BaseModel):
    certificate_number: str = Field(min_length=1, max_length=120)
    calibrated_at: datetime
    valid_until: datetime
    result: str = Field(pattern="^(pass|fail|limited)$")
    certificate_reference: str | None = Field(default=None, max_length=500)


class CheckCreate(BaseModel):
    check_type: str = Field(min_length=1, max_length=60)
    checked_at: datetime | None = None
    result: str = Field(pattern="^(pass|fail|conditional)$")
    observations: str = Field(min_length=1)


class MaintenanceCreate(BaseModel):
    maintenance_type: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1)
    performed_at: datetime
    next_due_at: datetime | None = None



class ReturnToServiceRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        if len(value.strip()) < 5:
            raise ValueError("A meaningful return-to-service reason is required")
        return value


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _validate_equipment_return_to_service(
    *,
    status: str,
    calibration_result: str | None,
    calibration_valid_until: datetime | None,
    check_result: str | None,
    calibration_recorder_id: int | None,
    check_performer_id: int | None,
    maintenance_performer_id: int | None,
    actor_id: int,
    now: datetime,
) -> None:
    if status != "out_of_service":
        raise HTTPException(409, "Only equipment formally marked out_of_service can be returned")
    valid_until = _as_utc(calibration_valid_until)
    if calibration_result != "pass" or valid_until is None or valid_until <= _as_utc(now):
        raise HTTPException(409, "A current passing calibration record is required")
    if check_result is not None and check_result != "pass":
        raise HTTPException(409, "The latest intermediate check must pass before return to service")
    if actor_id in {calibration_recorder_id, check_performer_id, maintenance_performer_id}:
        raise HTTPException(403, "Return-to-service approval must be independent of calibration, check and maintenance performers")


@router.post("/{equipment_id}/calibrations", status_code=201)
async def add_calibration(
    equipment_id: int,
    payload: CalibrationCreate,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    equipment = await db.get(Equipment, equipment_id)
    if equipment is None:
        raise HTTPException(404, "Equipment not found")
    if payload.valid_until <= payload.calibrated_at:
        raise HTTPException(422, "Calibration validity must end after calibration date")
    item = EquipmentCalibration(**payload.model_dump(), equipment_id=equipment.id, recorded_by=actor.id)
    db.add(item)
    if payload.result == "pass":
        equipment.calibration_due_at = payload.valid_until
    else:
        equipment.status = "out_of_service"
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="equipment.calibration.record", entity_type="equipment", entity_id=str(equipment.id), details={"calibration_id": item.id, "result": payload.result, "valid_until": payload.valid_until.isoformat()})
    await db.commit()
    await db.refresh(item)
    return item



@router.post("/{equipment_id}/return-to-service")
async def return_equipment_to_service(
    equipment_id: int,
    payload: ReturnToServiceRequest,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    equipment = await db.get(Equipment, equipment_id)
    if equipment is None:
        raise HTTPException(404, "Equipment not found")
    calibration = await db.scalar(
        select(EquipmentCalibration)
        .where(EquipmentCalibration.equipment_id == equipment_id)
        .order_by(EquipmentCalibration.calibrated_at.desc(), EquipmentCalibration.id.desc())
        .limit(1)
    )
    check = await db.scalar(
        select(EquipmentCheck)
        .where(EquipmentCheck.equipment_id == equipment_id)
        .order_by(EquipmentCheck.checked_at.desc(), EquipmentCheck.id.desc())
        .limit(1)
    )
    maintenance = await db.scalar(
        select(EquipmentMaintenance)
        .where(EquipmentMaintenance.equipment_id == equipment_id)
        .order_by(EquipmentMaintenance.performed_at.desc(), EquipmentMaintenance.id.desc())
        .limit(1)
    )
    now = datetime.now(timezone.utc)
    _validate_equipment_return_to_service(
        status=equipment.status,
        calibration_result=calibration.result if calibration else None,
        calibration_valid_until=calibration.valid_until if calibration else None,
        check_result=check.result if check else None,
        calibration_recorder_id=calibration.recorded_by if calibration else None,
        check_performer_id=check.performed_by if check else None,
        maintenance_performer_id=maintenance.performed_by if maintenance else None,
        actor_id=actor.id,
        now=now,
    )
    due = _as_utc(equipment.calibration_due_at)
    maintenance_due = _as_utc(equipment.maintenance_due_at)
    if due is None or due <= now or (maintenance_due is not None and maintenance_due <= now):
        raise HTTPException(409, "Equipment calibration or maintenance is overdue")
    equipment.status = "available"
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.return_to_service",
        entity_type="equipment", entity_id=str(equipment.id),
        details={
            "equipment_code": equipment.equipment_code,
            "reason": payload.reason.strip(),
            "calibration_id": calibration.id if calibration else None,
            "check_id": check.id if check else None,
            "maintenance_id": maintenance.id if maintenance else None,
            "calibration_valid_until": calibration.valid_until.isoformat() if calibration else None,
        },
    )
    await db.commit()
    await db.refresh(equipment)
    return {"equipment_id": equipment.id, "status": equipment.status, "returned_at": now, "reason": payload.reason.strip()}


@router.get("/{equipment_id}/calibrations")
async def list_calibrations(
    equipment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(Equipment, equipment_id) is None:
        raise HTTPException(404, "Equipment not found")
    rows = await db.scalars(select(EquipmentCalibration).where(EquipmentCalibration.equipment_id == equipment_id).order_by(EquipmentCalibration.calibrated_at.desc()))
    return list(rows.all())


@router.post("/{equipment_id}/checks", status_code=201)
async def add_check(
    equipment_id: int,
    payload: CheckCreate,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    equipment = await db.get(Equipment, equipment_id)
    if equipment is None:
        raise HTTPException(404, "Equipment not found")
    item = EquipmentCheck(equipment_id=equipment.id, performed_by=actor.id, checked_at=payload.checked_at or datetime.now(timezone.utc), **payload.model_dump(exclude={"checked_at"}))
    db.add(item)
    if payload.result != "pass":
        equipment.status = "out_of_service"
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="equipment.check.record", entity_type="equipment", entity_id=str(equipment.id), details={"check_id": item.id, "result": payload.result, "check_type": payload.check_type})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/{equipment_id}/checks")
async def list_checks(
    equipment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(Equipment, equipment_id) is None:
        raise HTTPException(404, "Equipment not found")
    rows = await db.scalars(select(EquipmentCheck).where(EquipmentCheck.equipment_id == equipment_id).order_by(EquipmentCheck.checked_at.desc()))
    return list(rows.all())


@router.post("/{equipment_id}/maintenance", status_code=201)
async def add_maintenance(
    equipment_id: int,
    payload: MaintenanceCreate,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    equipment = await db.get(Equipment, equipment_id)
    if equipment is None:
        raise HTTPException(404, "Equipment not found")
    item = EquipmentMaintenance(equipment_id=equipment.id, performed_by=actor.id, **payload.model_dump())
    db.add(item)
    equipment.maintenance_due_at = payload.next_due_at
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="equipment.maintenance.record", entity_type="equipment", entity_id=str(equipment.id), details={"maintenance_id": item.id, "maintenance_type": payload.maintenance_type})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/{equipment_id}/maintenance")
async def list_maintenance(
    equipment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(Equipment, equipment_id) is None:
        raise HTTPException(404, "Equipment not found")
    rows = await db.scalars(select(EquipmentMaintenance).where(EquipmentMaintenance.equipment_id == equipment_id).order_by(EquipmentMaintenance.performed_at.desc()))
    return list(rows.all())
