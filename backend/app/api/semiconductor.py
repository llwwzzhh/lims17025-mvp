"""Semiconductor IC product, lot and test execution endpoints."""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.personnel import require_current_authorization
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import ControlledDocument, Equipment
from app.models.identity import User
from app.models.semiconductor import ICProduct, ICLot, ICTestProgram, ICTestRun, ICTestResult
from app.schemas_semiconductor import ICProductCreate, ICLotCreate, ICTestProgramCreate, ICTestRunCreate, ICTestResultCreate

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


@router.post("/test-programs", status_code=201)
async def create_test_program(payload: ICTestProgramCreate, actor: Annotated[User, Depends(require_permission("ic.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(ICProduct, payload.product_id) is None:
        raise HTTPException(404, "IC product not found")
    method = await db.get(ControlledDocument, payload.method_document_id)
    if method is None or method.status != "active" or method.current_version != payload.method_version:
        raise HTTPException(409, "Test method must be active and its current version must match the program")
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
    item = await db.get(ICTestProgram, program_id)
    if item is None:
        raise HTTPException(404, "Test program not found")
    method = await db.get(ControlledDocument, item.method_document_id)
    if method is None or method.status != "active" or method.current_version != item.method_version:
        raise HTTPException(409, "The controlled method version is not active")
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
    if lot.status not in {"received", "in_testing", "released"}:
        raise HTTPException(409, "Lot is not eligible for testing")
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
    item = await db.get(ICTestRun, run_id)
    if item is None:
        raise HTTPException(404, "Test run not found")
    if item.status != "planned":
        raise HTTPException(409, "Only planned test runs can be started")
    program = await db.get(ICTestProgram, item.program_id)
    method = await db.get(ControlledDocument, program.method_document_id) if program else None
    if program is None or program.status != "active" or method is None or method.status != "active" or method.current_version != program.method_version:
        raise HTTPException(409, "Active test program and controlled method version are required")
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
    lot = await db.get(ICLot, item.lot_id)
    lot.status = "in_testing"
    await write_audit(db, actor_user_id=actor.id, action="ic.test_run.start", entity_type="ic_test_run", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/test-runs/{run_id}/results", status_code=201)
async def add_test_result(run_id: int, payload: ICTestResultCreate, actor: Annotated[User, Depends(require_permission("ic.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    run = await db.get(ICTestRun, run_id)
    if run is None:
        raise HTTPException(404, "Test run not found")
    if run.status != "in_progress":
        raise HTTPException(409, "Results can only be recorded for an in-progress test run")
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
    run = await db.get(ICTestRun, run_id)
    if run is None:
        raise HTTPException(404, "Test run not found")
    if run.status != "in_progress":
        raise HTTPException(409, "Only in-progress test runs can be completed")
    if run.tested_quantity <= 0:
        raise HTTPException(409, "At least one unit result is required before completion")
    run.yield_percent = round(run.pass_quantity * 100.0 / run.tested_quantity, 4)
    run.status = "completed"
    run.completed_at = datetime.now(timezone.utc)
    lot = await db.get(ICLot, run.lot_id)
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
