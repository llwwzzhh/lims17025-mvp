"""Optocoupler-specific product specification and manual test endpoints."""
from datetime import datetime, timezone
import csv
import io
import math
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.api.personnel import require_current_authorization
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.report_templates import load_report_template, report_identity_flowables, report_page_callback
from app.models.core import ControlledDocument, Equipment
from app.models.identity import User
from app.models.quality import Nonconformity, NonconformityEvent
from app.models.semiconductor import ICProduct, ICLot
from app.models.optocoupler import ICOptocouplerSpecification, ICOptocouplerTestRecord, ICOptocouplerRetest, ICOptocouplerReport
from app.models.semiconductor_quality import ICReliabilityStudy, ICReliabilityObservation, ICFailureAnalysisCase, ICFailureAnalysisEvent

router = APIRouter(prefix="/api/ic/optocouplers", tags=["optocouplers"])

async def _load_complete_optocoupler_rows(db: AsyncSession, query, batch_size: int = 500):
    """Load complete optocoupler registers and exports in bounded batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)


def _is_opto_report_identity_unique_conflict(error: IntegrityError) -> bool:
    diagnostic = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
    if diagnostic == "uq_ic_opto_report_code_version":
        return True
    message = str(error.orig).lower()
    return "unique constraint failed: ic_optocoupler_reports.report_code, ic_optocoupler_reports.version" in message


async def _flush_initial_opto_report(db: AsyncSession, item: ICOptocouplerReport) -> None:
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        if _is_opto_report_identity_unique_conflict(exc):
            raise HTTPException(
                409, "Report code already exists; use the revision endpoint for an existing report"
            ) from exc
        raise


def _locked_opto_report_query(report_id: int):
    """Serialize optocoupler report review and approval decisions."""
    return select(ICOptocouplerReport).where(ICOptocouplerReport.id == report_id).with_for_update()


def _locked_opto_report_for_lot_query(*, lot_id: int, report_id: int):
    """Lock a report only after its parent lot has been locked."""
    return (
        select(ICOptocouplerReport)
        .where(ICOptocouplerReport.id == report_id, ICOptocouplerReport.lot_id == lot_id)
        .with_for_update()
    )


def _locked_opto_specifications_query(product_id: int):
    """Serialize approval of all revisions belonging to one product."""
    return (
        select(ICOptocouplerSpecification)
        .where(ICOptocouplerSpecification.product_id == product_id)
        .order_by(ICOptocouplerSpecification.id)
        .with_for_update()
    )



def _apply_automatic_lot_hold(*, lot: ICLot, nonconformity: Nonconformity, actor_id: int, held_at: datetime) -> bool:
    """Place the entire lot on its first controlled hold after an optocoupler FAIL.

    Returns False when the lot is already held; never overwrites the original hold owner,
    reason or linked nonconformity. Caller commits this with the test and NC records.
    """
    if lot.status == "hold":
        return False
    if lot.status not in {"received", "in_testing", "tested", "released"}:
        raise HTTPException(409, f"Lot status {lot.status} cannot enter automatic quality hold")
    lot.hold_previous_status = lot.status
    lot.hold_reason = (
        f"光耦检测 FAIL 自动隔离：记录 #{nonconformity.optocoupler_test_record_id}；"
        f"不符合项 {nonconformity.nc_code}"
    )
    lot.hold_nc_id = nonconformity.id
    lot.held_by = actor_id
    lot.held_at = held_at
    lot.status = "hold"
    return True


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


def _classify_measurement(*, measured_value: float, lower_limit: float | None, upper_limit: float | None) -> str:
    """Apply inclusive, specification-controlled acceptance bounds to one result."""
    numeric_values = (measured_value, lower_limit, upper_limit)
    if any(
        value is not None
        and (isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value))
        for value in numeric_values
    ):
        raise HTTPException(422, "Measurement and acceptance bounds must be finite numeric values")
    if lower_limit is None and upper_limit is None:
        raise HTTPException(422, "At least one approved acceptance bound is required")
    if lower_limit is not None and upper_limit is not None and lower_limit > upper_limit:
        raise HTTPException(422, "Lower acceptance bound cannot exceed upper acceptance bound")
    if lower_limit is not None and measured_value < lower_limit:
        return "fail"
    if upper_limit is not None and measured_value > upper_limit:
        return "fail"
    return "pass"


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

    @field_validator("measured_value", mode="before")
    @classmethod
    def reject_boolean_measurement(cls, value):
        if isinstance(value, bool):
            raise ValueError("Measured value must be numeric, not boolean")
        return value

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
    locked_revisions = list((await db.scalars(_locked_opto_specifications_query(product_id))).all())
    item = next((row for row in locked_revisions if row.id == item.id), None)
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
    previous = [row for row in locked_revisions if row.status == "approved"]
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
    lot = await db.scalar(select(ICLot).where(ICLot.id == payload.lot_id).with_for_update())
    if product is None or lot is None or lot.product_id != product.id:
        raise HTTPException(422, "Test product and lot must match")
    if lot.status not in {"received", "in_testing", "tested"}:
        raise HTTPException(409, "Lot is not eligible for testing")
    spec = await db.scalar(select(ICOptocouplerSpecification).where(
        ICOptocouplerSpecification.product_id == product.id,
        ICOptocouplerSpecification.specification_revision == payload.specification_revision,
    ).with_for_update())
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
    verdict = _classify_measurement(
        measured_value=payload.measured_value,
        lower_limit=lower,
        upper_limit=upper,
    )

    method = await db.scalar(select(ControlledDocument).where(
        ControlledDocument.id == payload.method_document_id
    ).with_for_update())
    if method is None or method.status != "active" or method.current_version != payload.method_version:
        raise HTTPException(409, "An active controlled method with the exact current version is required")
    await require_current_authorization(db, user_id=actor.id, test_type="electrical", method_code=method.document_code)

    equipment = None
    if payload.equipment_id is not None:
        equipment = await db.scalar(select(Equipment).where(Equipment.id == payload.equipment_id).with_for_update())
        now = datetime.now(timezone.utc)
        due = equipment.calibration_due_at if equipment else None
        if due is not None and due.tzinfo is None:
            due = due.replace(tzinfo=timezone.utc)
        maintenance = equipment.maintenance_due_at if equipment else None
        if maintenance is not None and maintenance.tzinfo is None:
            maintenance = maintenance.replace(tzinfo=timezone.utc)
        if equipment is None or equipment.status != "available" or due is None or due < now or (maintenance and maintenance < now):
            raise HTTPException(409, "Equipment is unavailable, uncalibrated or overdue")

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
            risk_level="medium",
            created_by=actor.id,
        )
        db.add(nc)
        await db.flush()
        db.add(NonconformityEvent(nonconformity_id=nc.id, event_type="created", actor_id=actor.id, details={"nc_code": nc.nc_code}))
        await db.flush()
        await write_audit(
            db, actor_user_id=actor.id, action="nonconformity.auto_create",
            entity_type="nonconformity", entity_id=str(nc.id),
            details={"nc_code": nc.nc_code, "optocoupler_test_record_id": item.id, "verdict": verdict},
        )
        hold_created = _apply_automatic_lot_hold(
            lot=lot, nonconformity=nc, actor_id=actor.id, held_at=datetime.now(timezone.utc),
        )
        if hold_created:
            await write_audit(
                db, actor_user_id=actor.id, action="ic.lot.automatic_quality_hold",
                entity_type="ic_lot", entity_id=str(lot.id),
                details={
                    "lot_number": lot.lot_number,
                    "nonconformity_id": nc.id,
                    "nonconformity_code": nc.nc_code,
                    "test_record_id": item.id,
                    "reason": lot.hold_reason,
                    "previous_status": lot.hold_previous_status,
                },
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
    # Serialize completion with test recording, lot disposition and report snapshots.
    lot = await db.scalar(select(ICLot).where(ICLot.id == lot_id).with_for_update())
    if lot is None:
        raise HTTPException(404, "IC lot not found")
    if lot.status == "hold":
        raise HTTPException(409, "A lot on quality hold cannot complete testing")
    if lot.status == "released":
        raise HTTPException(409, "A quality-released lot is locked")
    spec = await db.scalar(select(ICOptocouplerSpecification).where(
        ICOptocouplerSpecification.product_id == lot.product_id,
        ICOptocouplerSpecification.specification_revision == payload.specification_revision,
    ).with_for_update())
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
    query = select(ICOptocouplerTestRecord).order_by(ICOptocouplerTestRecord.id.desc())
    if lot_id is not None:
        query = query.where(ICOptocouplerTestRecord.lot_id == lot_id)
    if product_id is not None:
        query = query.where(ICOptocouplerTestRecord.product_id == product_id)
    return await _load_complete_optocoupler_rows(db, query)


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
    # Retest links are part of the formal report snapshot; serialize them with
    # report generation and all other lot-scoped test mutations.
    lot = await db.scalar(
        select(ICLot).where(ICLot.id == original.lot_id).with_for_update()
    )
    if lot is None:
        raise HTTPException(404, "Retest lot not found")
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
    )
    if lot_id is not None:
        query = query.where(ICOptocouplerTestRecord.lot_id == lot_id)
    if product_id is not None:
        query = query.where(ICOptocouplerTestRecord.product_id == product_id)
    records = await _load_complete_optocoupler_rows(db, query)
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


def _validate_opto_report_revision(
    *, original_status: str, original_id: int, latest_id: int | None, latest_status: str | None
) -> None:
    if original_status != "approved":
        raise HTTPException(409, "Only approved reports can be revised")
    if latest_id != original_id or latest_status != "approved":
        raise HTTPException(409, "A revision can only be created from the latest approved report version")


def _validate_opto_report_pdf_export(*, status: str) -> None:
    if status != "approved":
        raise HTTPException(409, "Only finally approved reports may be exported as formal PDF reports")


def _validate_opto_report_technical_review(*, status: str, created_by: int, actor_id: int) -> None:
    if status != "draft":
        raise HTTPException(409, "Only draft reports can enter technical review")
    if created_by == actor_id:
        raise HTTPException(403, "Report author cannot technically review their own report")


def _validate_opto_report_approval(
    *, status: str, created_by: int, technical_reviewed_by: int | None, actor_id: int
) -> None:
    if status != "technical_reviewed" or technical_reviewed_by is None:
        raise HTTPException(409, "Technical review must be completed before final approval")
    if actor_id in {created_by, technical_reviewed_by}:
        raise HTTPException(403, "Final approver must be independent of report author and technical reviewer")


class OptocouplerReportCreate(BaseModel):
    report_code: str = Field(min_length=3, max_length=80)
    lot_id: int = Field(gt=0)
    specification_revision: str = Field(min_length=1, max_length=40)


class OptocouplerReportRevision(BaseModel):
    revision_reason: str = Field(min_length=5, max_length=2000)

    @model_validator(mode="after")
    def nonblank_reason(self):
        if len(self.revision_reason.strip()) < 5:
            raise ValueError("A meaningful report revision reason is required")
        return self


def _report_view(item: ICOptocouplerReport) -> dict[str, Any]:
    return {
        "id": item.id,
        "report_code": item.report_code,
        "version": item.version,
        "product_id": item.product_id,
        "lot_id": item.lot_id,
        "specification_revision": item.specification_revision,
        "status": item.status,
        "content": item.content,
        "revision_reason": item.revision_reason,
        "created_by": item.created_by,
        "technical_reviewed_by": item.technical_reviewed_by,
        "technical_reviewed_at": item.technical_reviewed_at,
        "approved_by": item.approved_by,
        "approved_at": item.approved_at,
        "created_at": item.created_at,
    }


async def _build_optocoupler_report_snapshot(
    db: AsyncSession, *, lot_id: int, specification_revision: str,
    locked_lot: ICLot | None = None,
) -> tuple[ICLot, ICProduct, ICOptocouplerSpecification, dict[str, Any]]:
    # Test, reliability and lot-state mutations lock the lot first. Holding this
    # parent lock keeps their source rows stable while the immutable snapshot is built.
    lot = locked_lot or await db.scalar(
        select(ICLot).where(ICLot.id == lot_id).with_for_update()
    )
    if lot is None:
        raise HTTPException(404, "Optocoupler lot not found")
    if lot.status == "hold":
        raise HTTPException(409, "A quality-held lot cannot generate a formal report")
    if lot.status not in {"tested", "released"}:
        raise HTTPException(409, "The lot must complete manual test coverage before report generation")
    product = await db.get(ICProduct, lot.product_id)
    if product is None:
        raise HTTPException(409, "Lot product record is missing")
    spec = await db.scalar(select(ICOptocouplerSpecification).where(
        ICOptocouplerSpecification.product_id == lot.product_id,
        ICOptocouplerSpecification.specification_revision == specification_revision,
        ICOptocouplerSpecification.status == "approved",
    ).with_for_update())
    if spec is None:
        raise HTTPException(409, "The report must reference an approved product specification revision")
    if spec.required_sample_quantity < 1 or not spec.required_test_parameters:
        raise HTTPException(409, "The approved specification has no valid sampling plan")
    if spec.required_sample_quantity > lot.quantity:
        raise HTTPException(409, "The approved sample quantity exceeds the lot quantity")

    records = list((await db.scalars(
        select(ICOptocouplerTestRecord)
        .where(
            ICOptocouplerTestRecord.lot_id == lot.id,
            ICOptocouplerTestRecord.specification_revision == spec.specification_revision,
        )
        .order_by(ICOptocouplerTestRecord.unit_identifier, ICOptocouplerTestRecord.parameter_code, ICOptocouplerTestRecord.measured_at, ICOptocouplerTestRecord.id)
    )).all())
    coverage: dict[str, set[str]] = {}
    for record in records:
        coverage.setdefault(record.unit_identifier, set()).add(record.parameter_code.strip().upper())
    complete_units = _validate_manual_test_coverage(
        required_parameters=spec.required_test_parameters,
        required_sample_quantity=spec.required_sample_quantity,
        unit_parameter_codes=coverage,
    )
    if not records:
        raise HTTPException(409, "No optocoupler test records exist for this lot and specification revision")

    # Method and equipment metadata can be revised independently of a lot.
    # Lock their source rows in stable ID order before copying them into the snapshot.
    method_ids = sorted({record.method_document_id for record in records})
    equipment_ids = sorted({record.equipment_id for record in records if record.equipment_id is not None})
    methods = {
        item.id: item for item in (await db.scalars(
            select(ControlledDocument)
            .where(ControlledDocument.id.in_(method_ids))
            .order_by(ControlledDocument.id)
            .with_for_update()
        )).all()
    } if method_ids else {}
    equipment_by_id = {
        item.id: item for item in (await db.scalars(
            select(Equipment)
            .where(Equipment.id.in_(equipment_ids))
            .order_by(Equipment.id)
            .with_for_update()
        )).all()
    } if equipment_ids else {}

    observations = []
    for record in records:
        method = methods.get(record.method_document_id)
        equipment = equipment_by_id.get(record.equipment_id) if record.equipment_id else None
        observations.append({
            "record_id": record.id,
            "unit_identifier": record.unit_identifier,
            "parameter_code": record.parameter_code,
            "measured_value": record.measured_value,
            "unit": record.unit,
            "lower_limit": record.lower_limit,
            "upper_limit": record.upper_limit,
            "verdict": record.verdict,
            "test_conditions": record.test_conditions or {},
            "method_document_id": record.method_document_id,
            "method_code": method.document_code if method else None,
            "method_title": method.title if method else None,
            "method_version": record.method_version,
            "equipment_id": record.equipment_id,
            "equipment_code": equipment.equipment_code if equipment else None,
            "equipment_name": equipment.name if equipment else None,
            "recorded_by": record.recorded_by,
            "measured_at": record.measured_at.isoformat() if record.measured_at else None,
        })

    retest_links = list((await db.scalars(
        select(ICOptocouplerRetest)
        .where(ICOptocouplerRetest.original_test_record_id.in_([r.id for r in records]))
        .order_by(ICOptocouplerRetest.created_at, ICOptocouplerRetest.id)
    )).all())
    retests = [{
        "original_test_record_id": item.original_test_record_id,
        "retest_test_record_id": item.retest_test_record_id,
        "reason": item.reason,
        "initiated_by": item.initiated_by,
        "created_at": item.created_at.isoformat() if item.created_at else None,
    } for item in retest_links]

    reliability_studies = list((await db.scalars(
        select(ICReliabilityStudy).where(ICReliabilityStudy.lot_id == lot.id).order_by(ICReliabilityStudy.created_at, ICReliabilityStudy.id)
    )).all())
    reliability_snapshot = []
    for study in reliability_studies:
        observations_for_study = list((await db.scalars(
            select(ICReliabilityObservation)
            .where(ICReliabilityObservation.study_id == study.id)
            .order_by(ICReliabilityObservation.observation_time_hours, ICReliabilityObservation.id)
        )).all())
        reliability_snapshot.append({
            "study_number": study.study_number,
            "test_standard": study.test_standard,
            "test_type": study.test_type,
            "sample_quantity": study.sample_quantity,
            "stress_conditions": study.stress_conditions or {},
            "planned_duration_hours": study.planned_duration_hours,
            "status": study.status,
            "started_at": study.started_at.isoformat() if study.started_at else None,
            "completed_at": study.completed_at.isoformat() if study.completed_at else None,
            "method_document_id": study.method_document_id,
            "method_version": study.method_version,
            "equipment_id": study.equipment_id,
            "observations": [{
                "observation_time_hours": obs.observation_time_hours,
                "unit_identifier": obs.unit_identifier,
                "result": obs.result,
                "measurements": obs.measurements or {},
                "observed_at": obs.observed_at.isoformat() if obs.observed_at else None,
                "recorded_by": obs.recorded_by,
                "notes": obs.notes,
            } for obs in observations_for_study],
        })

    fa_cases = list((await db.scalars(
        select(ICFailureAnalysisCase)
        .where(ICFailureAnalysisCase.lot_id == lot.id)
        .order_by(ICFailureAnalysisCase.id)
        .with_for_update()
    )).all())
    fa_snapshot = []
    for fa_case in fa_cases:
        events = list((await db.scalars(
            select(ICFailureAnalysisEvent)
            .where(ICFailureAnalysisEvent.case_id == fa_case.id)
            .order_by(ICFailureAnalysisEvent.created_at, ICFailureAnalysisEvent.id)
        )).all())
        fa_snapshot.append({
            "case_number": fa_case.case_number,
            "unit_identifier": fa_case.unit_identifier,
            "failure_symptom": fa_case.failure_symptom,
            "failure_mode": fa_case.failure_mode,
            "analysis_method": fa_case.analysis_method,
            "root_cause": fa_case.root_cause,
            "corrective_action": fa_case.corrective_action,
            "evidence_references": fa_case.evidence_references or [],
            "status": fa_case.status,
            "created_at": fa_case.created_at.isoformat() if fa_case.created_at else None,
            "closed_at": fa_case.closed_at.isoformat() if fa_case.closed_at else None,
            "events": [{
                "event_type": event.event_type,
                "event_data": event.event_data or {},
                "actor_user_id": event.actor_user_id,
                "created_at": event.created_at.isoformat() if event.created_at else None,
            } for event in events],
        })

    verdict_counts = {
        "total": len(records),
        "pass": sum(1 for r in records if r.verdict == "pass"),
        "fail": sum(1 for r in records if r.verdict == "fail"),
    }
    snapshot = {
        "report_type": "optocoupler_lot_test_report",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "product": {
            "id": product.id, "product_code": product.product_code,
            "product_name": product.product_name, "device_family": product.device_family,
            "package_type": product.package_type, "datasheet_revision": product.datasheet_revision,
        },
        "lot": {
            "id": lot.id, "lot_number": lot.lot_number, "quantity": lot.quantity,
            "sample_stage": lot.sample_stage, "wafer_lot": lot.wafer_lot,
            "assembly_lot": lot.assembly_lot, "wafer_id": lot.wafer_id,
            "received_at": lot.received_at.isoformat() if lot.received_at else None,
            "status_at_report_creation": lot.status,
        },
        "specification": {
            "revision": spec.specification_revision,
            "acceptance_limits": spec.acceptance_limits,
            "required_test_parameters": spec.required_test_parameters,
            "required_sample_quantity": spec.required_sample_quantity,
        },
        "sampling": {
            "complete_unit_count": complete_units,
            "required_unit_count": spec.required_sample_quantity,
            "required_parameters": spec.required_test_parameters,
        },
        "summary": verdict_counts,
        "observations": observations,
        "retests": retests,
        "reliability_studies": reliability_snapshot,
        "failure_analysis_cases": fa_snapshot,
        "limitations": [
            "This report snapshot contains the recorded measurements supplied to the LIMS.",
            "Sampling-plan coverage is not a substitute for customer-specific sampling approval or product qualification.",
            "The report does not independently establish ISO/IEC 17025 or CNAS conformity."
        ],
    }
    return lot, product, spec, snapshot


@router.post("/reports", status_code=201)
async def create_optocoupler_report(
    payload: OptocouplerReportCreate,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    existing = await db.scalar(select(ICOptocouplerReport.id).where(ICOptocouplerReport.report_code == payload.report_code))
    if existing is not None:
        raise HTTPException(409, "Report code already exists; use the revision endpoint for an existing report")
    lot, product, spec, snapshot = await _build_optocoupler_report_snapshot(
        db, lot_id=payload.lot_id,
        specification_revision=payload.specification_revision,
    )
    item = ICOptocouplerReport(
        report_code=payload.report_code, version=1, product_id=product.id, lot_id=lot.id,
        specification_revision=spec.specification_revision, content=snapshot, created_by=actor.id,
    )
    db.add(item)
    await _flush_initial_opto_report(db, item)
    await write_audit(
        db, actor_user_id=actor.id, action="ic.optocoupler.report.create",
        entity_type="ic_optocoupler_report", entity_id=str(item.id),
        details={"report_code": item.report_code, "version": item.version, "lot_id": lot.id, "record_count": snapshot["summary"]["total"]},
    )
    await db.commit()
    await db.refresh(item)
    return _report_view(item)


@router.get("/reports")
async def list_optocoupler_reports(
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    items = await _load_complete_optocoupler_rows(db,
        select(ICOptocouplerReport).order_by(ICOptocouplerReport.created_at.desc(), ICOptocouplerReport.id.desc()))
    return [_report_view(item) for item in items]


@router.get("/reports/{report_id}")
async def get_optocoupler_report(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(ICOptocouplerReport, report_id)
    if item is None:
        raise HTTPException(404, "Optocoupler report not found")
    return _report_view(item)


@router.post("/reports/{report_id}/technical-review")
async def technical_review_optocoupler_report(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.review"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(_locked_opto_report_query(report_id))
    if item is None:
        raise HTTPException(404, "Optocoupler report not found")
    _validate_opto_report_technical_review(status=item.status, created_by=item.created_by, actor_id=actor.id)
    item.status = "technical_reviewed"
    item.technical_reviewed_by = actor.id
    item.technical_reviewed_at = datetime.now(timezone.utc)
    await write_audit(
        db, actor_user_id=actor.id, action="ic.optocoupler.report.technical_review",
        entity_type="ic_optocoupler_report", entity_id=str(item.id),
        details={"report_code": item.report_code, "version": item.version},
    )
    await db.commit()
    await db.refresh(item)
    return _report_view(item)


@router.post("/reports/{report_id}/approve")
async def approve_optocoupler_report(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(_locked_opto_report_query(report_id))
    if item is None:
        raise HTTPException(404, "Optocoupler report not found")
    _validate_opto_report_approval(
        status=item.status, created_by=item.created_by,
        technical_reviewed_by=item.technical_reviewed_by, actor_id=actor.id,
    )
    item.status = "approved"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    await write_audit(
        db, actor_user_id=actor.id, action="ic.optocoupler.report.approve",
        entity_type="ic_optocoupler_report", entity_id=str(item.id),
        details={"report_code": item.report_code, "version": item.version},
    )
    await db.commit()
    await db.refresh(item)
    return _report_view(item)


@router.post("/reports/{report_id}/revisions", status_code=201)
async def revise_optocoupler_report(
    report_id: int,
    payload: OptocouplerReportRevision,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    report_snapshot = await db.get(ICOptocouplerReport, report_id)
    if report_snapshot is None:
        raise HTTPException(404, "Optocoupler report not found")
    # Keep the same parent-first order as test writes and report creation.
    lot = await db.scalar(
        select(ICLot).where(ICLot.id == report_snapshot.lot_id).with_for_update()
    )
    if lot is None:
        raise HTTPException(404, "Optocoupler report lot not found")
    original = await db.scalar(_locked_opto_report_for_lot_query(
        lot_id=lot.id, report_id=report_id
    ))
    if original is None:
        raise HTTPException(404, "Optocoupler report not found")
    latest = await db.scalar(
        select(ICOptocouplerReport)
        .where(ICOptocouplerReport.report_code == original.report_code)
        .order_by(ICOptocouplerReport.version.desc())
        .limit(1)
        .with_for_update()
    )
    _validate_opto_report_revision(
        original_status=original.status, original_id=original.id,
        latest_id=latest.id if latest else None, latest_status=latest.status if latest else None,
    )
    _, _, spec, snapshot = await _build_optocoupler_report_snapshot(
        db, lot_id=original.lot_id, specification_revision=original.specification_revision,
        locked_lot=lot,
    )
    item = ICOptocouplerReport(
        report_code=original.report_code, version=latest.version + 1,
        product_id=original.product_id, lot_id=original.lot_id,
        specification_revision=spec.specification_revision, status="draft",
        content=snapshot, revision_reason=payload.revision_reason.strip(),
        supersedes_report_id=original.id, created_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="ic.optocoupler.report.revision.create",
        entity_type="ic_optocoupler_report", entity_id=str(item.id),
        details={"report_code": item.report_code, "version": item.version, "previous_report_id": original.id, "reason": item.revision_reason},
    )
    await db.commit()
    await db.refresh(item)
    return _report_view(item)


@router.get("/reports/{report_id}/pdf")
async def download_optocoupler_report_pdf(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    item = await db.get(ICOptocouplerReport, report_id)
    if item is None:
        raise HTTPException(404, "Optocoupler report not found")
    _validate_opto_report_pdf_export(status=item.status)
    report_template = await load_report_template(db)
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("CJKTitle", parent=styles["Title"], fontName="STSong-Light", fontSize=17, leading=22)
    body_style = ParagraphStyle("CJKBody", parent=styles["BodyText"], fontName="STSong-Light", fontSize=8, leading=11)
    heading_style = ParagraphStyle("CJKHeading", parent=styles["Heading2"], fontName="STSong-Light", fontSize=11, leading=15)
    data = item.content
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=12*mm, leftMargin=12*mm, topMargin=12*mm, bottomMargin=12*mm)
    story = [
        Paragraph("光电耦合器产品检测报告", title_style),
        Paragraph(f"报告编号：{escape(item.report_code)}　版本：v{item.version}　状态：{escape(item.status)}", body_style),
        Spacer(1, 5*mm),
        Paragraph("一、产品与批次信息", heading_style),
    ]
    product = data.get("product", {})
    lot = data.get("lot", {})
    spec = data.get("specification", {})
    summary = data.get("summary", {})
    info_rows = [
        ["产品型号", product.get("product_code", ""), "产品名称", product.get("product_name", "")],
        ["产品系列", product.get("device_family", ""), "封装", product.get("package_type") or ""],
        ["批次号", lot.get("lot_number", ""), "数量", str(lot.get("quantity", ""))],
        ["晶圆批次", lot.get("wafer_lot") or "", "封装批次", lot.get("assembly_lot") or ""],
        ["规格版本", spec.get("revision", ""), "批次阶段", lot.get("sample_stage", "")],
        ["抽样计划", f"{data.get('sampling', {}).get('complete_unit_count', 0)}/{data.get('sampling', {}).get('required_unit_count', 0)} 颗完整样本", "必测参数", ", ".join(spec.get("required_test_parameters", []))],
    ]
    info_table = Table([[Paragraph(escape(str(cell)), body_style) for cell in row] for row in info_rows], colWidths=[24*mm, 78*mm, 24*mm, 125*mm])
    info_table.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.35,colors.grey),("BACKGROUND",(0,0),(0,-1),colors.whitesmoke),("BACKGROUND",(2,0),(2,-1),colors.whitesmoke),("VALIGN",(0,0),(-1,-1),"TOP")]))
    story += [info_table, Spacer(1, 4*mm), Paragraph("二、检测结果明细", heading_style)]
    rows = [["单颗编号", "参数", "实测值", "单位", "下限", "上限", "判定", "测试条件", "方法 / 版本", "设备"]]
    for obs in data.get("observations", []):
        condition_text = "; ".join(f"{k}={v}" for k, v in (obs.get("test_conditions") or {}).items())
        method_text = f"{obs.get('method_code') or obs.get('method_document_id')} / {obs.get('method_version') or ''}"
        equipment_text = obs.get("equipment_code") or "未关联"
        row = [obs.get("unit_identifier", ""), obs.get("parameter_code", ""), str(obs.get("measured_value", "")), obs.get("unit", ""), str(obs.get("lower_limit") if obs.get("lower_limit") is not None else ""), str(obs.get("upper_limit") if obs.get("upper_limit") is not None else ""), obs.get("verdict", ""), condition_text, method_text, equipment_text]
        rows.append([Paragraph(escape(str(cell)), body_style) for cell in row])
    result_table = Table(rows, repeatRows=1, colWidths=[24*mm, 17*mm, 18*mm, 12*mm, 14*mm, 14*mm, 13*mm, 53*mm, 35*mm, 28*mm])
    result_table.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.25,colors.grey),("BACKGROUND",(0,0),(-1,0),colors.lightgrey),("VALIGN",(0,0),(-1,-1),"TOP"),("FONTSIZE",(0,0),(-1,-1),7)]))
    story += [result_table, Spacer(1, 4*mm), Paragraph("三、汇总", heading_style)]
    story.append(Paragraph(f"记录总数：{summary.get('total', 0)}　PASS：{summary.get('pass', 0)}　FAIL：{summary.get('fail', 0)}", body_style))
    story.append(Paragraph("四、复测关联", heading_style))
    for link in data.get("retests", []):
        story.append(Paragraph(escape(f"初测记录 #{link.get('original_test_record_id')} → 复测记录 #{link.get('retest_test_record_id')}；原因：{link.get('reason')}"), body_style))
    author = await db.get(User, item.created_by)
    reviewer = await db.get(User, item.technical_reviewed_by) if item.technical_reviewed_by else None
    approver = await db.get(User, item.approved_by) if item.approved_by else None
    story.append(Paragraph("五、可靠性试验记录", heading_style))
    if not data.get("reliability_studies"):
        story.append(Paragraph("本批次未关联可靠性试验记录。", body_style))
    for study in data.get("reliability_studies", []):
        story.append(Paragraph(
            escape(f"{study.get('study_number')}｜{study.get('test_standard')}｜{study.get('test_type')}｜状态：{study.get('status')}｜计划时长：{study.get('planned_duration_hours')} h"),
            body_style,
        ))
        story.append(Paragraph(escape(f"应力条件：{study.get('stress_conditions')}"), body_style))
        for observation in study.get("observations", []):
            story.append(Paragraph(
                escape(f"{observation.get('observation_time_hours')} h｜{observation.get('unit_identifier')}｜{observation.get('result')}｜测量：{observation.get('measurements')}｜备注：{observation.get('notes') or ''}"),
                body_style,
            ))
    story.append(Paragraph("六、失效分析记录", heading_style))
    if not data.get("failure_analysis_cases"):
        story.append(Paragraph("本批次未关联 FA 案件。", body_style))
    for fa_case in data.get("failure_analysis_cases", []):
        story.append(Paragraph(
            escape(f"{fa_case.get('case_number')}｜单颗：{fa_case.get('unit_identifier')}｜状态：{fa_case.get('status')}｜失效现象：{fa_case.get('failure_symptom')}"),
            body_style,
        ))
        story.append(Paragraph(
            escape(f"失效模式：{fa_case.get('failure_mode') or '未确定'}；分析方法：{fa_case.get('analysis_method') or '未记录'}；根因：{fa_case.get('root_cause') or '未确认'}；纠正措施：{fa_case.get('corrective_action') or '未记录'}"),
            body_style,
        ))
        for event in fa_case.get("events", []):
            story.append(Paragraph(escape(f"调查事件 {event.get('event_type')}：{event.get('event_data')}"), body_style))
    story.append(Paragraph("七、审批记录", heading_style))
    story.append(Paragraph(
        f"编制人：{escape(author.full_name if author else str(item.created_by))}；"
        f"技术审核人：{escape(reviewer.full_name if reviewer else '待审核')}；"
        f"批准人：{escape(approver.full_name if approver else '待批准')}",
        body_style,
    ))
    story.append(Paragraph(
        f"技术审核时间：{item.technical_reviewed_at.isoformat() if item.technical_reviewed_at else '—'}；"
        f"批准时间：{item.approved_at.isoformat() if item.approved_at else '—'}",
        body_style,
    ))
    story.append(Paragraph("说明：本报告为 LIMS 记录快照；检测方法、抽样方案和判定标准应以受控文件及客户要求为准。", body_style))
    story = report_identity_flowables(report_template, body_style) + story
    page_callback = report_page_callback(report_template)
    doc.build(story, onFirstPage=page_callback, onLaterPages=page_callback)
    pdf = buffer.getvalue()
    await write_audit(
        db, actor_user_id=actor.id, action="ic.optocoupler.report.pdf_export",
        entity_type="ic_optocoupler_report", entity_id=str(item.id),
        details={"report_code": item.report_code, "version": item.version, "status": item.status},
    )
    await db.commit()
    safe_code = "".join(ch if ch.isascii() and (ch.isalnum() or ch in "-_") else "_" for ch in item.report_code).strip("_") or "optocoupler-report"
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_code}-v{item.version}.pdf"'},
    )
