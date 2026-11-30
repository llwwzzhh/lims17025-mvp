"""Equipment calibration, intermediate verification and maintenance endpoints."""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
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
        if equipment.status == "out_of_service":
            equipment.status = "available"
    else:
        equipment.status = "out_of_service"
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="equipment.calibration.record", entity_type="equipment", entity_id=str(equipment.id), details={"calibration_id": item.id, "result": payload.result, "valid_until": payload.valid_until.isoformat()})
    await db.commit()
    await db.refresh(item)
    return item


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
    if payload.result == "fail":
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
