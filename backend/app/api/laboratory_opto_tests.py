"""Customer-sample optocoupler testing for an independent laboratory."""
from datetime import datetime, timezone
import math
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.personnel import require_current_authorization
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import Contract, ControlledDocument, DocumentVersion, Equipment, EquipmentUsageRecord, Sample, TestTask, TestTemplate
from app.models.identity import AuditLog, User
from app.models.optocoupler import ICOptocouplerSpecification, LaboratoryOptocouplerRetest, LaboratoryOptocouplerTestRecord
from app.models.personnel import PersonnelCompetenceAssessment
from app.models.quality import Nonconformity, NonconformityEvent
from app.models.semiconductor import ICProduct

router = APIRouter(prefix="/api/laboratory/optocoupler-tests", tags=["independent laboratory optocoupler testing"])

# Customer notice follow-up is exposed under the optocoupler-tests resource
# namespace for compatibility with the established customer workflow URL.
from app.api.laboratory_opto_reports import (
    ReportNoticeFollowUpEventCreate,
    record_report_notice_follow_up_event as _record_report_notice_follow_up_event,
)


@router.post("/notices/{notice_id}/follow-up-events", status_code=201)
async def record_customer_report_notice_follow_up_event(
    notice_id: int,
    payload: ReportNoticeFollowUpEventCreate,
    actor: Annotated[User, Depends(require_permission("reports.deliver"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await _record_report_notice_follow_up_event(
        notice_id=notice_id, payload=payload, actor=actor, db=db,
    )



async def _load_complete_opto_test_rows(db: AsyncSession, query, batch_size: int = 500):
    """Read all matching optocoupler test records in bounded batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)



def _validate_task_not_supervisor_held(is_held: bool) -> None:
    if is_held:
        raise HTTPException(409, "Task is under supervisor hold; new internal measurements are blocked")


async def _task_has_active_supervisor_hold(db: AsyncSession, task_id: int) -> bool:
    latest = await db.scalar(
        select(AuditLog).where(
            AuditLog.entity_type == "test_task",
            AuditLog.entity_id == str(task_id),
            AuditLog.action.in_(["task.execution_hold", "task.execution_resume"]),
        ).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(1)
    )
    return latest is not None and latest.action == "task.execution_hold"


async def _capture_personnel_qualification_snapshot(
    db: AsyncSession, *, user_id: int, test_types: tuple[str, ...], method_code: str, at: datetime,
) -> dict:
    """Freeze authorization and supporting competence evidence at measurement time."""
    evidence = []
    for test_type in test_types:
        authorization = await require_current_authorization(
            db, user_id=user_id, test_type=test_type, method_code=method_code, at=at,
        )
        assessment = await db.scalar(
            select(PersonnelCompetenceAssessment).where(
                PersonnelCompetenceAssessment.user_id == user_id,
                PersonnelCompetenceAssessment.test_type == test_type,
                PersonnelCompetenceAssessment.method_code == method_code,
            ).order_by(
                PersonnelCompetenceAssessment.assessed_at.desc(),
                PersonnelCompetenceAssessment.id.desc(),
            ).limit(1)
        )
        if assessment is None or assessment.outcome != "competent":
            raise HTTPException(409, "A current competence assessment is required for the measurement evidence snapshot")
        evidence.append({
            "test_type": test_type,
            "authorization": {
                "id": authorization.id, "status": authorization.status,
                "valid_from": authorization.valid_from.isoformat(),
                "valid_until": authorization.valid_until.isoformat() if authorization.valid_until else None,
                "authorized_by": authorization.authorized_by,
            },
            "competence_assessment": {
                "id": assessment.id, "assessment_type": assessment.assessment_type,
                "outcome": assessment.outcome, "assessed_at": assessment.assessed_at.isoformat(),
                "review_due_at": assessment.review_due_at.isoformat() if assessment.review_due_at else None,
                "assessor_id": assessment.assessor_id, "evidence_reference": assessment.evidence_reference,
            },
        })
    return {"user_id": user_id, "method_code": method_code, "captured_at": at.isoformat(), "scopes": evidence}


def _opto_test_record_audit_details(item, *, sample_code: str, test_type: str, personnel_qualification_snapshot: dict | None = None) -> dict:
    """Capture the controlled measurement context in the immutable audit event."""
    return {
        "sample_id": item.sample_id,
        "sample_code": sample_code,
        "product_id": item.product_id,
        "task_id": item.task_id,
        "unit_identifier": item.unit_identifier,
        "parameter_code": item.parameter_code,
        "test_type": test_type,
        "measured_value": item.measured_value,
        "raw_readings": item.raw_readings,
        "unit": item.unit,
        "lower_limit": item.lower_limit,
        "upper_limit": item.upper_limit,
        "verdict": item.verdict,
        "failure_category": item.failure_category,
        "test_conditions": item.test_conditions,
        "equipment_id": item.equipment_id,
        "method_document_id": item.method_document_id,
        "method_version": item.method_version,
        "specification_revision": item.specification_revision,
        "recorded_by": item.recorded_by,
        "measured_at": item.measured_at.isoformat() if item.measured_at else None,
        "personnel_qualification_snapshot": personnel_qualification_snapshot,
    }


def _normalize_trend_window(since: datetime | None, until: datetime | None) -> tuple[datetime | None, datetime | None]:
    """Normalize API date filters to UTC and reject reversed windows without naive/aware comparison errors."""
    normalized = []
    for value in (since, until):
        if value is not None:
            normalized.append(value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc))
        else:
            normalized.append(None)
    start, end = normalized
    if start is not None and end is not None and start > end:
        raise HTTPException(422, "The trend start time must not be later than the end time")
    return start, end


def _validate_specimen_quantity(received_quantity: int, required_quantity: int) -> None:
    """Ensure the independently received sample can satisfy the approved method/specimen plan."""
    if required_quantity < 0:
        raise HTTPException(409, "Approved specification contains an invalid required sample quantity")
    if received_quantity < required_quantity:
        raise HTTPException(
            409,
            f"Received sample quantity ({received_quantity}) is below the approved specification requirement ({required_quantity})",
        )


def _authorization_test_type(parameter_code: str, requested_test_type: str | None = None) -> str:
    """Resolve the declared workflow scope for this observation."""
    allowed = {"final", "reliability", "fa", "electrical", "package", "other"}
    if requested_test_type is not None:
        if requested_test_type not in allowed:
            raise HTTPException(422, "Unsupported laboratory test type")
        return requested_test_type
    category = _classify_opto_failure(parameter_code)
    return {
        "optical": "electrical",
        "electrical": "electrical",
        "insulation": "electrical",
        "thermal": "reliability",
        "mechanical": "package",
        "visual": "final",
        "other": "other",
    }[category]


def _required_authorization_test_types(parameter_code: str, requested_test_type: str | None = None) -> tuple[str, ...]:
    """Require both the declared workflow scope and the parameter's technical competence scope."""
    workflow_scope = _authorization_test_type(parameter_code, requested_test_type)
    technical_scope = _authorization_test_type(parameter_code)
    return tuple(dict.fromkeys((workflow_scope, technical_scope)))


def _classify_opto_failure(parameter_code: str) -> str:
    """Classify the failed characteristic for trending; it never changes the measured verdict."""
    code = parameter_code.strip().upper().replace("-", "_")
    groups = {
        "optical": {"CTR", "CMTI", "RISE_TIME", "FALL_TIME", "PROPAGATION_DELAY", "T_ON", "T_OFF"},
        "insulation": {"ISOLATION_VOLTAGE", "WITHSTAND_VOLTAGE", "ISOLATION_RESISTANCE", "IR", "CLEARANCE", "CREEPAGE"},
        "thermal": {"OPERATING_TEMPERATURE", "STORAGE_TEMPERATURE", "THERMAL_RESISTANCE"},
        "mechanical": {"DIMENSION", "LEAD_SPACING", "PACKAGE_DIMENSION", "SHEAR", "PULL"},
        "visual": {"VISUAL", "APPEARANCE", "MARKING", "CRACK", "DELAMINATION"},
    }
    for category, codes in groups.items():
        if code in codes or any(code.startswith(prefix + "_") for prefix in codes):
            return category
    if code in {"VF", "IF", "VR", "VCE", "ICE", "IC", "ICEO", "BVCEO", "VCE_SAT", "DARK_CURRENT"}:
        return "electrical"
    if code.startswith(("VF_", "IF_", "VCE_", "IC_", "ICEO_", "BV_", "DARK_CURRENT_")):
        return "electrical"
    return "other"


class LaboratoryOptocouplerTestCreate(BaseModel):
    sample_id: int = Field(gt=0)
    product_id: int = Field(gt=0)
    task_id: int | None = Field(default=None, gt=0)
    unit_identifier: str = Field(min_length=1, max_length=120)
    parameter_code: str = Field(min_length=1, max_length=60)
    test_type: str | None = Field(default=None, pattern="^(final|reliability|fa|electrical|package|other)$")
    measured_value: float = Field(allow_inf_nan=False)
    # Optional individually transcribed readings from a manually operated instrument.
    raw_readings: list[float] = Field(default_factory=list, max_length=100)
    unit: str = Field(min_length=1, max_length=30)
    test_conditions: dict[str, Any] = Field(default_factory=dict)
    equipment_id: int = Field(gt=0)
    method_document_id: int = Field(gt=0)
    method_version: str = Field(min_length=1, max_length=40)
    specification_revision: str = Field(min_length=1, max_length=40)

    @field_validator("unit_identifier", "parameter_code", "unit", "method_version", "specification_revision", mode="before")
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("measured_value", mode="before")
    @classmethod
    def reject_boolean_measurement(cls, value):
        # bool is a Python int subtype; never reinterpret spreadsheet/UI true/false as 1/0.
        if isinstance(value, bool):
            raise ValueError("Measured value must be numeric, not a boolean")
        return value

    @field_validator("raw_readings", mode="before")
    @classmethod
    def validate_raw_readings(cls, value):
        if value is None:
            return []
        if not isinstance(value, list) or len(value) > 100:
            raise ValueError("Raw readings must be a list containing at most 100 values")
        normalized = []
        for reading in value:
            if isinstance(reading, bool) or not isinstance(reading, (int, float)) or not math.isfinite(reading):
                raise ValueError("Every raw reading must be a finite numeric value")
            normalized.append(float(reading))
        return normalized

    @model_validator(mode="after")
    def validate_conditions(self):
        def validate_json_value(value, path="test_conditions"):
            if value is None or isinstance(value, (str, bool, int)):
                return
            if isinstance(value, float):
                if not math.isfinite(value):
                    raise ValueError(f"{path} must not contain NaN or infinity")
                return
            if isinstance(value, list):
                for index, child in enumerate(value):
                    validate_json_value(child, f"{path}[{index}]")
                return
            if isinstance(value, dict):
                for key, child in value.items():
                    if not isinstance(key, str):
                        raise ValueError(f"{path} object keys must be strings")
                    validate_json_value(child, f"{path}.{key}")
                return
            raise ValueError(f"{path} must contain JSON-compatible values only")

        validate_json_value(self.test_conditions)
        for name in ("unit_identifier", "parameter_code", "unit", "method_version", "specification_revision"):
            if not getattr(self, name):
                raise ValueError(f"{name} cannot be blank")
        self.parameter_code = self.parameter_code.upper()
        if self.parameter_code == "CTR":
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


class LaboratoryOptocouplerTestView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    sample_id: int
    product_id: int
    task_id: int | None = None
    unit_identifier: str
    parameter_code: str
    test_stage: str
    measured_value: float
    raw_readings: list[float]
    import_batch_id: int | None = None
    source_file_row: int | None = None
    measurement_time_basis: str = "manual_entry"
    source_verdict: str | None = None
    unit: str
    lower_limit: float | None
    upper_limit: float | None
    verdict: str
    failure_category: str
    test_conditions: dict[str, Any]
    equipment_id: int
    method_document_id: int
    method_version: str
    specification_revision: str
    recorded_by: int
    measured_at: datetime



def _validate_laboratory_test_task_link(*, task, template, actor_id: int, sample_id: int, equipment_id: int, method_document_id: int, method_version: str, test_type: str) -> None:
    """Ensure a task-linked result is recorded by its executor against the exact assigned scope."""
    if task is None or template is None:
        raise HTTPException(409, "The linked laboratory test task or template no longer exists")
    if task.status != "in_progress":
        raise HTTPException(409, "A laboratory test result can only be recorded against an in-progress task")
    if task.assigned_to is not None and task.assigned_to != actor_id:
        raise HTTPException(403, "Only the assigned task executor may record this result")
    if task.sample_id != sample_id:
        raise HTTPException(422, "The test result sample does not match its linked task")
    if task.equipment_id != equipment_id:
        raise HTTPException(422, "The test result equipment does not match its linked task")
    if task.external_provider_id is not None:
        raise HTTPException(409, "An outsourced task cannot receive an internal laboratory test result")
    if not template.is_active or template.method_document_id != method_document_id:
        raise HTTPException(409, "The linked task must retain its active template and controlled method")
    if task.method_version != method_version or (template.method_version and template.method_version != method_version):
        raise HTTPException(409, "The test result method revision does not match the task's pinned revision")
    if template.test_type != test_type:
        raise HTTPException(422, "The test result category does not match the linked task template")


def _validate_opto_equipment_for_test(*, status: str, calibration_due_at: datetime | None, maintenance_due_at: datetime | None, now: datetime, allow_active_task_use: bool = False) -> None:
    """Require equipment calibration and maintenance to remain valid beyond the test instant."""
    def as_utc(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

    current = as_utc(now)
    due = as_utc(calibration_due_at)
    maintenance = as_utc(maintenance_due_at)
    allowed_statuses = {"available", "in_use"} if allow_active_task_use else {"available"}
    if status not in allowed_statuses or due is None or due <= current or (maintenance is not None and maintenance <= current):
        raise HTTPException(409, "Equipment must be available, calibrated and within its maintenance interval")


def _locked_opto_equipment_query(equipment_id: int):
    return select(Equipment).where(Equipment.id == equipment_id).with_for_update()


def _locked_opto_method_query(document_id: int):
    return select(ControlledDocument).where(ControlledDocument.id == document_id).with_for_update()


def _locked_opto_specification_query(product_id: int, revision: str):
    return select(ICOptocouplerSpecification).where(
        ICOptocouplerSpecification.product_id == product_id,
        ICOptocouplerSpecification.specification_revision == revision,
    ).with_for_update()


def _validate_active_method_version(method: ControlledDocument | None, version_record: DocumentVersion | None, version: str) -> ControlledDocument:
    if method is None or method.status != "active" or method.current_version != version:
        raise HTTPException(409, "An active controlled method with the exact current version is required")
    if (
        version_record is None
        or version_record.document_id != method.id
        or version_record.version != version
        or version_record.status != "approved"
        or version_record.approved_by is None
        or version_record.approved_at is None
    ):
        raise HTTPException(409, "The exact controlled method version must have completed independent approval")
    return method


async def _active_method(db: AsyncSession, document_id: int, version: str) -> ControlledDocument:
    method = await db.scalar(_locked_opto_method_query(document_id))
    version_record = await db.scalar(select(DocumentVersion).where(
        DocumentVersion.document_id == document_id,
        DocumentVersion.version == version,
    ).with_for_update())
    return _validate_active_method_version(method, version_record, version)


@router.post("", response_model=LaboratoryOptocouplerTestView, status_code=201)
async def create_laboratory_optocoupler_test(
    payload: LaboratoryOptocouplerTestCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.opto_tests.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    task = None
    task_template = None
    if payload.task_id is not None:
        task = await db.scalar(select(TestTask).where(TestTask.id == payload.task_id).with_for_update())
        if task is None:
            raise HTTPException(409, "The linked laboratory test task no longer exists")
        _validate_task_not_supervisor_held(await _task_has_active_supervisor_hold(db, task.id))
        if task.status != "in_progress":
            raise HTTPException(409, "Internal measurements require an in-progress task")
    sample = await db.scalar(select(Sample).where(Sample.id == payload.sample_id).with_for_update())
    product = await db.get(ICProduct, payload.product_id)
    if sample is None or product is None:
        raise HTTPException(404, "Customer sample or laboratory product catalogue entry not found")
    if sample.receipt_status != "accepted" or sample.status not in {"accepted_for_testing", "in_testing"}:
        raise HTTPException(409, "Only samples independently accepted for testing may be tested")
    if task is not None:
        task_template = await db.scalar(select(TestTemplate).where(TestTemplate.id == task.template_id).with_for_update())
        if task_template is None:
            raise HTTPException(409, "The linked laboratory test template no longer exists")
        if task_template.test_type != payload.test_type:
            raise HTTPException(409, "The measurement test stage must match the assigned task template")
    contract = await db.get(Contract, sample.contract_id)
    if contract is None or contract.customer_id != sample.customer_id or contract.review_status != "accepted":
        raise HTTPException(409, "The customer contract must remain accepted for this sample")
    if "opto" not in product.device_family.casefold():
        raise HTTPException(422, "The selected product catalogue entry is not an optocoupler product")
    if sample.model.strip().casefold() not in {product.product_code.strip().casefold(), product.product_name.strip().casefold()}:
        raise HTTPException(422, "The selected laboratory product does not match the model declared on the customer sample")
    existing_unit = await db.scalar(select(LaboratoryOptocouplerTestRecord.id).where(
        LaboratoryOptocouplerTestRecord.sample_id == sample.id,
        LaboratoryOptocouplerTestRecord.unit_identifier == payload.unit_identifier,
        LaboratoryOptocouplerTestRecord.parameter_code == payload.parameter_code,
    ))
    if existing_unit is not None:
        raise HTTPException(409, "This sample unit and parameter already have an original result; use a controlled retest workflow")
    unit_count = await db.scalar(select(func.count(func.distinct(LaboratoryOptocouplerTestRecord.unit_identifier))).where(
        LaboratoryOptocouplerTestRecord.sample_id == sample.id,
    )) or 0
    unit_exists = await db.scalar(select(LaboratoryOptocouplerTestRecord.id).where(
        LaboratoryOptocouplerTestRecord.sample_id == sample.id,
        LaboratoryOptocouplerTestRecord.unit_identifier == payload.unit_identifier,
    ))
    if unit_exists is None and unit_count >= sample.quantity:
        raise HTTPException(409, "Recorded unit count cannot exceed the quantity received from the customer")
    method = await _active_method(db, payload.method_document_id, payload.method_version)
    authorization_test_types = _required_authorization_test_types(payload.parameter_code, payload.test_type)
    qualification_snapshot = await _capture_personnel_qualification_snapshot(
        db, user_id=actor.id, test_types=authorization_test_types,
        method_code=method.document_code, at=datetime.now(timezone.utc),
    )
    authorization_test_type = authorization_test_types[0]
    equipment = await db.scalar(_locked_opto_equipment_query(payload.equipment_id))
    now = datetime.now(timezone.utc)
    if equipment is None:
        raise HTTPException(409, "Equipment must be available, calibrated and within its maintenance interval")
    active_task_usage = None
    if task is not None:
        active_task_usage = await db.scalar(
            select(EquipmentUsageRecord).where(
                EquipmentUsageRecord.equipment_id == equipment.id,
                EquipmentUsageRecord.task_id == task.id,
                EquipmentUsageRecord.operator_user_id == actor.id,
                EquipmentUsageRecord.ended_at.is_(None),
            ).with_for_update()
        )
        if active_task_usage is None:
            raise HTTPException(409, "Equipment is not actively reserved by this assigned test task")
    _validate_opto_equipment_for_test(
        status=equipment.status, calibration_due_at=equipment.calibration_due_at,
        maintenance_due_at=equipment.maintenance_due_at, now=now,
        allow_active_task_use=active_task_usage is not None,
    )
    if task is not None:
        _validate_laboratory_test_task_link(
            task=task, template=task_template, actor_id=actor.id, sample_id=sample.id,
            equipment_id=equipment.id, method_document_id=method.id,
            method_version=payload.method_version, test_type=authorization_test_type,
        )
    spec = await db.scalar(_locked_opto_specification_query(product.id, payload.specification_revision))
    if spec is None or spec.status != "approved":
        raise HTTPException(409, "An approved product specification revision is required")
    _validate_specimen_quantity(sample.quantity, spec.required_sample_quantity)
    limit = spec.acceptance_limits.get(payload.parameter_code)
    if not isinstance(limit, dict) or not isinstance(limit.get("unit"), str):
        raise HTTPException(422, "No structured approved acceptance limit exists for this parameter")
    if payload.unit != limit["unit"]:
        raise HTTPException(422, "Measurement unit does not match the approved product specification")
    lower, upper = limit.get("lower"), limit.get("upper")
    if lower is None and upper is None:
        raise HTTPException(422, "Approved acceptance limit must define at least one numeric boundary")
    for bound in (lower, upper):
        if bound is not None and (isinstance(bound, bool) or not isinstance(bound, (int, float)) or not math.isfinite(bound)):
            raise HTTPException(422, "Approved acceptance limits must be finite numeric values")
    if lower is not None and upper is not None and lower > upper:
        raise HTTPException(422, "Approved acceptance lower limit cannot exceed upper limit")
    if spec.required_test_parameters and payload.parameter_code not in spec.required_test_parameters:
        raise HTTPException(422, "The selected parameter is not included in the approved required test parameter list")
    verdict = "pass"
    if lower is not None and payload.measured_value < lower:
        verdict = "fail"
    if upper is not None and payload.measured_value > upper:
        verdict = "fail"
    item = LaboratoryOptocouplerTestRecord(
        sample_id=sample.id, product_id=product.id, task_id=payload.task_id, unit_identifier=payload.unit_identifier,
        parameter_code=payload.parameter_code, test_stage=authorization_test_type, measured_value=payload.measured_value, raw_readings=payload.raw_readings, unit=payload.unit,
        lower_limit=lower, upper_limit=upper, verdict=verdict, failure_category=_classify_opto_failure(payload.parameter_code) if verdict == "fail" else "none", test_conditions=payload.test_conditions,
        equipment_id=equipment.id, method_document_id=method.id, method_version=payload.method_version,
        specification_revision=spec.specification_revision, recorded_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_test.record", entity_type="laboratory_optocoupler_test_record", entity_id=str(item.id), details=_opto_test_record_audit_details(item, sample_code=sample.sample_code, test_type=authorization_test_type, personnel_qualification_snapshot=qualification_snapshot))
    if verdict == "fail":
        nc = Nonconformity(
            nc_code=f"LAB-OPTO-NC-{item.id:08d}",
            title=f"客户送检光耦检测不符合：{sample.sample_code} / {item.unit_identifier} / {item.parameter_code}",
            description=f"由独立实验室光耦检测记录 #{item.id} 触发。客户样品={sample.sample_code}，型号={sample.model}，单颗={item.unit_identifier}，参数={item.parameter_code}，失效分类={item.failure_category}，实测值={item.measured_value} {item.unit}，批准限值={lower}～{upper} {item.unit}。该结果不自动代表客户整批报废或自动执行制造端隔离。",
            source="laboratory_optocoupler_test",
            sample_id=sample.id, risk_level="medium",
            laboratory_optocoupler_test_record_id=item.id,
            created_by=actor.id,
        )
        db.add(nc)
        await db.flush()
        db.add(NonconformityEvent(nonconformity_id=nc.id, event_type="created", actor_id=actor.id, details={"nc_code": nc.nc_code}))
        await db.flush()
        await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_test.nonconformity.create", entity_type="nonconformity", entity_id=str(nc.id), details={"record_id": item.id, "sample_id": sample.id, "nc_code": nc.nc_code})
    if sample.status == "accepted_for_testing":
        sample.status = "in_testing"
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/quality-trends/failure-categories")
async def optocoupler_failure_category_trends(
    _: Annotated[User, Depends(require_permission("laboratory.opto_tests.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    sample_id: int | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
):
    """Aggregate failed customer-sample observations by characteristic family and parameter."""
    since, until = _normalize_trend_window(since, until)
    query = (
        select(
            LaboratoryOptocouplerTestRecord.failure_category,
            LaboratoryOptocouplerTestRecord.parameter_code,
            func.count(LaboratoryOptocouplerTestRecord.id).label("failure_count"),
        )
        .where(LaboratoryOptocouplerTestRecord.verdict == "fail")
        .group_by(
            LaboratoryOptocouplerTestRecord.failure_category,
            LaboratoryOptocouplerTestRecord.parameter_code,
        )
        .order_by(func.count(LaboratoryOptocouplerTestRecord.id).desc(), LaboratoryOptocouplerTestRecord.parameter_code)
        .limit(100)
    )
    if sample_id is not None:
        query = query.where(LaboratoryOptocouplerTestRecord.sample_id == sample_id)
    if since is not None:
        query = query.where(LaboratoryOptocouplerTestRecord.measured_at >= since)
    if until is not None:
        query = query.where(LaboratoryOptocouplerTestRecord.measured_at <= until)
    rows = (await db.execute(query)).all()
    return [
        {"failure_category": row.failure_category, "parameter_code": row.parameter_code, "failure_count": row.failure_count}
        for row in rows
    ]


def _repeated_failure_query(*, min_samples: int, since: datetime | None = None, until: datetime | None = None, failure_category: str | None = None, product_id: int | None = None, parameter_code: str | None = None):
    """Build a bounded aggregate query; all row filters apply before grouping."""
    query = (
        select(
            ICProduct.id.label("product_id"),
            ICProduct.product_code,
            ICProduct.product_name,
            LaboratoryOptocouplerTestRecord.parameter_code,
            LaboratoryOptocouplerTestRecord.failure_category,
            func.count(LaboratoryOptocouplerTestRecord.id).label("failed_observations"),
            func.count(func.distinct(LaboratoryOptocouplerTestRecord.sample_id)).label("affected_samples"),
            func.max(LaboratoryOptocouplerTestRecord.measured_at).label("latest_failure_at"),
        )
        .join(ICProduct, ICProduct.id == LaboratoryOptocouplerTestRecord.product_id)
        .where(LaboratoryOptocouplerTestRecord.verdict == "fail")
    )
    if since is not None:
        query = query.where(LaboratoryOptocouplerTestRecord.measured_at >= since)
    if until is not None:
        query = query.where(LaboratoryOptocouplerTestRecord.measured_at <= until)
    if failure_category is not None:
        query = query.where(LaboratoryOptocouplerTestRecord.failure_category == failure_category)
    if product_id is not None:
        query = query.where(LaboratoryOptocouplerTestRecord.product_id == product_id)
    if parameter_code is not None:
        query = query.where(LaboratoryOptocouplerTestRecord.parameter_code == parameter_code.strip().upper())
    return (
        query.group_by(
            ICProduct.id, ICProduct.product_code, ICProduct.product_name,
            LaboratoryOptocouplerTestRecord.parameter_code,
            LaboratoryOptocouplerTestRecord.failure_category,
        )
        .having(func.count(func.distinct(LaboratoryOptocouplerTestRecord.sample_id)) >= min_samples)
        .order_by(func.count(func.distinct(LaboratoryOptocouplerTestRecord.sample_id)).desc())
        .limit(200)
    )


@router.get("/quality-trends/repeated-failures")
async def optocoupler_repeated_failure_trends(
    _: Annotated[User, Depends(require_permission("laboratory.opto_tests.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    min_samples: int = 2,
    since: datetime | None = None,
    until: datetime | None = None,
    failure_category: str | None = None,
    product_id: int | None = None,
    parameter_code: str | None = None,
):
    """Flag recurring failed characteristics across distinct customer samples for review."""
    if min_samples < 2 or min_samples > 100:
        raise HTTPException(422, "min_samples must be between 2 and 100")
    since, until = _normalize_trend_window(since, until)
    allowed_categories = {"optical", "electrical", "insulation", "thermal", "mechanical", "visual", "other"}
    if failure_category is not None and failure_category not in allowed_categories:
        raise HTTPException(422, "Unsupported optocoupler failure category")
    if product_id is not None and product_id <= 0:
        raise HTTPException(422, "product_id must be positive")
    if parameter_code is not None and not parameter_code.strip():
        raise HTTPException(422, "parameter_code cannot be blank")
    query = _repeated_failure_query(
        min_samples=min_samples, since=since, until=until,
        failure_category=failure_category, product_id=product_id,
        parameter_code=parameter_code,
    )
    rows = (await db.execute(query)).all()
    return [
        {
            "product_id": row.product_id,
            "product_code": row.product_code,
            "product_name": row.product_name,
            "parameter_code": row.parameter_code,
            "failure_category": row.failure_category,
            "failed_observations": row.failed_observations,
            "affected_samples": row.affected_samples,
            "latest_failure_at": row.latest_failure_at,
            "review_required": True,
        }
        for row in rows
    ]


def _retest_record_flags(record_id: int, verdict: str, links: list[Any]) -> tuple[bool, bool]:
    """Distinguish an original failed result from a failed result that is itself a retest."""
    is_retest_record = any(link.retest_test_record_id == record_id for link in links)
    is_original_failed_record = verdict == "fail" and not is_retest_record
    return is_original_failed_record, is_retest_record


@router.get("/retests/{record_id}")
async def get_laboratory_optocoupler_retest_history(
    record_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.opto_tests.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    record = await db.get(LaboratoryOptocouplerTestRecord, record_id)
    if record is None:
        raise HTTPException(404, "检测记录不存在")
    links = await db.scalars(select(LaboratoryOptocouplerRetest).where(
        (LaboratoryOptocouplerRetest.original_test_record_id == record_id)
        | (LaboratoryOptocouplerRetest.retest_test_record_id == record_id)
    ).order_by(LaboratoryOptocouplerRetest.created_at, LaboratoryOptocouplerRetest.id))
    link_items = links.all()
    is_original_failed_record, is_retest_record = _retest_record_flags(
        record_id, record.verdict, link_items,
    )
    result = []
    for link in link_items:
        original = await db.get(LaboratoryOptocouplerTestRecord, link.original_test_record_id)
        retest = await db.get(LaboratoryOptocouplerTestRecord, link.retest_test_record_id)
        result.append({
            "id": link.id, "original_test_record_id": link.original_test_record_id,
            "retest_test_record_id": link.retest_test_record_id, "reason": link.reason,
            "initiated_by": link.initiated_by, "created_at": link.created_at,
            "original_verdict": original.verdict if original else None,
            "retest_verdict": retest.verdict if retest else None,
            "retest_measured_value": retest.measured_value if retest else None,
            "retest_unit": retest.unit if retest else None,
            "retest_import_batch_id": retest.import_batch_id if retest else None,
            "retest_source_file_row": retest.source_file_row if retest else None,
        })
    return {
        "record_id": record_id,
        "is_original_failed_record": is_original_failed_record,
        "is_retest_record": is_retest_record,
        "retests": result,
    }


@router.get("", response_model=list[LaboratoryOptocouplerTestView])
async def list_laboratory_optocoupler_tests(
    _: Annotated[User, Depends(require_permission("laboratory.opto_tests.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    sample_id: int | None = None,
):
    query = select(LaboratoryOptocouplerTestRecord).order_by(LaboratoryOptocouplerTestRecord.measured_at.desc(), LaboratoryOptocouplerTestRecord.id.desc())
    if sample_id is not None:
        query = query.where(LaboratoryOptocouplerTestRecord.sample_id == sample_id)
    return await _load_complete_opto_test_rows(db, query)
