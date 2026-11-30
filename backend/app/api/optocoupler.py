"""Optocoupler-specific product specification and manual test endpoints."""
from datetime import datetime, timezone
import csv
import io
import math
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.personnel import require_current_authorization
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import ControlledDocument, Equipment
from app.models.identity import User
from app.models.quality import Nonconformity
from app.models.semiconductor import ICProduct, ICLot
from app.models.optocoupler import ICOptocouplerSpecification, ICOptocouplerTestRecord, ICOptocouplerRetest

router = APIRouter(prefix="/api/ic/optocouplers", tags=["optocouplers"])


class OptocouplerSpecificationCreate(BaseModel):
    channel_count: int | None = Field(default=None, gt=0)
    output_topology: str | None = None
    isolation_voltage_vrms: float | None = Field(default=None, gt=0)
    ctr_min_percent: float | None = Field(default=None, ge=0)
    ctr_max_percent: float | None = Field(default=None, ge=0)
    led_forward_current_ma: float | None = Field(default=None, gt=0)
    led_forward_voltage_max_v: float | None = Field(default=None, gt=0)
    collector_emitter_voltage_max_v: float | None = Field(default=None, gt=0)
    collector_current_max_ma: float | None = Field(default=None, gt=0)
    collector_emitter_saturation_voltage_max_v: float | None = Field(default=None, ge=0)
    dark_current_max_ua: float | None = Field(default=None, ge=0)
    rise_time_max_us: float | None = Field(default=None, gt=0)
    fall_time_max_us: float | None = Field(default=None, gt=0)
    propagation_delay_max_us: float | None = Field(default=None, gt=0)
    cmti_min_kv_per_us: float | None = Field(default=None, ge=0)
    isolation_resistance_min_gohm: float | None = Field(default=None, ge=0)
    input_output_capacitance_max_pf: float | None = Field(default=None, ge=0)
    led_reverse_voltage_max_v: float | None = Field(default=None, gt=0)
    collector_emitter_breakdown_min_v: float | None = Field(default=None, gt=0)
    operating_temperature_min_c: float | None = None
    operating_temperature_max_c: float | None = None
    creepage_distance_min_mm: float | None = Field(default=None, ge=0)
    clearance_distance_min_mm: float | None = Field(default=None, ge=0)
    specification_revision: str = Field(min_length=1, max_length=40)
    acceptance_limits: dict[str, dict[str, Any]] = Field(default_factory=dict)
    required_test_parameters: list[str] = Field(default_factory=list)
    required_sample_quantity: int = Field(default=0, ge=0)
    notes: str | None = None

    @model_validator(mode="after")
    def validate_ranges(self):
        if self.ctr_min_percent is not None and self.ctr_max_percent is not None and self.ctr_min_percent > self.ctr_max_percent:
            raise ValueError("CTR minimum cannot exceed CTR maximum")
        if self.operating_temperature_min_c is not None and self.operating_temperature_max_c is not None and self.operating_temperature_min_c > self.operating_temperature_max_c:
            raise ValueError("Minimum operating temperature cannot exceed maximum")
        normalized_limits: dict[str, dict[str, Any]] = {}
        for raw_code, limit in self.acceptance_limits.items():
            code = raw_code.strip().upper()
            if not code or code in normalized_limits:
                raise ValueError("Acceptance limit parameter codes must be non-blank and unique")
            normalized_limits[code] = limit
        self.acceptance_limits = normalized_limits
        normalized_parameters = [code.strip().upper() for code in self.required_test_parameters]
        if len(normalized_parameters) != len(set(normalized_parameters)):
            raise ValueError("Required test parameters must be unique")
        if any(not code for code in normalized_parameters):
            raise ValueError("Required test parameter codes cannot be blank")
        limit_codes = set(self.acceptance_limits)
        if any(code not in limit_codes for code in normalized_parameters):
            raise ValueError("Every required test parameter must have an acceptance limit in this specification revision")
        self.required_test_parameters = normalized_parameters
        for code, limit in self.acceptance_limits.items():
            if not isinstance(limit, dict) or not isinstance(limit.get("unit"), str) or not limit["unit"].strip():
                raise ValueError(f"Acceptance limit for {code} must include a unit")
            lower, upper = limit.get("lower"), limit.get("upper")
            if lower is None and upper is None:
                raise ValueError(f"Acceptance limit for {code} must include at least one numeric bound")
            for bound in (lower, upper):
                if bound is not None and (isinstance(bound, bool) or not isinstance(bound, (int, float)) or not math.isfinite(bound)):
                    raise ValueError(f"Acceptance limit bounds for {code} must be finite numbers")
            if lower is not None and upper is not None and lower > upper:
                raise ValueError(f"Lower limit cannot exceed upper limit for {code}")
        return self


class ManualTestCompletionRequest(BaseModel):
    specification_revision: str = Field(min_length=1, max_length=40)


def _validate_manual_test_coverage(
    *,
    required_parameters: list[str],
    required_sample_quantity: int,
    unit_parameter_codes: dict[str, set[str]],
) -> int:
    if not required_parameters or required_sample_quantity < 1:
        raise HTTPException(409, "The approved specification has no valid sampling plan")
    required = {code.strip().upper() for code in required_parameters}
    complete_units = [
        unit for unit, codes in unit_parameter_codes.items()
        if required.issubset({code.strip().upper() for code in codes})
    ]
    if len(complete_units) < required_sample_quantity:
        raise HTTPException(
            409,
            f"Manual test coverage incomplete: {len(complete_units)} complete units; {required_sample_quantity} required",
        )
    return len(complete_units)


class OptocouplerRetestLinkCreate(BaseModel):
    retest_test_record_id: int = Field(gt=0)
    reason: str = Field(min_length=3, max_length=1000)

    @model_validator(mode="after")
    def validate_reason(self):
        if not self.reason.strip():
            raise ValueError("A meaningful retest reason is required")
        return self


class OptocouplerTestCreate(BaseModel):
    product_id: int
    lot_id: int
    unit_identifier: str = Field(min_length=1, max_length=120)
    parameter_code: str = Field(min_length=1, max_length=60)
    measured_value: float = Field(allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=30)
    test_conditions: dict[str, Any] = Field(default_factory=dict)
    equipment_id: int | None = None
    method_document_id: int
    method_version: str
    specification_revision: str = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def validate_parameter_conditions(self):
        code = self.parameter_code.strip().upper()
        if code == "CTR":
            required = ("led_forward_current_ma", "collector_emitter_voltage_v", "ambient_temperature_c")
            missing = [key for key in required if key not in self.test_conditions]
            if missing:
                raise ValueError("CTR requires explicit test conditions: " + ", ".join(missing))
            for key in required:
                value = self.test_conditions[key]
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    raise ValueError(f"CTR condition {key} must be a finite numeric value")
                if key != "ambient_temperature_c" and value <= 0:
                    raise ValueError(f"CTR condition {key} must be greater than zero")
        return self


async def _active_method(db: AsyncSession, document_id: int, version: str) -> ControlledDocument:
    method = await db.get(ControlledDocument, document_id)
    if method is None or method.status != "active" or method.current_version != version:
        raise HTTPException(409, "An active controlled method with the exact current version is required")
    return method


@router.put("/{product_id}/specification")
async def save_specification(product_id: int, payload: OptocouplerSpecificationCreate, actor: Annotated[User, Depends(require_permission("ic.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(ICProduct, product_id) is None:
        raise HTTPException(404, "IC product not found")
    existing = await db.scalar(select(ICOptocouplerSpecification).where(
        ICOptocouplerSpecification.product_id == product_id,
        ICOptocouplerSpecification.specification_revision == payload.specification_revision,
    ))
    if existing is not None:
        raise HTTPException(409, "Specification revisions are immutable; use a new revision identifier")
    item = ICOptocouplerSpecification(product_id=product_id, created_by=actor.id, status="draft", **payload.model_dump())
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="ic.optocoupler.specification.create_revision", entity_type="ic_optocoupler_specification", entity_id=str(item.id), details={"product_id": product_id, "revision": item.specification_revision})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/{product_id}/specification/{revision}/approve")
async def approve_specification_revision(product_id: int, revision: str, actor: Annotated[User, Depends(require_permission("ic.specifications.approve"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.scalar(select(ICOptocouplerSpecification).where(
        ICOptocouplerSpecification.product_id == product_id,
        ICOptocouplerSpecification.specification_revision == revision,
    ))
    if item is None:
        raise HTTPException(404, "Specification revision not found")
    if item.status != "draft":
        raise HTTPException(409, "Only draft specification revisions can be approved")
    if item.created_by == actor.id:
        raise HTTPException(409, "The specification author cannot approve their own revision; independent review is required")
    if not item.acceptance_limits:
        raise HTTPException(409, "At least one explicit approved acceptance limit is required before approval")
    if not item.required_test_parameters or item.required_sample_quantity < 1:
        raise HTTPException(409, "Define required test parameters and a positive sample quantity from the approved sampling plan before approval")
    limit_codes = {code.strip().upper() for code in item.acceptance_limits}
    if any(code not in limit_codes for code in item.required_test_parameters):
        raise HTTPException(409, "Every required test parameter must have an acceptance limit")
    previous = await db.scalars(select(ICOptocouplerSpecification).where(
        ICOptocouplerSpecification.product_id == product_id,
        ICOptocouplerSpecification.status == "approved",
    ))
    for old in previous:
        old.status = "superseded"
    item.status = "approved"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="ic.optocoupler.specification.approve", entity_type="ic_optocoupler_specification", entity_id=str(item.id), details={"product_id": product_id, "revision": revision})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/{product_id}/specifications")
async def list_specification_revisions(product_id: int, _: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(ICProduct, product_id) is None:
        raise HTTPException(404, "IC product not found")
    return list((await db.scalars(
        select(ICOptocouplerSpecification)
        .where(ICOptocouplerSpecification.product_id == product_id)
        .order_by(ICOptocouplerSpecification.id.desc())
    )).all())


@router.get("/{product_id}/specification")
async def get_specification(product_id: int, _: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.scalar(select(ICOptocouplerSpecification).where(ICOptocouplerSpecification.product_id == product_id).order_by(ICOptocouplerSpecification.id.desc()).limit(1))
    if item is None:
        raise HTTPException(404, "Optocoupler specification not found")
    return item


@router.post("/test-records", status_code=201)
async def record_optocoupler_test(payload: OptocouplerTestCreate, actor: Annotated[User, Depends(require_permission("ic.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    product = await db.get(ICProduct, payload.product_id)
    lot = await db.get(ICLot, payload.lot_id)
    if product is None or lot is None or lot.product_id != product.id:
        raise HTTPException(422, "Test product and lot must match")
    if lot.status not in {"received", "in_testing", "tested"}:
        raise HTTPException(409, "Lot is not eligible for testing")
    method = await _active_method(db, payload.method_document_id, payload.method_version)
    await require_current_authorization(db, user_id=actor.id, test_type="electrical", method_code=method.document_code)

    equipment = None
    if payload.equipment_id is not None:
        equipment = await db.get(Equipment, payload.equipment_id)
        now = datetime.now(timezone.utc)
        due = equipment.calibration_due_at if equipment else None
        if due is not None and due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        maintenance = equipment.maintenance_due_at if equipment else None
        if maintenance is not None and maintenance.tzinfo is None:
            maintenance = maintenance.replace(tzinfo=timezone.utc)
        if equipment is None or equipment.status != "available" or due is None or due < now or (maintenance and maintenance < now):
            raise HTTPException(409, "Equipment is unavailable, uncalibrated or overdue")

    spec = await db.scalar(select(ICOptocouplerSpecification).where(
        ICOptocouplerSpecification.product_id == product.id,
        ICOptocouplerSpecification.specification_revision == payload.specification_revision,
    ))
    if spec is None:
        raise HTTPException(409, "The referenced product specification revision does not exist")
    if spec.status != "approved":
        raise HTTPException(409, "Only an approved and current product specification revision may be used for testing")
    approved_limit = spec.acceptance_limits.get(payload.parameter_code.upper())
    if approved_limit is None:
        raise HTTPException(422, "No approved acceptance limit exists for this parameter in the referenced specification revision")
    if payload.unit != approved_limit["unit"]:
        raise HTTPException(422, "Measurement unit does not match the approved product specification")
    lower, upper = approved_limit.get("lower"), approved_limit.get("upper")
    verdict = "pass"
    if lower is not None and payload.measured_value < lower:
        verdict = "fail"
    if upper is not None and payload.measured_value > upper:
        verdict = "fail"

    item = ICOptocouplerTestRecord(
        **payload.model_dump(),
        lower_limit=lower,
        upper_limit=upper,
        verdict=verdict,
        recorded_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="ic.optocoupler.test.record", entity_type="ic_optocoupler_test_record", entity_id=str(item.id), details={"lot_id": lot.id, "unit": item.unit_identifier, "parameter": item.parameter_code, "verdict": verdict})
    if verdict == "fail":
        nc = Nonconformity(
            nc_code=f"OPTO-NC-{item.id:08d}",
            title=f"光耦检测不合格：{item.unit_identifier} / {item.parameter_code}",
            description=(
                f"自动由光耦检测记录 #{item.id} 触发。产品 ID={item.product_id}，"
                f"批次 ID={item.lot_id}，单颗编号={item.unit_identifier}，"
                f"参数={item.parameter_code}，实测值={item.measured_value} {item.unit}，"
                f"规格版本={item.specification_revision}，限值={item.lower_limit} 至 {item.upper_limit}。"
                "请先执行风险评估及必要的隔离/遏制，再开展原因分析和纠正措施。"
            ),
            source="optocoupler_test",
            optocoupler_test_record_id=item.id,
            created_by=actor.id,
        )
        db.add(nc)
        await db.flush()
        await write_audit(
            db, actor_user_id=actor.id, action="nonconformity.auto_create",
            entity_type="nonconformity", entity_id=str(nc.id),
            details={"nc_code": nc.nc_code, "optocoupler_test_record_id": item.id, "verdict": verdict},
        )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/lots/{lot_id}/complete-manual-testing")
async def complete_optocoupler_manual_testing(
    lot_id: int,
    payload: ManualTestCompletionRequest,
    actor: Annotated[User, Depends(require_permission("ic.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    lot = await db.get(ICLot, lot_id)
    if lot is None:
        raise HTTPException(404, "IC lot not found")
    if lot.status == "hold":
        raise HTTPException(409, "A lot on quality hold cannot complete testing")
    if lot.status == "released":
        raise HTTPException(409, "A quality-released lot is locked")
    spec = await db.scalar(select(ICOptocouplerSpecification).where(
        ICOptocouplerSpecification.product_id == lot.product_id,
        ICOptocouplerSpecification.specification_revision == payload.specification_revision,
    ))
    if spec is None or spec.status != "approved":
        raise HTTPException(409, "An approved specification revision is required to complete manual testing")
    if spec.required_sample_quantity > lot.quantity:
        raise HTTPException(422, "The approved sample quantity cannot exceed the lot quantity")
    measurements = (await db.execute(
        select(ICOptocouplerTestRecord.unit_identifier, ICOptocouplerTestRecord.parameter_code)
        .where(
            ICOptocouplerTestRecord.lot_id == lot.id,
            ICOptocouplerTestRecord.specification_revision == spec.specification_revision,
        )
    )).all()
    coverage: dict[str, set[str]] = {}
    for unit_identifier, parameter_code in measurements:
        coverage.setdefault(unit_identifier, set()).add(parameter_code.strip().upper())
    completed_sample_quantity = _validate_manual_test_coverage(
        required_parameters=spec.required_test_parameters,
        required_sample_quantity=spec.required_sample_quantity,
        unit_parameter_codes=coverage,
    )
    if lot.status == "tested":
        raise HTTPException(409, "This lot has already been marked as tested")
    lot.status = "tested"
    await write_audit(
        db, actor_user_id=actor.id, action="ic.optocoupler.manual_testing.complete",
        entity_type="ic_lot", entity_id=str(lot.id),
        details={
            "lot_number": lot.lot_number,
            "specification_revision": spec.specification_revision,
            "required_parameters": spec.required_test_parameters,
            "required_sample_quantity": spec.required_sample_quantity,
            "completed_sample_quantity": completed_sample_quantity,
        },
    )
    await db.commit()
    await db.refresh(lot)
    return {
        "lot_id": lot.id,
        "lot_number": lot.lot_number,
        "status": lot.status,
        "specification_revision": spec.specification_revision,
        "required_parameters": spec.required_test_parameters,
        "required_sample_quantity": spec.required_sample_quantity,
        "completed_sample_quantity": completed_sample_quantity,
    }


@router.get("/test-records")
async def list_optocoupler_tests(_: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)], lot_id: int | None = None, product_id: int | None = None):
    query = select(ICOptocouplerTestRecord).order_by(ICOptocouplerTestRecord.id.desc()).limit(2000)
    if lot_id is not None:
        query = query.where(ICOptocouplerTestRecord.lot_id == lot_id)
    if product_id is not None:
        query = query.where(ICOptocouplerTestRecord.product_id == product_id)
    return list((await db.scalars(query)).all())


@router.post("/test-records/{original_record_id}/retests", status_code=201)
async def link_optocoupler_retest(
    original_record_id: int,
    payload: OptocouplerRetestLinkCreate,
    actor: Annotated[User, Depends(require_permission("ic.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    original = await db.get(ICOptocouplerTestRecord, original_record_id)
    if original is None:
        raise HTTPException(404, "Original optocoupler test record not found")
    if original.verdict != "fail":
        raise HTTPException(409, "Only a failed original test record can enter retest")
    retest = await db.get(ICOptocouplerTestRecord, payload.retest_test_record_id)
    if retest is None:
        raise HTTPException(404, "Retest measurement record not found")
    if retest.id == original.id:
        raise HTTPException(422, "A retest must be a separate measurement record")
    if retest.recorded_by != actor.id:
        raise HTTPException(403, "Only the operator who recorded the retest measurement can link it")
    identity_fields = ("product_id", "lot_id", "unit_identifier", "parameter_code", "unit")
    if any(getattr(original, field) != getattr(retest, field) for field in identity_fields):
        raise HTTPException(422, "Retest must match the original product, lot, unit, parameter and unit of measure; the specification revision may differ and is retained on each record")
    original_time = original.measured_at
    retest_time = retest.measured_at
    if original_time and retest_time and retest_time < original_time:
        raise HTTPException(422, "Retest measurement time cannot precede the original measurement")
    already_linked = await db.scalar(select(ICOptocouplerRetest).where(
        ICOptocouplerRetest.retest_test_record_id == retest.id
    ))
    if already_linked is not None:
        raise HTTPException(409, "This measurement record is already linked as a retest")
    item = ICOptocouplerRetest(
        original_test_record_id=original.id,
        retest_test_record_id=retest.id,
        reason=payload.reason.strip(),
        initiated_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="ic.optocoupler.retest.link",
        entity_type="ic_optocoupler_retest", entity_id=str(item.id),
        details={"original_record_id": original.id, "retest_record_id": retest.id, "retest_verdict": retest.verdict, "original_specification_revision": original.specification_revision, "retest_specification_revision": retest.specification_revision},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/test-records/{original_record_id}/retests")
async def list_optocoupler_retests(
    original_record_id: int,
    _: Annotated[User, Depends(require_permission("ic.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(ICOptocouplerTestRecord, original_record_id) is None:
        raise HTTPException(404, "Original optocoupler test record not found")
    return list((await db.scalars(
        select(ICOptocouplerRetest)
        .where(ICOptocouplerRetest.original_test_record_id == original_record_id)
        .order_by(ICOptocouplerRetest.created_at.asc(), ICOptocouplerRetest.id.asc())
    )).all())


@router.get("/quality/issue-statistics")
async def optocoupler_issue_statistics(
    _: Annotated[User, Depends(require_permission("ic.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    lot_id: int | None = None,
    product_id: int | None = None,
):
    original = ICOptocouplerTestRecord
    retest_record = aliased(ICOptocouplerTestRecord)
    query = select(
        original.product_id.label("product_id"),
        original.lot_id.label("lot_id"),
        original.parameter_code.label("parameter_code"),
        func.count(func.distinct(original.id)).label("total_count"),
        func.count(func.distinct(case((original.verdict == "fail", original.id)))).label("fail_count"),
        func.count(func.distinct(Nonconformity.id)).label("issue_count"),
        func.count(func.distinct(case((Nonconformity.status != "closed", Nonconformity.id)))).label("open_issue_count"),
        func.count(func.distinct(retest_record.id)).label("retest_count"),
        func.count(func.distinct(case((retest_record.verdict == "pass", retest_record.id)))).label("retest_pass_count"),
    ).select_from(original).outerjoin(
        ICOptocouplerRetest,
        ICOptocouplerRetest.original_test_record_id == original.id,
    ).outerjoin(
        retest_record,
        retest_record.id == ICOptocouplerRetest.retest_test_record_id,
    ).outerjoin(
        Nonconformity,
        Nonconformity.optocoupler_test_record_id == original.id,
    )
    if lot_id is not None:
        query = query.where(original.lot_id == lot_id)
    if product_id is not None:
        query = query.where(original.product_id == product_id)
    query = query.group_by(original.product_id, original.lot_id, original.parameter_code).order_by(
        original.product_id, original.lot_id, original.parameter_code
    )
    rows = (await db.execute(query)).all()
    return [
        {
            "product_id": row.product_id,
            "lot_id": row.lot_id,
            "parameter_code": row.parameter_code,
            "total_count": row.total_count,
            "fail_count": row.fail_count,
            "issue_count": row.issue_count,
            "open_issue_count": row.open_issue_count,
            "retest_count": row.retest_count,
            "retest_pass_count": row.retest_pass_count,
            "retest_pass_rate": round(row.retest_pass_count * 100 / row.retest_count, 2) if row.retest_count else None,
        }
        for row in rows
    ]


@router.get("/test-records/statistics")
async def optocoupler_test_statistics(
    _: Annotated[User, Depends(require_permission("ic.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    lot_id: int | None = None,
    product_id: int | None = None,
):
    query = select(
        ICOptocouplerTestRecord.product_id.label("product_id"),
        ICOptocouplerTestRecord.lot_id.label("lot_id"),
        ICOptocouplerTestRecord.parameter_code.label("parameter_code"),
        ICOptocouplerTestRecord.specification_revision.label("specification_revision"),
        ICOptocouplerTestRecord.unit.label("unit"),
        func.count(ICOptocouplerTestRecord.id).label("total_count"),
        func.sum(case((ICOptocouplerTestRecord.verdict == "pass", 1), else_=0)).label("pass_count"),
        func.sum(case((ICOptocouplerTestRecord.verdict == "fail", 1), else_=0)).label("fail_count"),
        func.sum(case((and_(
            ICOptocouplerTestRecord.lower_limit.is_not(None),
            ICOptocouplerTestRecord.measured_value < ICOptocouplerTestRecord.lower_limit,
        ), 1), else_=0)).label("below_limit_count"),
        func.sum(case((and_(
            ICOptocouplerTestRecord.upper_limit.is_not(None),
            ICOptocouplerTestRecord.measured_value > ICOptocouplerTestRecord.upper_limit,
        ), 1), else_=0)).label("above_limit_count"),
        func.sum(case((and_(
            or_(ICOptocouplerTestRecord.lower_limit.is_(None),
                ICOptocouplerTestRecord.measured_value >= ICOptocouplerTestRecord.lower_limit),
            or_(ICOptocouplerTestRecord.upper_limit.is_(None),
                ICOptocouplerTestRecord.measured_value <= ICOptocouplerTestRecord.upper_limit),
        ), 1), else_=0)).label("within_limit_count"),
        func.avg(ICOptocouplerTestRecord.measured_value).label("mean_value"),
        func.min(ICOptocouplerTestRecord.measured_value).label("min_value"),
        func.max(ICOptocouplerTestRecord.measured_value).label("max_value"),
    ).group_by(
        ICOptocouplerTestRecord.product_id,
        ICOptocouplerTestRecord.lot_id,
        ICOptocouplerTestRecord.parameter_code,
        ICOptocouplerTestRecord.specification_revision,
        ICOptocouplerTestRecord.unit,
    ).order_by(
        ICOptocouplerTestRecord.lot_id,
        ICOptocouplerTestRecord.parameter_code,
        ICOptocouplerTestRecord.specification_revision,
    )
    if lot_id is not None:
        query = query.where(ICOptocouplerTestRecord.lot_id == lot_id)
    if product_id is not None:
        query = query.where(ICOptocouplerTestRecord.product_id == product_id)
    rows = (await db.execute(query)).mappings().all()
    return [
        {
            **dict(row),
            "yield_percent": round((row["pass_count"] or 0) * 100 / row["total_count"], 4) if row["total_count"] else 0,
        }
        for row in rows
    ]


def _csv_safe(value: Any) -> str:
    text = "" if value is None else str(value)
    if text.startswith(("=", "+", "-", "@")) or text.startswith(chr(9)) or text.startswith(chr(13)):
        return "'" + text
    return text


@router.get("/test-records/export.csv")
async def export_optocoupler_tests(
    actor: Annotated[User, Depends(require_permission("ic.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    lot_id: int | None = None,
    product_id: int | None = None,
):
    query = select(ICOptocouplerTestRecord).order_by(
        ICOptocouplerTestRecord.measured_at.asc(),
        ICOptocouplerTestRecord.id.asc(),
    ).limit(10000)
    if lot_id is not None:
        query = query.where(ICOptocouplerTestRecord.lot_id == lot_id)
    if product_id is not None:
        query = query.where(ICOptocouplerTestRecord.product_id == product_id)
    records = list((await db.scalars(query)).all())
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "record_id", "product_id", "lot_id", "unit_identifier", "parameter_code",
        "measured_value", "unit", "lower_limit", "upper_limit", "verdict",
        "specification_revision", "method_document_id", "method_version",
        "equipment_id", "recorded_by", "measured_at", "test_conditions",
    ])
    for item in records:
        writer.writerow([
            item.id, item.product_id, item.lot_id, _csv_safe(item.unit_identifier),
            _csv_safe(item.parameter_code), item.measured_value, _csv_safe(item.unit),
            item.lower_limit, item.upper_limit, item.verdict,
            _csv_safe(item.specification_revision), item.method_document_id,
            _csv_safe(item.method_version), item.equipment_id, item.recorded_by,
            item.measured_at.isoformat() if item.measured_at else "",
            _csv_safe(item.test_conditions),
        ])
    await write_audit(
        db, actor_user_id=actor.id, action="ic.optocoupler.test.export",
        entity_type="ic_optocoupler_test_record", entity_id="filtered_export",
        details={"record_count": len(records), "lot_id": lot_id, "product_id": product_id},
    )
    await db.commit()
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="optocoupler-test-records.csv"'},
    )
