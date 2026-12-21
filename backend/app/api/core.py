"""Core business endpoints for customer, contract, sample, method, equipment and task records."""

from datetime import datetime, timezone, timedelta
import hashlib
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status, File, UploadFile
from fastapi.responses import FileResponse
import uuid
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import current_user, require_permission
from app.db import get_db
from app.core.config import settings
from app.models.core import Contract, ControlledDocument, Customer, DocumentVersion, DocumentRetirementRequest, Equipment, Sample, SampleEvent, SampleReceiptInspection, SampleCustodyTransfer, SampleAliquot, SampleRetentionPlan, SampleDisposition, TestTask, TestTemplate, EquipmentUsageRecord, EquipmentCalibration, EquipmentCalibrationCertificateFile, EquipmentCalibrationImpactAssessment, DocumentVersionFile
from app.models.laboratory_reliability import LaboratoryReliabilityStudy
from app.models.method_change_impact import MethodChangeImpactAssessment
from app.models.method_validation import MethodValidation
from app.models.optocoupler import LaboratoryOptocouplerTestRecord
from app.models.external_test_results import ExternalTestResultSubmission, ExternalTestResultReview
from app.models.identity import AuditLog, User
from app.models.environmental_conditions import EnvironmentalConditionLimit, EnvironmentalConditionReading
from app.models.laboratory_external_providers import LaboratoryExternalProvider, LaboratoryExternalProviderEvaluation
from app.api.personnel import require_current_authorization
from app.schemas_core import (
    ContractCreate, ContractReview, ContractView, CustomerCreate, CustomerView,
    DocumentCreate, DocumentVersionCreate, DocumentVersionView, DocumentView, DocumentRetirementRequestCreate, DocumentRetirementDecision, DocumentRetirementRequestView,
    EquipmentCreate, EquipmentStatusUpdate, EquipmentView, SampleCreate,
    SampleEventCreate, SampleEventView, SampleReceiptInspectionCreate, SampleReceiptInspectionView, SampleCustodyTransferCreate, SampleCustodyTransferDecision, SampleCustodyTransferView, SampleCustodianView, SampleAliquotCreate, SampleAliquotView, SamplePreparationMethodView, SampleRetentionPlanCreate, SampleRetentionPlanView, SampleRetentionReleaseRequest, SampleRetentionReleaseApproval, SampleRetentionReleaseRejection, SampleDispositionCreate, SampleDispositionComplete, SampleDispositionReject, SampleDispositionView, SampleView, TaskCreate, TaskReassign, TaskExecutionIntervention, TaskComplete, TaskCancel, TaskView,
    TemplateCreate, TemplateView,
)

router = APIRouter(prefix="/api", tags=["core workflow"])

def _locked_contract_query(contract_id: int):
    return select(Contract).where(Contract.id == contract_id).with_for_update()


def _locked_sample_query(sample_id: int):
    return select(Sample).where(Sample.id == sample_id).with_for_update()


def _locked_sample_retention_plan_query(*, sample_id: int, plan_id: int):
    """Lock a retention plan only when it belongs to the already-locked sample."""
    return select(SampleRetentionPlan).where(
        SampleRetentionPlan.id == plan_id,
        SampleRetentionPlan.sample_id == sample_id,
    ).with_for_update()


def _locked_sample_disposition_query(*, sample_id: int, disposition_id: int):
    """Lock a disposition only when it belongs to the already-locked sample."""
    return select(SampleDisposition).where(
        SampleDisposition.id == disposition_id,
        SampleDisposition.sample_id == sample_id,
    ).with_for_update()


def _locked_disposition_witness_query(witness_user_id: int):
    """Lock the witness identity while checking active status for a disposition transition."""
    return select(User).where(User.id == witness_user_id).with_for_update()


def _locked_sample_aliquot_for_sample_query(*, sample_id: int, aliquot_id: int):
    """Lock an aliquot only when it belongs to the already-locked sample."""
    return select(SampleAliquot).where(
        SampleAliquot.id == aliquot_id,
        SampleAliquot.sample_id == sample_id,
    ).with_for_update()


def _locked_sample_custody_transfer_query(*, sample_id: int, transfer_id: int):
    """Lock a custody transfer only when it belongs to the already-locked sample."""
    return select(SampleCustodyTransfer).where(
        SampleCustodyTransfer.id == transfer_id,
        SampleCustodyTransfer.sample_id == sample_id,
    ).with_for_update()


def _validate_custody_transfer_source(current_location: str | None, from_location: str) -> None:
    if current_location and current_location.strip().casefold() != from_location.strip().casefold():
        raise HTTPException(409, "Transfer source does not match the sample's recorded current location")


def _validate_custody_transfer_recipient(*, recipient_active: bool, recipient_user_id: int, actor_id: int) -> None:
    if recipient_user_id != actor_id:
        raise HTTPException(403, "Only the designated recipient can confirm this custody transfer")
    if not recipient_active:
        raise HTTPException(409, "The designated recipient is no longer an active laboratory user")


def _validate_no_pending_custody_transfer(has_pending_transfer: bool) -> None:
    if has_pending_transfer:
        raise HTTPException(409, "A sample custody transfer is awaiting recipient confirmation")


async def _ensure_no_pending_custody_transfer(db: AsyncSession, sample_id: int) -> None:
    pending_transfer = await db.scalar(select(SampleCustodyTransfer.id).where(
        SampleCustodyTransfer.sample_id == sample_id,
        SampleCustodyTransfer.status == "pending",
    ).limit(1))
    _validate_no_pending_custody_transfer(pending_transfer is not None)


def _validate_whole_sample_retention_eligibility(
    active_aliquot_count: int, open_reliability_study_count: int
) -> None:
    if active_aliquot_count < 0 or open_reliability_study_count < 0:
        raise HTTPException(409, "Sample inventory allocation data is invalid")
    if active_aliquot_count:
        raise HTTPException(
            409,
            "Whole-sample retention cannot be approved while prepared aliquots remain separately allocated",
        )
    if open_reliability_study_count:
        raise HTTPException(
            409,
            "Whole-sample retention cannot be approved while reliability studies are still open",
        )


def _validate_aliquot_retention_eligibility(has_whole_sample_retention: bool) -> None:
    if has_whole_sample_retention:
        raise HTTPException(409, "Whole-sample retention already reserves this sample")


def _locked_task_query(task_id: int):
    return select(TestTask).where(TestTask.id == task_id).with_for_update()


def _locked_document_query(document_id: int):
    return select(ControlledDocument).where(ControlledDocument.id == document_id).with_for_update()


def _locked_equipment_query(equipment_id: int):
    return select(Equipment).where(Equipment.id == equipment_id).with_for_update()


def _active_equipment_usage_query(equipment_id: int):
    return (
        select(EquipmentUsageRecord.id)
        .where(
            EquipmentUsageRecord.equipment_id == equipment_id,
            EquipmentUsageRecord.ended_at.is_(None),
        )
        .limit(1)
        .with_for_update()
    )


def _validate_external_provider_for_task(provider_status: str | None, latest_result: str | None = None, next_review_date=None, today=None) -> None:
    if provider_status is not None and provider_status != "approved":
        raise HTTPException(409, "External test provider must be currently approved before task creation or execution")
    if provider_status is not None and latest_result != "acceptable":
        raise HTTPException(409, "External test provider must have a current acceptable evaluation")
    if provider_status is not None and next_review_date is None:
        raise HTTPException(409, "External test provider evaluation must include a next review date before task creation or execution")
    if provider_status is not None and next_review_date < (today or datetime.now(timezone.utc).date()):
        raise HTTPException(409, "External test provider evaluation is overdue; re-evaluation is required")


async def _require_task_executor_authorization(db: AsyncSession, *, actor_id: int, template, method_document, at: datetime) -> None:
    """Apply the same live method authorization gate at task start and completion."""
    await require_current_authorization(
        db,
        user_id=actor_id,
        test_type=template.test_type,
        method_code=method_document.document_code,
        at=at,
    )


def _validate_task_assignee(assigned_to: int | None, actor_id: int) -> None:
    if assigned_to is not None and assigned_to != actor_id:
        raise HTTPException(403, "Only the assigned task executor can perform this task action")

def _validate_task_assignee_active(*, assigned_to: int | None, person_exists: bool, person_active: bool) -> None:
    """Reject assignment to a missing or deactivated laboratory user."""
    if assigned_to is not None and (not person_exists or not person_active):
        raise HTTPException(409, "A task can only be assigned to an active laboratory user")

def _validate_task_reassignment_state(*, status: str, started_at: datetime | None) -> None:
    """Reassignment is permitted only before any execution has started."""
    if status != "planned" or started_at is not None:
        raise HTTPException(409, "A task can only be reassigned before execution starts")


def _task_execution_risk_codes(*, assigned_to: int | None, assignee_active: bool | None, external_provider_id: int | None) -> list[str]:
    """Classify immediate personnel risks without changing task or personnel history."""
    risks = []
    if assigned_to is None and external_provider_id is None:
        risks.append("executor_unassigned")
    elif assigned_to is not None and assignee_active is not True:
        risks.append("executor_inactive_or_missing")
    if external_provider_id is None and assigned_to is not None and assignee_active is True:
        # Method authorization is checked separately against the live personnel register.
        risks.append("method_authorization_check_required")
    return risks




def _validate_task_result_matches_execution(*, record, task, template, now: datetime) -> None:
    """Recheck immutable result identity and measurement time before closing its task."""
    if record.task_id != task.id or record.sample_id != task.sample_id or record.equipment_id != task.equipment_id:
        raise HTTPException(409, "A task-linked result no longer matches the task sample or equipment")
    if record.method_version != task.method_version or record.method_version != template.method_version:
        raise HTTPException(409, "A task-linked result method revision no longer matches its controlled task")
    if record.method_document_id != template.method_document_id:
        raise HTTPException(409, "A task-linked result method or test category no longer matches its controlled template")
    if task.assigned_to is not None and record.recorded_by != task.assigned_to:
        raise HTTPException(409, "A task-linked result operator no longer matches the assigned executor")
    if record.measured_at is None:
        raise HTTPException(409, "A task-linked result must retain its measurement timestamp")
    def as_utc(value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    started_at = as_utc(task.started_at)
    measured_at = as_utc(record.measured_at)
    completed_at = as_utc(now)
    if measured_at < started_at or measured_at > completed_at:
        raise HTTPException(409, "A task-linked result timestamp falls outside the task execution window")


def _validate_task_completion_requirements(*, external_provider_id: int | None, internal_result_count: int, external_review_decision: str | None) -> None:
    """Require auditable result evidence before a task can leave the in-progress state."""
    if external_provider_id is not None:
        if external_review_decision != "accepted":
            raise HTTPException(409, "The latest outsourced report must receive an independent accepted review before task completion")
        return
    if internal_result_count < 1:
        raise HTTPException(409, "At least one task-linked laboratory result is required before internal task completion")


def _validate_no_pending_equipment_calibration_impact(*, assessment_ids: list[int]) -> None:
    if assessment_ids:
        raise HTTPException(
            409,
            "Equipment is blocked by pending calibration impact assessment(s): "
            + ", ".join(str(item_id) for item_id in sorted(set(assessment_ids))),
        )


async def _ensure_no_pending_equipment_calibration_impact(db: AsyncSession, equipment_id: int) -> list[int]:
    """Do not start new work on equipment while its calibration impact review is pending."""
    assessment_ids = list((await db.scalars(
        select(EquipmentCalibrationImpactAssessment.id)
        .where(
            EquipmentCalibrationImpactAssessment.equipment_id == equipment_id,
            EquipmentCalibrationImpactAssessment.status == "pending",
        )
        .order_by(EquipmentCalibrationImpactAssessment.id)
    )).all())
    _validate_no_pending_equipment_calibration_impact(assessment_ids=assessment_ids)
    return assessment_ids


def _validate_equipment_available_for_testing(*, status: str, calibration_due_at: datetime | None, maintenance_due_at: datetime | None, now: datetime) -> None:
    """Reject equipment whose calibration or maintenance expires at or before task execution time."""
    def as_utc(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

    current = as_utc(now)
    calibration_due = as_utc(calibration_due_at)
    maintenance_due = as_utc(maintenance_due_at)
    if status != "available":
        raise HTTPException(409, "Equipment is unavailable")
    if calibration_due is None or calibration_due <= current:
        raise HTTPException(409, "Equipment has no valid calibration due date or calibration is overdue")
    if maintenance_due is not None and maintenance_due <= current:
        raise HTTPException(409, "Equipment maintenance is overdue")


def _validate_latest_calibration_for_testing(*, calibration_result: str | None, calibration_valid_until: datetime | None, equipment_calibration_due_at: datetime | None, now: datetime) -> None:
    """Require the latest certificate outcome and equipment schedule to agree before testing."""
    def as_utc(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)

    if calibration_result != "pass":
        raise HTTPException(409, "The latest equipment calibration must have a passing result before testing")
    certificate_due = as_utc(calibration_valid_until)
    equipment_due = as_utc(equipment_calibration_due_at)
    current = as_utc(now)
    if certificate_due is None or equipment_due is None:
        raise HTTPException(409, "A current calibration certificate validity date is required before testing")
    if certificate_due <= current or equipment_due <= current:
        raise HTTPException(409, "The latest equipment calibration certificate is expired")
    if certificate_due != equipment_due:
        raise HTTPException(409, "Equipment calibration schedule does not match the latest calibration certificate")


def _verify_task_calibration_certificate_archive(certificate_file, *, storage_root: Path) -> None:
    """Reject a present-but-corrupt calibration certificate archive before task execution."""
    if certificate_file is None:
        return
    storage_key = certificate_file.storage_key
    if (
        not isinstance(storage_key, str) or not storage_key
        or Path(storage_key).name != storage_key or "/" in storage_key or chr(92) in storage_key
        or type(certificate_file.size_bytes) is not int or certificate_file.size_bytes <= 0
        or not isinstance(certificate_file.sha256, str)
        or len(certificate_file.sha256) != 64
        or any(character not in "0123456789abcdef" for character in certificate_file.sha256)
    ):
        raise HTTPException(409, "The archived calibration certificate metadata is invalid")
    try:
        root = storage_root.expanduser().resolve()
        archived = (root / storage_key).resolve()
        if archived.parent != root or not archived.is_file():
            raise HTTPException(409, "The archived calibration certificate is missing or outside its storage area")
        if archived.stat().st_size != certificate_file.size_bytes:
            raise HTTPException(409, "The archived calibration certificate size does not match its recorded evidence")
        digest = hashlib.sha256()
        with archived.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != certificate_file.sha256:
            raise HTTPException(409, "The archived calibration certificate failed its SHA-256 integrity check")
    except HTTPException:
        raise
    except (OSError, ValueError, TypeError):
        raise HTTPException(409, "The archived calibration certificate could not be verified")


def _equipment_calibration_start_snapshot(*, equipment, calibration=None, certificate_file=None) -> dict:
    """Capture the calibration evidence visible when a laboratory task starts."""
    def iso(value):
        return value.isoformat() if value is not None else None

    return {
        "equipment_id": equipment.id,
        "equipment_code": equipment.equipment_code,
        "equipment_calibration_due_at": iso(equipment.calibration_due_at),
        "equipment_maintenance_due_at": iso(equipment.maintenance_due_at),
        "calibration_record_id": calibration.id if calibration is not None else None,
        "calibration_certificate_number": calibration.certificate_number if calibration is not None else None,
        "calibration_result": calibration.result if calibration is not None else None,
        "calibrated_at": iso(calibration.calibrated_at) if calibration is not None else None,
        "calibration_valid_until": iso(calibration.valid_until) if calibration is not None else None,
        "certificate_reference": calibration.certificate_reference if calibration is not None else None,
        "certificate_archive": ({
            "file_id": certificate_file.id,
            "file_name": certificate_file.file_name,
            "content_type": certificate_file.content_type,
            "size_bytes": certificate_file.size_bytes,
            "sha256": certificate_file.sha256,
            "uploaded_at": iso(certificate_file.uploaded_at),
        } if certificate_file is not None else None),
    }


def _validate_template_method_revision_for_creation(*, document_status: str, current_version: str, requested_version: str | None, document_version_status: str | None) -> None:
    """Only create executable templates against the approved current controlled method revision."""
    if document_status != "active":
        raise HTTPException(409, "Referenced controlled method must be active")
    if not requested_version or requested_version != current_version:
        raise HTTPException(409, "New templates must pin the current controlled method revision")
    if document_version_status != "approved":
        raise HTTPException(409, "The current controlled method document version must be approved before template creation")


def _validate_task_method_revision(task_version: str | None, template_version: str | None, current_version: str) -> str:
    """Resolve and validate the controlled method revision to snapshot on task start."""
    pinned = template_version or task_version
    if not pinned or pinned != current_version:
        raise HTTPException(409, "Task and test template must pin the current controlled method revision before testing")
    if task_version and task_version != pinned:
        raise HTTPException(409, "Task method revision does not match the controlled test template")
    return pinned


def _validate_task_method_document_for_creation(
    *, document_status: str, task_version: str | None,
    template_version: str | None, current_version: str,
) -> str:
    """Reject new planned tasks against retired methods and pin the approved current revision."""
    if document_status != "active":
        raise HTTPException(409, "New test tasks require an active controlled method document")
    return _validate_task_method_revision(task_version, template_version, current_version)


def _validate_document_retirement_has_no_open_tasks(*, open_task_exists: bool) -> None:
    """Keep planned and running work from being stranded by retiring its method."""
    if open_task_exists:
        raise HTTPException(
            409,
            "A controlled method cannot be retired while planned or in-progress tasks still reference it; complete or cancel those tasks first",
        )


def _method_validation_requirement(template: TestTemplate) -> str | None:
    """Return the required product family for templates that mandate method validation."""
    parameters = template.parameters or {}
    required = parameters.get("method_validation_required", False)
    if not isinstance(required, bool):
        raise HTTPException(409, "Template method_validation_required must be a boolean")
    if not required:
        return None
    product_family = parameters.get("method_validation_product_family")
    if not isinstance(product_family, str) or not product_family.strip():
        raise HTTPException(409, "A template requiring method validation must declare method_validation_product_family")
    return product_family.strip()

def _template_requires_equipment(template: TestTemplate) -> bool:
    """Fail closed when the controlled template's equipment gate is malformed."""
    required = (template.parameters or {}).get("equipment_required", False)
    if not isinstance(required, bool):
        raise HTTPException(409, "Template equipment_required must be a boolean")
    return required


def _approved_method_validation_query(*, method_document_id: int, method_version: str, test_stage: str, product_family: str):
    """Lock an approved verification/validation record matching the exact task scope."""
    return (
        select(MethodValidation)
        .where(
            MethodValidation.method_document_id == method_document_id,
            MethodValidation.method_version == method_version,
            MethodValidation.test_stage == test_stage,
            MethodValidation.product_family == product_family,
            MethodValidation.status == "approved",
            MethodValidation.activity_type.in_({"verification", "validation"}),
        )
        .order_by(MethodValidation.reviewed_at.desc(), MethodValidation.id.desc())
        .limit(1)
        .with_for_update()
    )

def _validate_in_progress_task_method_transition(
    *, task_method_version: str | None, current_method_version: str,
    assessment_status: str | None, disposition: str | None,
) -> None:
    """Do not complete work against a superseded method without an approved no-impact decision."""
    if task_method_version == current_method_version:
        return
    if assessment_status != "approved" or disposition != "no_impact":
        raise HTTPException(
            409,
            "The controlled method changed during task execution; completion is blocked until an approved impact assessment explicitly permits the existing task to continue",
        )


def _task_environmental_requirements(template: TestTemplate) -> tuple[str, list[str], int] | None:
    """Read the optional, explicit environmental gate configured on a controlled test template.

    Example: {"environmental_requirements": {"location": "Reliability lab",
    "parameters": ["temperature", "humidity"], "max_reading_age_minutes": 60}}
    """
    config = (template.parameters or {}).get("environmental_requirements")
    if config is None:
        return None
    if not isinstance(config, dict):
        raise HTTPException(409, "Template environmental_requirements must be an object")
    location = config.get("location")
    parameters = config.get("parameters")
    max_age = config.get("max_reading_age_minutes", 60)
    if (
        not isinstance(location, str) or not location.strip()
        or not isinstance(parameters, list) or not parameters
        or any(not isinstance(value, str) or not value.strip() for value in parameters)
        or len(set(parameters)) != len(parameters)
        or isinstance(max_age, bool) or not isinstance(max_age, int)
        or max_age < 1 or max_age > 1440
    ):
        raise HTTPException(409, "Template environmental_requirements must define a location, unique parameters and a reading age from 1 to 1440 minutes")
    return location.strip(), [value.strip() for value in parameters], max_age


def _current_approved_environmental_limit_query(*, location: str, parameter: str, now: datetime):
    """Select a limit active at now using the same half-open interval as limit approval."""
    return (
        select(EnvironmentalConditionLimit)
        .where(
            EnvironmentalConditionLimit.location == location,
            EnvironmentalConditionLimit.parameter == parameter,
            EnvironmentalConditionLimit.status == "approved",
            EnvironmentalConditionLimit.effective_from <= now,
            (
                EnvironmentalConditionLimit.effective_until.is_(None)
                | (EnvironmentalConditionLimit.effective_until > now)
            ),
        )
        .order_by(
            EnvironmentalConditionLimit.effective_from.desc(),
            EnvironmentalConditionLimit.id.desc(),
        )
        .with_for_update()
    )


async def _require_current_task_environment(db: AsyncSession, template: TestTemplate, now: datetime) -> None:
    requirements = _task_environmental_requirements(template)
    if requirements is None:
        return
    location, parameters, max_age = requirements
    cutoff = now - timedelta(minutes=max_age)
    for parameter in parameters:
        limit = await db.scalar(
            _current_approved_environmental_limit_query(
                location=location, parameter=parameter, now=now,
            )
        )
        if limit is None:
            raise HTTPException(409, f"No currently approved environmental limit for {location}: {parameter}")
        reading = await db.scalar(
            select(EnvironmentalConditionReading)
            .where(
                EnvironmentalConditionReading.limit_id == limit.id,
                EnvironmentalConditionReading.within_limits.is_(True),
                EnvironmentalConditionReading.measured_at >= cutoff,
                EnvironmentalConditionReading.measured_at <= now,
            )
            .order_by(EnvironmentalConditionReading.measured_at.desc(), EnvironmentalConditionReading.id.desc())
            .limit(1)
        )
        if reading is None:
            raise HTTPException(409, f"Missing, out-of-limit or stale environmental reading for {location}: {parameter}; record a compliant reading within {max_age} minutes before starting")



@router.post("/customers", response_model=CustomerView, status_code=201)
async def create_customer(payload: CustomerCreate, actor: Annotated[User, Depends(require_permission("contracts.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = Customer(**payload.model_dump())
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="customer.create", entity_type="customer", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/customers", response_model=list[CustomerView])
async def list_customers(_: Annotated[User, Depends(require_permission("contracts.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(Customer).order_by(Customer.id.desc()))).all())


@router.post("/contracts", response_model=ContractView, status_code=201)
async def create_contract(payload: ContractCreate, actor: Annotated[User, Depends(require_permission("contracts.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(Customer, payload.customer_id) is None:
        raise HTTPException(404, "Customer not found")
    item = Contract(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="contract.create", entity_type="contract", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/contracts", response_model=list[ContractView])
async def list_contracts(_: Annotated[User, Depends(require_permission("contracts.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(Contract).order_by(Contract.id.desc()))).all())


@router.post("/contracts/{contract_id}/review", response_model=ContractView)
async def review_contract(contract_id: int, payload: ContractReview, actor: Annotated[User, Depends(require_permission("contracts.review"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.scalar(select(Contract).where(Contract.id == contract_id).with_for_update())
    if item is None:
        raise HTTPException(404, "Contract not found")
    if item.created_by == actor.id:
        raise HTTPException(403, "The contract creator cannot review their own contract")
    item.review_status = payload.status
    item.review_notes = payload.notes
    item.review_checklist = payload.checklist
    item.reviewed_by = actor.id
    item.reviewed_at = datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="contract.review", entity_type="contract", entity_id=str(item.id), details={"status": payload.status, "notes": payload.notes, "checklist": payload.checklist})
    await db.commit()
    await db.refresh(item)
    return item


def _validate_sample_contract_customer(*, contract_exists: bool, contract_customer_id: int | None, selected_customer_id: int) -> None:
    if not contract_exists or contract_customer_id != selected_customer_id:
        raise HTTPException(422, "Contract must exist and belong to the selected customer")


@router.post("/samples", response_model=SampleView, status_code=201)
async def create_sample(payload: SampleCreate, actor: Annotated[User, Depends(require_permission("samples.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    contract = await db.scalar(_locked_contract_query(payload.contract_id))
    _validate_sample_contract_customer(
        contract_exists=contract is not None,
        contract_customer_id=contract.customer_id if contract is not None else None,
        selected_customer_id=payload.customer_id,
    )
    if contract.review_status != "accepted":
        raise HTTPException(409, "Contract must be accepted before sample registration")
    item = Sample(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    await db.flush()
    db.add(SampleEvent(sample_id=item.id, event_type="received", location=None, notes="Sample registered", actor_user_id=actor.id))
    await write_audit(db, actor_user_id=actor.id, action="sample.create", entity_type="sample", entity_id=str(item.id), details={"sample_code": item.sample_code})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/samples", response_model=list[SampleView])
async def list_samples(_: Annotated[User, Depends(require_permission("samples.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(Sample).order_by(Sample.id.desc()))).all())



def _validate_sample_receipt_decision(*, decision: str, quantity_received: int, declared_quantity: int, packaging_condition: str, seal_condition: str | None, identification_match: bool, discrepancy_notes: str | None) -> None:
    if decision == "accepted":
        if quantity_received != declared_quantity:
            raise HTTPException(422, "Received quantity must match the declared quantity for unconditional acceptance")
        if packaging_condition != "intact" or seal_condition == "broken" or not identification_match:
            raise HTTPException(422, "Packaging, seal and sample identification must be satisfactory for unconditional acceptance")
        if discrepancy_notes and discrepancy_notes.strip():
            raise HTTPException(422, "Resolve discrepancies or use conditional acceptance")


@router.post("/samples/{sample_id}/receipt-inspections", response_model=SampleReceiptInspectionView, status_code=201)
async def create_sample_receipt_inspection(
    sample_id: int,
    payload: SampleReceiptInspectionCreate,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(select(Sample).where(Sample.id == sample_id).with_for_update())
    if sample is None:
        raise HTTPException(404, "Sample not found")
    if sample.created_by == actor.id:
        raise HTTPException(403, "The sample registrar cannot independently inspect and accept the same sample")
    if sample.receipt_status == "accepted":
        raise HTTPException(409, "An accepted sample cannot be re-inspected through the receipt workflow")
    _validate_sample_receipt_decision(
        decision=payload.decision,
        quantity_received=payload.quantity_received,
        declared_quantity=sample.quantity,
        packaging_condition=payload.packaging_condition,
        seal_condition=payload.seal_condition,
        identification_match=payload.identification_match,
        discrepancy_notes=payload.discrepancy_notes,
    )
    item = SampleReceiptInspection(sample_id=sample.id, reviewed_by=actor.id, **payload.model_dump())
    db.add(item)
    # Validate and persist the inspection while the sample is still pending.
    # The model's before-insert guard intentionally checks the pre-decision state.
    await db.flush()
    sample.receipt_status = payload.decision
    sample.status = {"accepted": "accepted_for_testing", "conditional": "quarantined", "rejected": "rejected"}[payload.decision]
    await db.flush()
    db.add(SampleEvent(
        sample_id=sample.id,
        event_type="receipt_inspection",
        location=None,
        notes=f"Receipt inspection decision: {payload.decision}; inspection record #{item.id}",
        actor_user_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="sample.receipt_inspection",
        entity_type="sample", entity_id=str(sample.id),
        details={"inspection_id": item.id, "decision": payload.decision, "quantity_received": payload.quantity_received, "declared_quantity": sample.quantity},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/samples/{sample_id}/receipt-inspections", response_model=list[SampleReceiptInspectionView])
async def list_sample_receipt_inspections(
    sample_id: int,
    _: Annotated[User, Depends(require_permission("samples.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(Sample, sample_id) is None:
        raise HTTPException(404, "Sample not found")
    return list((await db.scalars(
        select(SampleReceiptInspection).where(SampleReceiptInspection.sample_id == sample_id).order_by(SampleReceiptInspection.reviewed_at.desc(), SampleReceiptInspection.id.desc())
    )).all())









def _validate_no_open_reliability_studies(statuses: list[str]) -> None:
    open_statuses = {"planned", "in_progress", "paused"}
    if any(status in open_statuses for status in statuses):
        raise HTTPException(
            409,
            "The sample is linked to a reliability study that is not completed; return or destruction is blocked",
        )


def _validate_no_active_retention_for_disposition(has_active_retention: bool) -> None:
    if has_active_retention:
        raise HTTPException(409, "样品或目标分样仍处于受控留样期限内，不能退还或销毁")


def _validate_no_open_disposition_for_retention(has_open_disposition: bool) -> None:
    if has_open_disposition:
        raise HTTPException(409, "An open return or destruction request already reserves this sample or aliquot")


async def _ensure_no_overlapping_open_disposition(
    db: AsyncSession, sample_id: int, aliquot_id: int | None, *, exclude_id: int | None = None
) -> None:
    query = select(SampleDisposition.id).where(
        SampleDisposition.sample_id == sample_id,
        SampleDisposition.status.in_(["requested", "approved"]),
    )
    if aliquot_id is None:
        # A whole-sample disposition conflicts with every aliquot disposition.
        pass
    else:
        # An aliquot disposition conflicts with a whole-sample request and
        # another open request for the same aliquot, but not sibling aliquots.
        query = query.where(
            (SampleDisposition.aliquot_id.is_(None))
            | (SampleDisposition.aliquot_id == aliquot_id)
        )
    if exclude_id is not None:
        query = query.where(SampleDisposition.id != exclude_id)
    conflict_id = await db.scalar(query.limit(1))
    if conflict_id is not None:
        raise HTTPException(409, "An overlapping whole-sample or aliquot disposition is already open")


async def _ensure_no_open_disposition_for_retention(
    db: AsyncSession, sample_id: int, aliquot_id: int | None
) -> None:
    query = select(SampleDisposition.id).where(
        SampleDisposition.sample_id == sample_id,
        SampleDisposition.status.in_(["requested", "approved"]),
    )
    if aliquot_id is not None:
        query = query.where(
            (SampleDisposition.aliquot_id.is_(None))
            | (SampleDisposition.aliquot_id == aliquot_id)
        )
    open_disposition_id = await db.scalar(query.limit(1))
    _validate_no_open_disposition_for_retention(open_disposition_id is not None)


async def _ensure_no_active_retention_for_disposition(
    db: AsyncSession, sample_id: int, aliquot_id: int | None
) -> None:
    active_statuses = ["draft", "active", "release_requested"]
    if aliquot_id is None:
        plan_id = await db.scalar(select(SampleRetentionPlan.id).where(
            SampleRetentionPlan.sample_id == sample_id,
            SampleRetentionPlan.status.in_(active_statuses),
        ).limit(1))
    else:
        whole_plan_id = await db.scalar(select(SampleRetentionPlan.id).where(
            SampleRetentionPlan.sample_id == sample_id,
            SampleRetentionPlan.aliquot_id.is_(None),
            SampleRetentionPlan.status.in_(active_statuses),
        ).limit(1))
        target_plan_id = await db.scalar(select(SampleRetentionPlan.id).where(
            SampleRetentionPlan.sample_id == sample_id,
            SampleRetentionPlan.aliquot_id == aliquot_id,
            SampleRetentionPlan.status.in_(active_statuses),
        ).limit(1))
        plan_id = whole_plan_id or target_plan_id
    _validate_no_active_retention_for_disposition(plan_id is not None)


def _validate_no_open_test_tasks(open_task_count: int) -> None:
    if open_task_count < 0:
        raise HTTPException(409, "Open test task count is invalid")
    if open_task_count:
        raise HTTPException(
            409,
            "An open ordinary test task is linked to the parent sample; complete or cancel it before changing aliquot or retention allocation",
        )


async def _ensure_no_open_test_tasks(db: AsyncSession, sample_id: int) -> None:
    open_task_count = int(await db.scalar(select(func.count(TestTask.id)).where(
        TestTask.sample_id == sample_id,
        TestTask.status.in_(["planned", "in_progress"]),
    )) or 0)
    _validate_no_open_test_tasks(open_task_count)


async def _ensure_no_open_sample_tasks(db: AsyncSession, sample_id: int) -> None:
    open_task = await db.scalar(select(TestTask.id).where(
        TestTask.sample_id == sample_id,
        TestTask.status.in_(["planned", "in_progress"]),
    ).limit(1))
    if open_task is not None:
        raise HTTPException(409, "The sample has an open test task and cannot be returned or destroyed")
    pending_transfer = await db.scalar(select(SampleCustodyTransfer.id).where(
        SampleCustodyTransfer.sample_id == sample_id,
        SampleCustodyTransfer.status == "pending",
    ).limit(1))
    _validate_no_pending_custody_transfer(pending_transfer is not None)
    reliability_statuses = list((await db.scalars(select(LaboratoryReliabilityStudy.status).where(
        LaboratoryReliabilityStudy.sample_id == sample_id,
    ))).all())
    _validate_no_open_reliability_studies(reliability_statuses)


def _validate_sample_disposition_approval(*, status: str, requested_by: int, actor_id: int) -> None:
    if status != "requested":
        raise HTTPException(409, "Only requested dispositions can be approved")
    if requested_by == actor_id:
        raise HTTPException(403, "The disposition requester cannot approve their own request")


def _validate_sample_disposition_rejection(*, status: str, requested_by: int, actor_id: int) -> None:
    if status != "requested":
        raise HTTPException(409, "Only pending disposition requests can be rejected")
    if requested_by == actor_id:
        raise HTTPException(403, "The disposition requester cannot reject their own request")


def _validate_sample_disposition_parent_eligibility(*, receipt_status: str, sample_status: str) -> None:
    if receipt_status != "accepted" or sample_status in {"rejected", "quarantined", "destroyed", "returned"}:
        raise HTTPException(409, "Only accepted samples still held by the laboratory can be disposed or returned")


def _validate_whole_sample_disposition_eligibility(active_aliquot_count: int, open_reliability_study_count: int) -> None:
    if active_aliquot_count < 0 or open_reliability_study_count < 0:
        raise HTTPException(409, "Invalid sample disposition eligibility state")
    if active_aliquot_count:
        raise HTTPException(409, "Prepared aliquots must be separately returned or destroyed before whole-sample disposition")
    if open_reliability_study_count:
        raise HTTPException(409, "Open reliability studies must be completed before whole-sample disposition")


def _validate_sample_disposition_completion(*, status: str, requested_by: int, approved_by: int | None, actor_id: int, witness_user_id: int | None) -> None:
    if status != "approved":
        raise HTTPException(409, "Only approved dispositions can be completed")
    if actor_id in {requested_by, approved_by}:
        raise HTTPException(403, "Disposition completion must be performed by a person independent of requester and approver")
    if witness_user_id is not None and witness_user_id in {requested_by, approved_by, actor_id}:
        raise HTTPException(409, "Destruction witness must be independent of requester, approver and completer")


@router.post("/samples/{sample_id}/dispositions", response_model=SampleDispositionView, status_code=201)
async def create_sample_disposition(
    sample_id: int,
    payload: SampleDispositionCreate,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(select(Sample).where(Sample.id == sample_id).with_for_update())
    if sample is None:
        raise HTTPException(404, "Sample not found")
    _validate_sample_disposition_parent_eligibility(receipt_status=sample.receipt_status, sample_status=sample.status)
    await _ensure_no_open_sample_tasks(db, sample.id)
    if payload.aliquot_id is not None:
        aliquot = await db.scalar(_locked_sample_aliquot_for_sample_query(sample_id=sample.id, aliquot_id=payload.aliquot_id))
        if aliquot is None or aliquot.sample_id != sample.id or aliquot.status != "available":
            raise HTTPException(422, "Disposition target must be an available aliquot belonging to this sample")
    else:
        open_aliquot = await db.scalar(select(SampleAliquot.id).where(
            SampleAliquot.sample_id == sample.id,
            SampleAliquot.status.notin_(["returned", "disposed"]),
        ).limit(1))
        if open_aliquot is not None:
            raise HTTPException(409, "All prepared aliquots must be separately returned or destroyed before disposing the whole sample")
        open_task = await db.scalar(select(TestTask.id).where(
            TestTask.sample_id == sample.id,
            TestTask.status.in_(["planned", "in_progress"]),
        ).limit(1))
        if open_task is not None:
            raise HTTPException(409, "The sample has an open test task and cannot be disposed")
    await _ensure_no_active_retention_for_disposition(db, sample.id, payload.aliquot_id)
    if payload.witness_user_id is not None:
        witness = await db.scalar(_locked_disposition_witness_query(payload.witness_user_id))
        if witness is None or not witness.is_active or witness.id == actor.id:
            raise HTTPException(422, "Disposition witness must be another active laboratory user")
    await _ensure_no_overlapping_open_disposition(db, sample.id, payload.aliquot_id)
    item = SampleDisposition(sample_id=sample.id, requested_by=actor.id, status="requested", **payload.model_dump())
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="sample.disposition.request",
        entity_type="sample_disposition", entity_id=str(item.id),
        details={"sample_id": sample.id, "aliquot_id": item.aliquot_id, "action": item.action, "authorization_reference": item.customer_authorization_reference},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/samples/{sample_id}/dispositions/{disposition_id}/reject", response_model=SampleDispositionView)
async def reject_sample_disposition(
    sample_id: int,
    disposition_id: int,
    payload: SampleDispositionReject,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(select(Sample).where(Sample.id == sample_id).with_for_update())
    item = await db.scalar(_locked_sample_disposition_query(sample_id=sample_id, disposition_id=disposition_id))
    if sample is None or item is None or item.sample_id != sample_id:
        raise HTTPException(404, "Sample disposition request not found")
    _validate_sample_disposition_rejection(
        status=item.status, requested_by=item.requested_by, actor_id=actor.id,
    )
    item.status = "rejected"
    item.rejected_by = actor.id
    item.rejected_at = datetime.now(timezone.utc)
    item.rejection_reason = payload.reason
    db.add(SampleEvent(
        sample_id=sample.id, event_type="sample_disposition_rejected",
        location=sample.current_location,
        notes=f"Disposition #{item.id} rejected for {'whole sample' if item.aliquot_id is None else f'aliquot id={item.aliquot_id}'}: {payload.reason}",
        actor_user_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="sample.disposition.reject",
        entity_type="sample_disposition", entity_id=str(item.id),
        details={"sample_id": sample.id, "aliquot_id": item.aliquot_id, "requested_by": item.requested_by, "rejection_reason": payload.reason},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/samples/{sample_id}/dispositions/{disposition_id}/approve", response_model=SampleDispositionView)
async def approve_sample_disposition(
    sample_id: int,
    disposition_id: int,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(select(Sample).where(Sample.id == sample_id).with_for_update())
    item = await db.scalar(_locked_sample_disposition_query(sample_id=sample_id, disposition_id=disposition_id))
    if sample is None or item is None or item.sample_id != sample_id:
        raise HTTPException(404, "Sample disposition request not found")
    _validate_sample_disposition_approval(status=item.status, requested_by=item.requested_by, actor_id=actor.id)
    _validate_sample_disposition_parent_eligibility(receipt_status=sample.receipt_status, sample_status=sample.status)
    await _ensure_no_pending_custody_transfer(db, sample.id)
    await _ensure_no_open_sample_tasks(db, sample.id)
    await _ensure_no_overlapping_open_disposition(db, sample.id, item.aliquot_id, exclude_id=item.id)
    await _ensure_no_active_retention_for_disposition(db, sample.id, item.aliquot_id)
    if item.aliquot_id is None:
        active_aliquot_count = int(await db.scalar(select(func.count(SampleAliquot.id)).where(
            SampleAliquot.sample_id == sample.id,
            SampleAliquot.status.notin_(["returned", "disposed"]),
        )) or 0)
        open_reliability_study_count = int(await db.scalar(select(func.count(LaboratoryReliabilityStudy.id)).where(
            LaboratoryReliabilityStudy.sample_id == sample.id,
            LaboratoryReliabilityStudy.status.in_(["planned", "in_progress", "paused"]),
        )) or 0)
        _validate_whole_sample_disposition_eligibility(active_aliquot_count, open_reliability_study_count)
    if item.aliquot_id is not None:
        aliquot = await db.scalar(select(SampleAliquot).where(
            SampleAliquot.id == item.aliquot_id,
            SampleAliquot.sample_id == sample.id,
        ).with_for_update())
        if aliquot is None or aliquot.status != "available":
            raise HTTPException(409, "Aliquot is no longer available for disposition")
    if item.witness_user_id is not None:
        witness = await db.scalar(_locked_disposition_witness_query(item.witness_user_id))
        if witness is None or not witness.is_active or witness.id in {item.requested_by, actor.id}:
            raise HTTPException(409, "A distinct active witness is required")
    archived_file_id = await db.scalar(select(DocumentVersionFile.id).where(
        DocumentVersionFile.document_version_id == item.id
    ).limit(1))
    _validate_document_version_archive_for_approval(archived_file_id is not None)
    item.status = "approved"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    db.add(SampleEvent(
        sample_id=sample.id, event_type="sample_disposition_approved",
        location=sample.current_location,
        notes=f"Disposition #{item.id} independently approved for {'whole sample' if item.aliquot_id is None else f'aliquot id={item.aliquot_id}'}; action={item.action}; requested_by={item.requested_by}",
        actor_user_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="sample.disposition.approve",
        entity_type="sample_disposition", entity_id=str(item.id),
        details={"sample_id": sample.id, "aliquot_id": item.aliquot_id, "action": item.action, "requested_by": item.requested_by},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/samples/{sample_id}/dispositions/{disposition_id}/complete", response_model=SampleDispositionView)
async def complete_sample_disposition(
    sample_id: int,
    disposition_id: int,
    payload: SampleDispositionComplete,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(select(Sample).where(Sample.id == sample_id).with_for_update())
    item = await db.scalar(_locked_sample_disposition_query(sample_id=sample_id, disposition_id=disposition_id))
    if sample is None or item is None or item.sample_id != sample_id:
        raise HTTPException(404, "Sample disposition request not found")
    _validate_sample_disposition_completion(
        status=item.status, requested_by=item.requested_by, approved_by=item.approved_by,
        actor_id=actor.id, witness_user_id=item.witness_user_id,
    )
    _validate_sample_disposition_parent_eligibility(receipt_status=sample.receipt_status, sample_status=sample.status)
    await _ensure_no_pending_custody_transfer(db, sample.id)
    if item.witness_user_id is not None:
        witness = await db.scalar(_locked_disposition_witness_query(item.witness_user_id))
        if witness is None or not witness.is_active:
            raise HTTPException(409, "Destruction witness must remain active at completion")
    outcome = "returned" if item.action == "return_to_customer" else "destroyed"
    await _ensure_no_open_sample_tasks(db, sample.id)
    await _ensure_no_active_retention_for_disposition(db, sample.id, item.aliquot_id)
    event_location = sample.current_location
    event_target = f"whole sample #{sample.id}"
    event_type = f"sample_{outcome}"
    if item.aliquot_id is not None:
        aliquot = await db.scalar(select(SampleAliquot).where(
            SampleAliquot.id == item.aliquot_id,
            SampleAliquot.sample_id == sample.id,
        ).with_for_update())
        if aliquot is None or aliquot.status != "available":
            raise HTTPException(409, "Aliquot is no longer available for disposition")
        aliquot.status = "returned" if outcome == "returned" else "disposed"
        event_location = aliquot.storage_location
        event_target = f"aliquot {aliquot.aliquot_code} (id={aliquot.id}, quantity={aliquot.quantity} {aliquot.unit})"
        event_type = f"sample_aliquot_{outcome}"
    else:
        open_aliquot = await db.scalar(select(SampleAliquot.id).where(
            SampleAliquot.sample_id == sample.id,
            SampleAliquot.status.notin_(["returned", "disposed"]),
        ).limit(1))
        if open_aliquot is not None:
            raise HTTPException(409, "Prepared aliquots remain in laboratory custody")
        sample.status = outcome
    item.status = "completed"
    item.completed_by = actor.id
    item.completed_at = datetime.now(timezone.utc)
    item.completion_evidence = payload.completion_evidence
    db.add(SampleEvent(
        sample_id=sample.id, event_type=event_type,
        location=event_location,
        notes=f"Disposition #{item.id} completed for {event_target}: {item.action}; authorization={item.customer_authorization_reference}; evidence={item.completion_evidence}",
        actor_user_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="sample.disposition.complete",
        entity_type="sample_disposition", entity_id=str(item.id),
        details={"sample_id": sample.id, "aliquot_id": item.aliquot_id, "action": item.action, "outcome": outcome, "event_type": event_type, "event_location": event_location, "event_target": event_target, "customer_authorization_reference": item.customer_authorization_reference, "completed_by": actor.id, "completion_evidence": item.completion_evidence},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/samples/{sample_id}/dispositions", response_model=list[SampleDispositionView])
async def list_sample_dispositions(
    sample_id: int,
    _: Annotated[User, Depends(require_permission("samples.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(Sample, sample_id) is None:
        raise HTTPException(404, "Sample not found")
    return list((await db.scalars(
        select(SampleDisposition).where(SampleDisposition.sample_id == sample_id).order_by(SampleDisposition.requested_at.desc(), SampleDisposition.id.desc())
    )).all())


@router.post("/samples/{sample_id}/retention-plans", response_model=SampleRetentionPlanView, status_code=201)
async def create_sample_retention_plan(
    sample_id: int,
    payload: SampleRetentionPlanCreate,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(select(Sample).where(Sample.id == sample_id).with_for_update())
    if sample is None:
        raise HTTPException(404, "Sample not found")
    if sample.receipt_status != "accepted" or sample.status in {"rejected", "quarantined", "destroyed", "returned"}:
        raise HTTPException(409, "Only accepted samples can have an active retention plan")
    await _ensure_no_pending_custody_transfer(db, sample.id)
    await _ensure_no_open_disposition_for_retention(db, sample.id, payload.aliquot_id)
    await _ensure_no_open_test_tasks(db, sample.id)
    now = datetime.now(timezone.utc)
    if not _retention_deadline_is_future(retention_until=payload.retention_until, now=now):
        raise HTTPException(422, "Retention deadline must be in the future")
    responsible = await db.get(User, payload.responsible_user_id)
    if responsible is None or not responsible.is_active:
        raise HTTPException(422, "Retention owner must be an active laboratory user")
    if payload.aliquot_id is None:
        active_aliquot_count = int(await db.scalar(select(func.count(SampleAliquot.id)).where(
            SampleAliquot.sample_id == sample.id,
            SampleAliquot.status.notin_(["returned", "disposed"]),
        )) or 0)
        open_study_count = int(await db.scalar(select(func.count(LaboratoryReliabilityStudy.id)).where(
            LaboratoryReliabilityStudy.sample_id == sample.id,
            LaboratoryReliabilityStudy.status.in_(["planned", "in_progress", "paused"]),
        )) or 0)
        _validate_whole_sample_retention_eligibility(active_aliquot_count, open_study_count)
    else:
        whole_sample_plan = await db.scalar(select(SampleRetentionPlan.id).where(
            SampleRetentionPlan.sample_id == sample.id,
            SampleRetentionPlan.aliquot_id.is_(None),
            SampleRetentionPlan.status.in_(["draft", "active", "release_requested"]),
        ).limit(1))
        _validate_aliquot_retention_eligibility(whole_sample_plan is not None)
    if payload.aliquot_id is not None:
        aliquot = await db.scalar(_locked_sample_aliquot_for_sample_query(sample_id=sample.id, aliquot_id=payload.aliquot_id))
        if aliquot is None or aliquot.sample_id != sample.id or aliquot.status != "available":
            raise HTTPException(422, "Retention target aliquot must belong to this sample and remain in laboratory custody")
        open_study = await db.scalar(select(LaboratoryReliabilityStudy.id).where(
            LaboratoryReliabilityStudy.sample_id == sample.id,
            LaboratoryReliabilityStudy.aliquot_id == aliquot.id,
            LaboratoryReliabilityStudy.status.in_(["planned", "in_progress", "paused"]),
        ).limit(1))
        if open_study is not None:
            raise HTTPException(409, "该分样已被未完成的可靠性试验占用，不能同时建立留样计划")
    existing = list((await db.scalars(select(SampleRetentionPlan).where(
        SampleRetentionPlan.sample_id == sample.id,
        SampleRetentionPlan.aliquot_id == payload.aliquot_id,
    ).order_by(SampleRetentionPlan.revision.desc()))).all())
    if any(row.status == "draft" for row in existing):
        raise HTTPException(409, "A retention plan revision is already awaiting approval")
    if any(row.status == "release_requested" for row in existing):
        raise HTTPException(409, "A retention release review is pending; complete or reject that review before creating another revision")
    revision = max((row.revision for row in existing), default=0) + 1
    item = SampleRetentionPlan(
        sample_id=sample.id, revision=revision, status="draft", created_by=actor.id,
        **payload.model_dump(),
    )
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="sample.retention_plan.create",
        entity_type="sample_retention_plan", entity_id=str(item.id),
        details={"sample_id": sample.id, "aliquot_id": item.aliquot_id, "revision": revision, "retention_until": item.retention_until.isoformat(), "responsible_user_id": item.responsible_user_id},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/samples/{sample_id}/retention-plans/{plan_id}/approve", response_model=SampleRetentionPlanView)
async def approve_sample_retention_plan(
    sample_id: int,
    plan_id: int,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(select(Sample).where(Sample.id == sample_id).with_for_update())
    item = await db.scalar(_locked_sample_retention_plan_query(sample_id=sample_id, plan_id=plan_id))
    if sample is None or item is None or item.sample_id != sample_id:
        raise HTTPException(404, "Sample retention plan not found")
    if item.status != "draft":
        raise HTTPException(409, "Only draft retention plans can be approved")
    if sample.receipt_status != "accepted" or sample.status in {"rejected", "quarantined", "destroyed", "returned"}:
        raise HTTPException(409, "Parent sample is no longer eligible for retention")
    await _ensure_no_pending_custody_transfer(db, sample.id)
    await _ensure_no_open_disposition_for_retention(db, sample.id, item.aliquot_id)
    await _ensure_no_open_test_tasks(db, sample.id)
    if item.created_by == actor.id:
        raise HTTPException(403, "The retention plan author cannot approve their own plan")
    if not _retention_deadline_is_future(retention_until=item.retention_until, now=datetime.now(timezone.utc)):
        raise HTTPException(409, "Expired retention deadlines cannot be approved")
    responsible = await db.get(User, item.responsible_user_id)
    if responsible is None or not responsible.is_active:
        raise HTTPException(409, "Retention owner is no longer an active laboratory user")
    if item.aliquot_id is None:
        active_aliquot_count = int(await db.scalar(select(func.count(SampleAliquot.id)).where(
            SampleAliquot.sample_id == sample.id,
            SampleAliquot.status.notin_(["returned", "disposed"]),
        )) or 0)
        open_study_count = int(await db.scalar(select(func.count(LaboratoryReliabilityStudy.id)).where(
            LaboratoryReliabilityStudy.sample_id == sample.id,
            LaboratoryReliabilityStudy.status.in_(["planned", "in_progress", "paused"]),
        )) or 0)
        _validate_whole_sample_retention_eligibility(active_aliquot_count, open_study_count)
    else:
        whole_sample_plan = await db.scalar(select(SampleRetentionPlan.id).where(
            SampleRetentionPlan.sample_id == sample.id,
            SampleRetentionPlan.aliquot_id.is_(None),
            SampleRetentionPlan.status.in_(["draft", "active", "release_requested"]),
        ).limit(1))
        if whole_sample_plan is not None:
            raise HTTPException(409, "Whole-sample retention already reserves this sample")
    if item.aliquot_id is not None:
        aliquot = await db.scalar(_locked_sample_aliquot_for_sample_query(sample_id=sample.id, aliquot_id=item.aliquot_id))
        if aliquot is None or aliquot.status != "available":
            raise HTTPException(409, "Aliquot is no longer eligible for retention")
        open_study = await db.scalar(select(LaboratoryReliabilityStudy.id).where(
            LaboratoryReliabilityStudy.sample_id == sample.id,
            LaboratoryReliabilityStudy.aliquot_id == aliquot.id,
            LaboratoryReliabilityStudy.status.in_(["planned", "in_progress", "paused"]),
        ).limit(1))
        if open_study is not None:
            raise HTTPException(409, "该分样已被未完成的可靠性试验占用，不能批准留样计划")
    active_plans = list((await db.scalars(select(SampleRetentionPlan).where(
        SampleRetentionPlan.sample_id == sample.id,
        SampleRetentionPlan.aliquot_id == item.aliquot_id,
        SampleRetentionPlan.status == "active",
    ))).all())
    for previous in active_plans:
        previous.status = "superseded"
    item.status = "active"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    db.add(SampleEvent(
        sample_id=sample.id, event_type="retention_plan_approved",
        location=item.storage_location,
        notes=f"Retention plan revision {item.revision} approved until {item.retention_until.isoformat()}",
        actor_user_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="sample.retention_plan.approve",
        entity_type="sample_retention_plan", entity_id=str(item.id),
        details={"sample_id": sample.id, "aliquot_id": item.aliquot_id, "revision": item.revision, "superseded_plan_ids": [row.id for row in active_plans]},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/samples/{sample_id}/retention-plans", response_model=list[SampleRetentionPlanView])
async def list_sample_retention_plans(
    sample_id: int,
    _: Annotated[User, Depends(require_permission("samples.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(Sample, sample_id) is None:
        raise HTTPException(404, "Sample not found")
    return list((await db.scalars(
        select(SampleRetentionPlan).where(SampleRetentionPlan.sample_id == sample_id).order_by(SampleRetentionPlan.aliquot_id, SampleRetentionPlan.revision.desc())
    )).all())


@router.get("/sample-retention-due/paged")
async def list_sample_retention_due_paged(
    _: Annotated[User, Depends(require_permission("samples.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    within_days: int = 30,
    limit: int = 100,
    offset: int = 0,
):
    if within_days < 0 or within_days > 365:
        raise HTTPException(422, "within_days must be between 0 and 365")
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be between 1 and 500 and offset must be non-negative")
    cutoff = datetime.now(timezone.utc) + timedelta(days=within_days)
    filtered = select(SampleRetentionPlan).where(
        SampleRetentionPlan.status == "active",
        SampleRetentionPlan.retention_until <= cutoff,
    )
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    rows = list((await db.scalars(
        filtered.order_by(SampleRetentionPlan.retention_until, SampleRetentionPlan.id)
        .offset(offset).limit(limit)
    )).all())
    items = [SampleRetentionPlanView.model_validate(row) for row in rows]
    return {
        "items": items, "total": total, "limit": limit, "offset": offset,
        "has_more": offset + len(items) < total,
    }


@router.get("/sample-retention-due", response_model=list[SampleRetentionPlanView])
async def list_sample_retention_due(
    _: Annotated[User, Depends(require_permission("samples.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    within_days: int = 30,
):
    if within_days < 0 or within_days > 365:
        raise HTTPException(422, "within_days must be between 0 and 365")
    cutoff = datetime.now(timezone.utc) + timedelta(days=within_days)
    return list((await db.scalars(
        select(SampleRetentionPlan).where(
            SampleRetentionPlan.status == "active",
            SampleRetentionPlan.retention_until <= cutoff,
        ).order_by(SampleRetentionPlan.retention_until)
    )).all())




def _retention_deadline_is_future(*, retention_until: datetime, now: datetime) -> bool:
    """Compare retention deadlines consistently when SQLite returns naive UTC datetimes."""
    def as_utc(value: datetime) -> datetime:
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None or value.utcoffset() is None else value.astimezone(timezone.utc)

    return as_utc(retention_until) > as_utc(now)


def _validate_retention_release_request(*, status: str, retention_until: datetime, now: datetime, created_by: int, approved_by: int | None, actor_id: int) -> None:
    if status != "active":
        raise HTTPException(409, "Only active retention plans can enter the release review workflow")
    deadline = retention_until
    if deadline.tzinfo is None or deadline.utcoffset() is None:
        deadline = deadline.replace(tzinfo=timezone.utc)
    if deadline > now:
        raise HTTPException(409, "Retention period has not expired; early release requires a separately approved retention-plan revision")
    if actor_id in {created_by, approved_by}:
        raise HTTPException(403, "Retention plan author or approver cannot request its release")


def _validate_retention_release_approval(*, status: str, created_by: int, approved_by: int | None, release_requested_by: int | None, actor_id: int) -> None:
    if status != "release_requested":
        raise HTTPException(409, "Only release-requested retention plans can be released")
    if actor_id in {created_by, approved_by, release_requested_by}:
        raise HTTPException(403, "Retention release approval must be independent of plan author, original approver and release requester")


@router.post("/samples/{sample_id}/retention-plans/{plan_id}/request-release", response_model=SampleRetentionPlanView)
async def request_sample_retention_release(
    sample_id: int,
    plan_id: int,
    payload: SampleRetentionReleaseRequest,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(_locked_sample_query(sample_id))
    item = await db.scalar(_locked_sample_retention_plan_query(sample_id=sample_id, plan_id=plan_id))
    if sample is None or item is None or item.sample_id != sample_id:
        raise HTTPException(404, "Sample retention plan not found")
    now = datetime.now(timezone.utc)
    _validate_retention_release_request(
        status=item.status, retention_until=item.retention_until, now=now,
        created_by=item.created_by, approved_by=item.approved_by, actor_id=actor.id,
    )
    await _ensure_no_pending_custody_transfer(db, sample.id)
    if item.aliquot_id is not None:
        aliquot = await db.scalar(_locked_sample_aliquot_for_sample_query(sample_id=sample.id, aliquot_id=item.aliquot_id))
        if aliquot is None or aliquot.status != "available":
            raise HTTPException(409, "Retention target aliquot is no longer in laboratory custody")
    item.status = "release_requested"
    item.release_requested_by = actor.id
    item.release_requested_at = now
    item.release_request_reason = payload.reason
    item.release_request_evidence = payload.evidence_reference
    db.add(SampleEvent(
        sample_id=sample.id, event_type="retention_release_requested",
        location=item.storage_location,
        notes=f"Retention plan #{item.id} release requested after expiry; reason={payload.reason}; evidence={payload.evidence_reference}",
        actor_user_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="sample.retention_plan.request_release",
        entity_type="sample_retention_plan", entity_id=str(item.id),
        details={"sample_id": sample.id, "aliquot_id": item.aliquot_id, "reason": payload.reason, "evidence_reference": payload.evidence_reference},
    )
    await db.commit()
    await db.refresh(item)
    return item


def _validate_retention_release_rejection(*, status: str, created_by: int, approved_by: int | None, release_requested_by: int | None, actor_id: int) -> None:
    if status != "release_requested":
        raise HTTPException(409, "Only release-requested retention plans can be rejected")
    if actor_id in {created_by, approved_by, release_requested_by}:
        raise HTTPException(403, "Retention release rejection must be independent of plan author, original approver and release requester")


@router.post("/samples/{sample_id}/retention-plans/{plan_id}/approve-release", response_model=SampleRetentionPlanView)
async def approve_sample_retention_release(
    sample_id: int,
    plan_id: int,
    payload: SampleRetentionReleaseApproval,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(_locked_sample_query(sample_id))
    item = await db.scalar(_locked_sample_retention_plan_query(sample_id=sample_id, plan_id=plan_id))
    if sample is None or item is None or item.sample_id != sample_id:
        raise HTTPException(404, "Sample retention plan not found")
    _validate_retention_release_approval(
        status=item.status, created_by=item.created_by, approved_by=item.approved_by,
        release_requested_by=item.release_requested_by, actor_id=actor.id,
    )
    await _ensure_no_pending_custody_transfer(db, sample.id)
    if item.aliquot_id is not None:
        aliquot = await db.scalar(_locked_sample_aliquot_for_sample_query(sample_id=sample.id, aliquot_id=item.aliquot_id))
        if aliquot is None or aliquot.status != "available":
            raise HTTPException(409, "Retention target aliquot is no longer in laboratory custody")
    now = datetime.now(timezone.utc)
    item.status = "released"
    item.released_by = actor.id
    item.released_at = now
    item.release_approval_evidence = payload.evidence_reference
    db.add(SampleEvent(
        sample_id=sample.id, event_type="retention_released",
        location=item.storage_location,
        notes=f"Retention plan #{item.id} release approved; request reason={item.release_request_reason}; request evidence={item.release_request_evidence}; approval evidence={payload.evidence_reference}",
        actor_user_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="sample.retention_plan.release",
        entity_type="sample_retention_plan", entity_id=str(item.id),
        details={"sample_id": sample.id, "aliquot_id": item.aliquot_id, "release_requested_by": item.release_requested_by, "release_approval_evidence": payload.evidence_reference},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/samples/{sample_id}/retention-plans/{plan_id}/reject-release", response_model=SampleRetentionPlanView)
async def reject_sample_retention_release(
    sample_id: int,
    plan_id: int,
    payload: SampleRetentionReleaseRejection,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(_locked_sample_query(sample_id))
    item = await db.scalar(_locked_sample_retention_plan_query(sample_id=sample_id, plan_id=plan_id))
    if sample is None or item is None or item.sample_id != sample_id:
        raise HTTPException(404, "Sample retention plan not found")
    _validate_retention_release_rejection(
        status=item.status, created_by=item.created_by, approved_by=item.approved_by,
        release_requested_by=item.release_requested_by, actor_id=actor.id,
    )
    item.status = "active"
    db.add(SampleEvent(
        sample_id=sample.id, event_type="retention_release_rejected",
        location=item.storage_location,
        notes=(
            f"Retention plan #{item.id} revision {item.revision} release rejected; "
            f"rejection reason={payload.reason}; prior requester={item.release_requested_by}; "
            f"prior request time={item.release_requested_at.isoformat() if item.release_requested_at else 'unknown'}; "
            f"prior request reason={item.release_request_reason}; "
            f"request evidence={item.release_request_evidence}"
        ),
        actor_user_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="sample.retention_plan.reject_release",
        entity_type="sample_retention_plan", entity_id=str(item.id),
        details={
            "sample_id": sample.id,
            "aliquot_id": item.aliquot_id,
            "revision": item.revision,
            "release_requested_by": item.release_requested_by,
            "release_requested_at": item.release_requested_at.isoformat() if item.release_requested_at else None,
            "release_request_reason": item.release_request_reason,
            "release_request_evidence": item.release_request_evidence,
            "rejection_reason": payload.reason,
        },
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/sample-preparation-methods", response_model=list[SamplePreparationMethodView])
async def list_sample_preparation_methods(
    _: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    rows = await db.scalars(
        select(ControlledDocument).join(
            DocumentVersion,
            (DocumentVersion.document_id == ControlledDocument.id)
            & (DocumentVersion.version == ControlledDocument.current_version)
            & (DocumentVersion.status == "approved"),
        ).where(ControlledDocument.status == "active").order_by(ControlledDocument.document_code)
    )
    return [
        {"id": row.id, "document_code": row.document_code, "title": row.title, "current_version": row.current_version}
        for row in rows.unique().all()
    ]


def _validate_no_whole_sample_lifecycle_reservation(*, has_retention: bool, has_disposition: bool) -> None:
    if has_retention:
        raise HTTPException(409, "A whole-sample retention plan reserves this sample and prevents new testing or aliquot preparation")
    if has_disposition:
        raise HTTPException(409, "A whole-sample disposition request is open and prevents new testing or aliquot preparation")


def _validate_no_untracked_aliquot_allocation(active_aliquot_count: int) -> None:
    if active_aliquot_count < 0:
        raise HTTPException(409, "Sample aliquot allocation data is invalid")
    if active_aliquot_count:
        raise HTTPException(
            409,
            "This test task is linked only to the parent sample; resolve or separately identify all active aliquots before creating or starting it",
        )


def _validate_no_open_reliability_studies_for_task(open_study_count: int) -> None:
    if open_study_count < 0:
        raise HTTPException(409, "Open reliability study count is invalid")
    if open_study_count:
        raise HTTPException(409, "An open reliability study already reserves this sample; ordinary test tasks cannot overlap it")


async def _ensure_no_open_reliability_studies(db: AsyncSession, sample_id: int) -> None:
    open_study_count = int(await db.scalar(select(func.count(LaboratoryReliabilityStudy.id)).where(
        LaboratoryReliabilityStudy.sample_id == sample_id,
        LaboratoryReliabilityStudy.status.in_(["planned", "in_progress", "paused"]),
    )) or 0)
    _validate_no_open_reliability_studies_for_task(open_study_count)


async def _ensure_no_untracked_aliquot_allocation(db: AsyncSession, sample_id: int) -> None:
    active_aliquot_count = int(await db.scalar(select(func.count(SampleAliquot.id)).where(
        SampleAliquot.sample_id == sample_id,
        SampleAliquot.status.notin_(["returned", "disposed"]),
    )) or 0)
    _validate_no_untracked_aliquot_allocation(active_aliquot_count)


async def _ensure_no_whole_sample_lifecycle_reservation(db: AsyncSession, sample_id: int) -> None:
    retention_id = await db.scalar(select(SampleRetentionPlan.id).where(
        SampleRetentionPlan.sample_id == sample_id,
        SampleRetentionPlan.aliquot_id.is_(None),
        SampleRetentionPlan.status.in_(["draft", "active", "release_requested"]),
    ).limit(1))
    disposition_id = await db.scalar(select(SampleDisposition.id).where(
        SampleDisposition.sample_id == sample_id,
        SampleDisposition.aliquot_id.is_(None),
        SampleDisposition.status.in_(["requested", "approved"]),
    ).limit(1))
    _validate_no_whole_sample_lifecycle_reservation(
        has_retention=retention_id is not None,
        has_disposition=disposition_id is not None,
    )


async def _validate_sample_aliquot_method(db: AsyncSession, document_id: int, version: str) -> ControlledDocument:
    document = await db.get(ControlledDocument, document_id)
    if document is None or document.status != "active" or document.current_version != version:
        raise HTTPException(422, "Sample preparation method must be the current active controlled document version")
    method_version = await db.scalar(select(DocumentVersion).where(
        DocumentVersion.document_id == document_id,
        DocumentVersion.version == version,
        DocumentVersion.status == "approved",
    ))
    if method_version is None:
        raise HTTPException(422, "Sample preparation method version must have an approved version record")
    return document


def _validate_aliquot_quantity_capacity(*, sample_quantity: int, allocated_quantity: int, requested_quantity: int) -> None:
    remaining = sample_quantity - allocated_quantity
    if requested_quantity > remaining:
        raise HTTPException(
            409,
            f"Aliquot quantity exceeds unallocated sample quantity ({max(remaining, 0)} pcs remaining)",
        )


@router.post("/samples/{sample_id}/aliquots", response_model=SampleAliquotView, status_code=201)
async def create_sample_aliquot(
    sample_id: int,
    payload: SampleAliquotCreate,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(select(Sample).where(Sample.id == sample_id).with_for_update())
    if sample is None:
        raise HTTPException(404, "Sample not found")
    if sample.receipt_status != "accepted" or sample.status in {"rejected", "quarantined", "destroyed", "returned"}:
        raise HTTPException(409, "Only accepted samples can be prepared into aliquots")
    await _ensure_no_pending_custody_transfer(db, sample.id)
    await _ensure_no_whole_sample_lifecycle_reservation(db, sample.id)
    await _ensure_no_open_test_tasks(db, sample.id)
    if await db.scalar(select(SampleAliquot.id).where(SampleAliquot.aliquot_code == payload.aliquot_code)):
        raise HTTPException(409, "Aliquot code already exists")
    await _validate_sample_aliquot_method(db, payload.preparation_method_document_id, payload.preparation_method_version)
    allocated = await db.scalar(select(func.coalesce(func.sum(SampleAliquot.quantity), 0)).where(SampleAliquot.sample_id == sample.id))
    _validate_aliquot_quantity_capacity(
        sample_quantity=sample.quantity,
        allocated_quantity=int(allocated or 0),
        requested_quantity=payload.quantity,
    )
    item = SampleAliquot(
        sample_id=sample.id,
        prepared_by=actor.id,
        status="draft",
        **payload.model_dump(),
    )
    db.add(item)
    await db.flush()
    db.add(SampleEvent(
        sample_id=sample.id, event_type="aliquot_prepared",
        location=payload.storage_location,
        notes=f"Aliquot {item.aliquot_code} prepared: {item.quantity} {item.unit}; awaiting independent review",
        actor_user_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="sample.aliquot.prepare",
        entity_type="sample_aliquot", entity_id=str(item.id),
        details={"sample_id": sample.id, "aliquot_code": item.aliquot_code, "quantity": item.quantity, "method_document_id": payload.preparation_method_document_id, "method_version": payload.preparation_method_version},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/samples/{sample_id}/aliquots/{aliquot_id}/approve", response_model=SampleAliquotView)
async def approve_sample_aliquot(
    sample_id: int,
    aliquot_id: int,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(_locked_sample_query(sample_id))
    item = await db.scalar(_locked_sample_aliquot_for_sample_query(sample_id=sample_id, aliquot_id=aliquot_id))
    if sample is None or item is None or item.sample_id != sample_id:
        raise HTTPException(404, "Sample aliquot not found")
    if item.status != "draft":
        raise HTTPException(409, "Only draft aliquots can be independently approved")
    if item.prepared_by == actor.id:
        raise HTTPException(403, "The preparer cannot approve their own sample aliquot")
    if sample.receipt_status != "accepted" or sample.status in {"rejected", "quarantined", "destroyed", "returned"}:
        raise HTTPException(409, "Parent sample is not eligible for aliquot approval")
    await _ensure_no_pending_custody_transfer(db, sample.id)
    await _ensure_no_whole_sample_lifecycle_reservation(db, sample.id)
    await _ensure_no_open_test_tasks(db, sample.id)
    await _validate_sample_aliquot_method(db, item.preparation_method_document_id, item.preparation_method_version)
    item.status = "available"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    db.add(SampleEvent(
        sample_id=sample.id, event_type="aliquot_approved",
        location=item.storage_location,
        notes=f"Aliquot {item.aliquot_code} independently approved and available: {item.quantity} {item.unit}; storage={item.storage_location}",
        actor_user_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="sample.aliquot.approve",
        entity_type="sample_aliquot", entity_id=str(item.id),
        details={"sample_id": sample.id, "aliquot_code": item.aliquot_code, "prepared_by": item.prepared_by},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/samples/{sample_id}/aliquots", response_model=list[SampleAliquotView])
async def list_sample_aliquots(
    sample_id: int,
    _: Annotated[User, Depends(require_permission("samples.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(Sample, sample_id) is None:
        raise HTTPException(404, "Sample not found")
    return list((await db.scalars(
        select(SampleAliquot).where(SampleAliquot.sample_id == sample_id).order_by(SampleAliquot.prepared_at.desc(), SampleAliquot.id.desc())
    )).all())


@router.get("/sample-custodians", response_model=list[SampleCustodianView])
async def list_sample_custodians(
    _: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    users = await db.scalars(select(User).where(User.is_active.is_(True)).order_by(User.full_name, User.id))
    return [{"id": user.id, "username": user.username, "full_name": user.full_name} for user in users]


@router.post("/samples/{sample_id}/custody-transfers", response_model=SampleCustodyTransferView, status_code=201)
async def create_sample_custody_transfer(
    sample_id: int,
    payload: SampleCustodyTransferCreate,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(select(Sample).where(Sample.id == sample_id).with_for_update())
    if sample is None:
        raise HTTPException(404, "Sample not found")
    if sample.receipt_status != "accepted" or sample.status in {"rejected", "quarantined", "destroyed", "returned"}:
        raise HTTPException(409, "Only accepted samples in laboratory custody can be transferred")
    await _ensure_no_open_sample_tasks(db, sample.id)
    if payload.recipient_user_id == actor.id:
        raise HTTPException(422, "Sender and recipient must be different people")
    recipient = await db.get(User, payload.recipient_user_id)
    if recipient is None or not recipient.is_active:
        raise HTTPException(422, "The receiving staff member must be an active laboratory user")
    pending = await db.scalar(select(SampleCustodyTransfer.id).where(
        SampleCustodyTransfer.sample_id == sample.id,
        SampleCustodyTransfer.status == "pending",
    ).limit(1))
    if pending is not None:
        raise HTTPException(409, "A custody transfer is already awaiting confirmation")
    _validate_custody_transfer_source(sample.current_location, payload.from_location)
    if not sample.current_location:
        # The first documented handover establishes the initial physical location.
        sample.current_location = payload.from_location
    item = SampleCustodyTransfer(
        sample_id=sample.id,
        sender_user_id=actor.id,
        status="pending",
        **payload.model_dump(),
    )
    db.add(item)
    await db.flush()
    db.add(SampleEvent(
        sample_id=sample.id, event_type="custody_transfer_dispatched",
        location=payload.from_location,
        notes=f"Custody transfer #{item.id} dispatched to user #{recipient.id}; awaiting recipient confirmation",
        actor_user_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="sample.custody_transfer.dispatch",
        entity_type="sample", entity_id=str(sample.id),
        details={"transfer_id": item.id, "from_location": payload.from_location, "to_location": payload.to_location, "recipient_user_id": recipient.id},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/samples/{sample_id}/custody-transfers/{transfer_id}/confirm", response_model=SampleCustodyTransferView)
async def confirm_sample_custody_transfer(
    sample_id: int,
    transfer_id: int,
    payload: SampleCustodyTransferDecision,
    actor: Annotated[User, Depends(require_permission("samples.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(_locked_sample_query(sample_id))
    item = await db.scalar(_locked_sample_custody_transfer_query(sample_id=sample_id, transfer_id=transfer_id))
    if sample is None or item is None or item.sample_id != sample_id:
        raise HTTPException(404, "Sample custody transfer not found")
    if item.status != "pending":
        raise HTTPException(409, "Only pending custody transfers can be confirmed")
    recipient = await db.get(User, item.recipient_user_id, with_for_update=True)
    _validate_custody_transfer_recipient(
        recipient_active=bool(recipient and recipient.is_active),
        recipient_user_id=item.recipient_user_id,
        actor_id=actor.id,
    )
    if item.sender_user_id == actor.id:
        raise HTTPException(403, "The sender cannot confirm their own custody transfer")
    if payload.decision == "accepted":
        _validate_custody_transfer_source(sample.current_location, item.from_location)
        item.status = "accepted"
        sample.current_location = item.to_location
        event_type = "custody_transfer_accepted"
        event_location = item.to_location
    else:
        item.status = "rejected"
        event_type = "custody_transfer_rejected"
        event_location = item.from_location
    item.received_condition = payload.received_condition
    item.decision_notes = payload.decision_notes
    item.confirmed_at = datetime.now(timezone.utc)
    db.add(SampleEvent(
        sample_id=sample.id, event_type=event_type, location=event_location,
        notes=f"Custody transfer #{item.id}: {item.status}; received condition: {payload.received_condition}; notes: {payload.decision_notes or ''}",
        actor_user_id=actor.id,
    ))
    await write_audit(
        db, actor_user_id=actor.id, action=f"sample.custody_transfer.{item.status}",
        entity_type="sample", entity_id=str(sample.id),
        details={"transfer_id": item.id, "decision": item.status, "received_condition": payload.received_condition, "decision_notes": payload.decision_notes, "current_location": sample.current_location},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/samples/{sample_id}/custody-transfers", response_model=list[SampleCustodyTransferView])
async def list_sample_custody_transfers(
    sample_id: int,
    _: Annotated[User, Depends(require_permission("samples.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(Sample, sample_id) is None:
        raise HTTPException(404, "Sample not found")
    return list((await db.scalars(
        select(SampleCustodyTransfer).where(SampleCustodyTransfer.sample_id == sample_id).order_by(SampleCustodyTransfer.created_at.desc(), SampleCustodyTransfer.id.desc())
    )).all())


@router.post("/samples/{sample_id}/events", response_model=SampleEventView, status_code=201)
async def add_sample_event(sample_id: int, payload: SampleEventCreate, actor: Annotated[User, Depends(require_permission("samples.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    sample = await db.get(Sample, sample_id)
    if sample is None:
        raise HTTPException(404, "Sample not found")
    # Timeline entries are append-only evidence. They must never mutate the sample
    # lifecycle state; receipt, custody, testing and return workflows own those transitions.
    item = SampleEvent(sample_id=sample.id, actor_user_id=actor.id, **payload.model_dump())
    db.add(item)
    await write_audit(db, actor_user_id=actor.id, action="sample.event", entity_type="sample", entity_id=str(sample.id), details=payload.model_dump())
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/samples/{sample_id}/events", response_model=list[SampleEventView])
async def sample_events(sample_id: int, _: Annotated[User, Depends(require_permission("samples.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(Sample, sample_id) is None:
        raise HTTPException(404, "Sample not found")
    return list((await db.scalars(select(SampleEvent).where(SampleEvent.sample_id == sample_id).order_by(SampleEvent.occurred_at))).all())


async def _sample_history_page(db: AsyncSession, sample_id: int, model, ordering: tuple, limit: int, offset: int):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be between 1 and 500 and offset must be non-negative")
    if await db.get(Sample, sample_id) is None:
        raise HTTPException(404, "Sample not found")
    filtered = select(model).where(model.sample_id == sample_id)
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    query = filtered.order_by(*ordering).offset(offset).limit(limit)
    items = list((await db.scalars(query)).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


@router.get("/samples/{sample_id}/events/paged")
async def sample_events_paged(
    sample_id: int,
    _: Annotated[User, Depends(require_permission("samples.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    return await _sample_history_page(db, sample_id, SampleEvent, (SampleEvent.occurred_at.asc(), SampleEvent.id.asc()), limit, offset)


@router.get("/samples/{sample_id}/custody-transfers/paged")
async def list_sample_custody_transfers_paged(
    sample_id: int,
    _: Annotated[User, Depends(require_permission("samples.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    return await _sample_history_page(db, sample_id, SampleCustodyTransfer, (SampleCustodyTransfer.created_at.desc(), SampleCustodyTransfer.id.desc()), limit, offset)


@router.get("/samples/{sample_id}/aliquots/paged")
async def list_sample_aliquots_paged(
    sample_id: int,
    _: Annotated[User, Depends(require_permission("samples.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    return await _sample_history_page(db, sample_id, SampleAliquot, (SampleAliquot.prepared_at.desc(), SampleAliquot.id.desc()), limit, offset)


@router.get("/samples/{sample_id}/dispositions/paged")
async def list_sample_dispositions_paged(
    sample_id: int,
    _: Annotated[User, Depends(require_permission("samples.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    return await _sample_history_page(db, sample_id, SampleDisposition, (SampleDisposition.requested_at.desc(), SampleDisposition.id.desc()), limit, offset)


@router.get("/samples/{sample_id}/retention-plans/paged")
async def list_sample_retention_plans_paged(
    sample_id: int,
    _: Annotated[User, Depends(require_permission("samples.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    return await _sample_history_page(db, sample_id, SampleRetentionPlan, (SampleRetentionPlan.aliquot_id.asc(), SampleRetentionPlan.revision.desc(), SampleRetentionPlan.id.desc()), limit, offset)


@router.post("/documents", response_model=DocumentView, status_code=201)
async def create_document(payload: DocumentCreate, actor: Annotated[User, Depends(require_permission("documents.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    # Controlled documents must enter the lifecycle in draft; the ORM's safety guard rejects implicit active status.
    item = ControlledDocument(**payload.model_dump(), status="draft", created_by=actor.id)
    db.add(item)
    await db.flush()
    db.add(DocumentVersion(document_id=item.id, version=item.current_version, change_summary="Initial version", status="draft", created_by=actor.id))
    await write_audit(db, actor_user_id=actor.id, action="document.create", entity_type="document", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item



@router.post("/documents/{document_id}/versions/{version_id}/file", status_code=201)
async def upload_document_version_file(
    document_id: int,
    version_id: int,
    file: Annotated[UploadFile, File(...)],
    actor: Annotated[User, Depends(require_permission("documents.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    document = await db.scalar(select(ControlledDocument).where(
        ControlledDocument.id == document_id
    ).with_for_update())
    if document is None:
        raise HTTPException(404, "Controlled document not found")
    version = await db.scalar(select(DocumentVersion).where(
        DocumentVersion.id == version_id,
        DocumentVersion.document_id == document_id,
    ).with_for_update())
    if version is None:
        raise HTTPException(404, "Controlled document version not found")
    if version.status != "draft" or document.current_version != version.version:
        raise HTTPException(409, "A file can only be attached to the current draft version")
    existing = await db.scalar(select(DocumentVersionFile.id).where(
        DocumentVersionFile.document_version_id == version.id
    ).limit(1))
    if existing is not None:
        raise HTTPException(409, "This document version already has an archived file")
    file_name = file.filename or ""
    if (not file_name or len(file_name) > 255 or Path(file_name).name != file_name
        or "/" in file_name or chr(92) in file_name or not file_name.lower().endswith(".pdf")):
        raise HTTPException(422, "Controlled document must be uploaded as a PDF with a plain filename")
    root = Path(settings.attachment_storage_root).expanduser().resolve() / "controlled-documents"
    root.mkdir(parents=True, exist_ok=True)
    storage_key = uuid.uuid4().hex
    destination = root / storage_key
    digest = hashlib.sha256()
    size_bytes = 0
    committed = False
    try:
        with destination.open("xb") as output:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size_bytes += len(chunk)
                if size_bytes > settings.attachment_max_bytes:
                    raise HTTPException(413, "Controlled document exceeds the configured attachment size limit")
                digest.update(chunk)
                output.write(chunk)
        with destination.open("rb") as archived:
            if archived.read(5) != b"%PDF-":
                raise HTTPException(422, "Uploaded controlled document is not a valid PDF file")
        if size_bytes <= 0:
            raise HTTPException(422, "Controlled document file is empty")
        item = DocumentVersionFile(
            document_version_id=version.id, storage_key=storage_key,
            file_name=file_name, content_type="application/pdf",
            size_bytes=size_bytes, sha256=digest.hexdigest(), uploaded_by=actor.id,
        )
        db.add(item)
        await db.flush()
        await write_audit(
            db, actor_user_id=actor.id, action="document.version.file_upload",
            entity_type="document_version_file", entity_id=str(item.id),
            details={"document_id": document_id, "version_id": version.id,
                     "version": version.version, "file_name": file_name,
                     "size_bytes": size_bytes, "sha256": item.sha256},
        )
        await db.commit()
        committed = True
        await db.refresh(item)
        return {
            "id": item.id, "document_version_id": item.document_version_id,
            "file_name": item.file_name, "content_type": item.content_type,
            "size_bytes": item.size_bytes, "sha256": item.sha256,
            "uploaded_by": item.uploaded_by, "uploaded_at": item.uploaded_at,
        }
    except Exception:
        if not committed:
            await db.rollback()
            destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


def _verify_document_version_archive(archive: DocumentVersionFile, *, storage_root: Path) -> Path:
    """Verify archive metadata, containment, size and digest before serving a controlled PDF."""
    if (
        not isinstance(archive.storage_key, str) or len(archive.storage_key) != 32
        or any(ch not in "0123456789abcdef" for ch in archive.storage_key)
        or type(archive.size_bytes) is not int or archive.size_bytes <= 0
        or archive.content_type != "application/pdf"
        or not isinstance(archive.sha256, str) or len(archive.sha256) != 64
        or any(ch not in "0123456789abcdef" for ch in archive.sha256)
    ):
        raise HTTPException(409, "Controlled document archive metadata is invalid")
    try:
        root = (storage_root.expanduser().resolve() / "controlled-documents").resolve()
        archived = (root / archive.storage_key).resolve()
        if archived.parent != root or not archived.is_file():
            raise HTTPException(409, "Controlled document archive is missing or outside its storage area")
        if archived.stat().st_size != archive.size_bytes:
            raise HTTPException(409, "Controlled document archive size does not match its recorded evidence")
        digest = hashlib.sha256()
        with archived.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        if digest.hexdigest() != archive.sha256:
            raise HTTPException(409, "Controlled document archive failed its SHA-256 integrity check")
        return archived
    except HTTPException:
        raise
    except (OSError, ValueError, TypeError):
        raise HTTPException(409, "Controlled document archive could not be verified")


@router.get("/documents/{document_id}/versions/{version_id}/file")
async def download_document_version_file(
    document_id: int,
    version_id: int,
    _: Annotated[User, Depends(require_permission("documents.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    version = await db.scalar(select(DocumentVersion).where(
        DocumentVersion.id == version_id,
        DocumentVersion.document_id == document_id,
    ))
    if version is None:
        raise HTTPException(404, "Controlled document version not found")
    archive = await db.scalar(select(DocumentVersionFile).where(
        DocumentVersionFile.document_version_id == version.id
    ))
    if archive is None:
        raise HTTPException(404, "No file is archived for this controlled document version")
    archived = _verify_document_version_archive(archive, storage_root=Path(settings.attachment_storage_root))
    await write_audit(
        db, actor_user_id=_.id, action="document.version.file_download",
        entity_type="document_version_file", entity_id=str(archive.id),
        details={"document_id": document_id, "version_id": version.id, "filename": archive.file_name, "media_type": "application/pdf", "sha256": archive.sha256},
    )
    await db.commit()
    return FileResponse(archived, media_type="application/pdf", filename=archive.file_name)


@router.get("/documents", response_model=list[DocumentView])
async def list_documents(_: Annotated[User, Depends(require_permission("documents.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(ControlledDocument).order_by(ControlledDocument.id.desc()))).all())




def _validate_controlled_document_version_change_allowed(document_status: str) -> None:
    """Keep obsolete controlled documents terminal at the API boundary as well as in the database."""
    if document_status == "obsolete":
        raise HTTPException(409, "Obsolete controlled documents cannot receive new versions or be reactivated")

def _validate_document_version_archive_for_approval(has_archive: bool) -> None:
    if not has_archive:
        raise HTTPException(409, "A controlled document PDF must be archived before the version can be approved")


def _validate_document_version_approval(*, document_current_version: str, version: str,
                                       version_status: str, created_by: int, actor_id: int) -> None:
    if version_status != "draft":
        raise HTTPException(409, "Only draft controlled document versions can be approved")
    if version != document_current_version:
        raise HTTPException(409, "Only the current controlled document version can be approved")
    if actor_id == created_by:
        raise HTTPException(403, "Document author cannot independently approve the controlled version")


@router.post("/documents/{document_id}/versions", response_model=DocumentVersionView, status_code=201)
async def add_document_version(document_id: int, payload: DocumentVersionCreate, actor: Annotated[User, Depends(require_permission("documents.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    document = await db.scalar(select(ControlledDocument).where(ControlledDocument.id == document_id).with_for_update())
    if document is None:
        raise HTTPException(404, "Document not found")
    _validate_controlled_document_version_change_allowed(document.status)
    pending_retirement = await db.scalar(
        select(DocumentRetirementRequest.id).where(
            DocumentRetirementRequest.document_id == document.id,
            DocumentRetirementRequest.status == "pending",
        ).limit(1)
    )
    if pending_retirement is not None:
        raise HTTPException(409, "A new version cannot be created while a document retirement request is pending")
    duplicate_version = await db.scalar(select(DocumentVersion.id).where(
        DocumentVersion.document_id == document.id,
        DocumentVersion.version == payload.version,
    ).limit(1))
    if duplicate_version is not None:
        raise HTTPException(409, "This controlled document version already exists")
    item = DocumentVersion(document_id=document.id, created_by=actor.id, **payload.model_dump())
    document.current_version = payload.version
    document.status = "draft"
    db.add(item)
    await write_audit(db, actor_user_id=actor.id, action="document.version.create", entity_type="document", entity_id=str(document.id), details={"version": payload.version})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/documents/{document_id}/versions/{version_id}/approve", response_model=DocumentVersionView)
async def approve_document_version(document_id: int, version_id: int, actor: Annotated[User, Depends(require_permission("documents.approve"))], db: Annotated[AsyncSession, Depends(get_db)]):
    # Lock the parent first, matching version creation and required-reading assignment.
    # A single lock order prevents deadlocks when concurrent lifecycle operations target
    # the same controlled document and one of its versions.
    document = await db.scalar(select(ControlledDocument).where(ControlledDocument.id == document_id).with_for_update())
    if document is None:
        raise HTTPException(404, "Document version not found")
    _validate_controlled_document_version_change_allowed(document.status)
    item = await db.scalar(select(DocumentVersion).where(
        DocumentVersion.id == version_id,
        DocumentVersion.document_id == document_id,
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Document version not found")
    _validate_document_version_approval(
        document_current_version=document.current_version,
        version=item.version,
        version_status=item.status,
        created_by=item.created_by,
        actor_id=actor.id,
    )
    item.status = "approved"
    item.approved_by = actor.id
    # Use the database clock because the immutable PostgreSQL guard rejects future approval timestamps.
    item.approved_at = await db.scalar(select(func.now()))
    document.status = "active"
    await write_audit(db, actor_user_id=actor.id, action="document.version.approve", entity_type="document_version", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/documents/{document_id}/versions", response_model=list[DocumentVersionView])
async def document_versions(document_id: int, _: Annotated[User, Depends(require_permission("documents.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(ControlledDocument, document_id) is None:
        raise HTTPException(404, "Document not found")
    return list((await db.scalars(select(DocumentVersion).where(DocumentVersion.document_id == document_id).order_by(DocumentVersion.id.desc()))).all())



@router.post(
    "/documents/{document_id}/retirement-requests",
    response_model=DocumentRetirementRequestView,
    status_code=201,
)
async def create_document_retirement_request(
    document_id: int,
    payload: DocumentRetirementRequestCreate,
    actor: Annotated[User, Depends(require_permission("documents.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    lock_ids = sorted({document_id, payload.replacement_document_id} - {None})
    locked_documents = list(await db.scalars(
        select(ControlledDocument)
        .where(ControlledDocument.id.in_(lock_ids))
        .order_by(ControlledDocument.id)
        .with_for_update()
    ))
    documents_by_id = {item.id: item for item in locked_documents}
    document = documents_by_id.get(document_id)
    if document is None:
        raise HTTPException(404, "Controlled document not found")
    if document.status != "active":
        raise HTTPException(409, "Only an active controlled document can be submitted for retirement")
    pending = await db.scalar(
        select(DocumentRetirementRequest.id).where(
            DocumentRetirementRequest.document_id == document_id,
            DocumentRetirementRequest.status == "pending",
        ).limit(1)
    )
    if pending is not None:
        raise HTTPException(409, "A retirement request is already pending for this controlled document")
    if payload.replacement_document_id is not None:
        replacement = documents_by_id.get(payload.replacement_document_id)
        if replacement is None or replacement.status != "active":
            raise HTTPException(409, "Replacement controlled document must exist and be active")
    item = DocumentRetirementRequest(
        document_id=document_id,
        reason=payload.reason,
        replacement_document_id=payload.replacement_document_id,
        requested_by=actor.id,
        requested_at=datetime.now(timezone.utc),
        status="pending",
    )
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="document.retirement.request",
        entity_type="document_retirement_request", entity_id=str(item.id),
        details={
            "document_id": document.id, "document_code": document.document_code,
            "reason": item.reason, "replacement_document_id": item.replacement_document_id,
        },
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get(
    "/documents/{document_id}/retirement-requests",
    response_model=list[DocumentRetirementRequestView],
)
async def list_document_retirement_requests(
    document_id: int,
    _: Annotated[User, Depends(require_permission("documents.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(ControlledDocument, document_id) is None:
        raise HTTPException(404, "Controlled document not found")
    return list((await db.scalars(
        select(DocumentRetirementRequest)
        .where(DocumentRetirementRequest.document_id == document_id)
        .order_by(DocumentRetirementRequest.requested_at.desc())
    )).all())


async def _decide_document_retirement_request(
    *, document_id: int, request_id: int, actor: User,
    payload: DocumentRetirementDecision, db: AsyncSession, decision: str,
):
    request_snapshot = await db.get(DocumentRetirementRequest, request_id)
    if request_snapshot is None or request_snapshot.document_id != document_id:
        raise HTTPException(404, "Document retirement request not found")
    lock_ids = sorted({document_id, request_snapshot.replacement_document_id} - {None})
    locked_documents = list(await db.scalars(
        select(ControlledDocument)
        .where(ControlledDocument.id.in_(lock_ids))
        .order_by(ControlledDocument.id)
        .with_for_update()
    ))
    documents_by_id = {row.id: row for row in locked_documents}
    document = documents_by_id.get(document_id)
    if document is None:
        raise HTTPException(404, "Controlled document not found")
    item = await db.scalar(
        select(DocumentRetirementRequest).where(
            DocumentRetirementRequest.id == request_id,
            DocumentRetirementRequest.document_id == document_id,
        ).with_for_update()
    )
    if item is None:
        raise HTTPException(404, "Document retirement request not found")
    if item.status != "pending":
        raise HTTPException(409, "Only a pending retirement request can be decided")
    if item.requested_by == actor.id:
        raise HTTPException(403, "The retirement requester cannot approve or reject their own request")
    if document.status != "active":
        raise HTTPException(409, "Only an active controlled document can receive a retirement decision")
    if decision == "approved":
        open_task_id = await db.scalar(
            select(TestTask.id)
            .join(TestTemplate, TestTemplate.id == TestTask.template_id)
            .where(
                TestTemplate.method_document_id == document.id,
                TestTask.status.in_({"planned", "in_progress"}),
            )
            .limit(1)
        )
        _validate_document_retirement_has_no_open_tasks(open_task_exists=open_task_id is not None)
        if item.replacement_document_id is not None:
            replacement = documents_by_id.get(item.replacement_document_id)
            if replacement is None or replacement.status != "active":
                raise HTTPException(409, "Replacement controlled document must remain active at approval")
    item.status = decision
    item.decided_by = actor.id
    item.decided_at = datetime.now(timezone.utc)
    item.decision_notes = payload.decision_notes
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id,
        action=f"document.retirement.{decision}",
        entity_type="document_retirement_request", entity_id=str(item.id),
        details={
            "document_id": document.id, "document_code": document.document_code,
            "requested_by": item.requested_by, "decided_by": actor.id,
            "replacement_document_id": item.replacement_document_id,
            "decision_notes": item.decision_notes,
        },
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post(
    "/documents/{document_id}/retirement-requests/{request_id}/approve",
    response_model=DocumentRetirementRequestView,
)
async def approve_document_retirement_request(
    document_id: int,
    request_id: int,
    payload: DocumentRetirementDecision,
    actor: Annotated[User, Depends(require_permission("documents.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await _decide_document_retirement_request(
        document_id=document_id, request_id=request_id, actor=actor,
        payload=payload, db=db, decision="approved",
    )


@router.post(
    "/documents/{document_id}/retirement-requests/{request_id}/reject",
    response_model=DocumentRetirementRequestView,
)
async def reject_document_retirement_request(
    document_id: int,
    request_id: int,
    payload: DocumentRetirementDecision,
    actor: Annotated[User, Depends(require_permission("documents.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return await _decide_document_retirement_request(
        document_id=document_id, request_id=request_id, actor=actor,
        payload=payload, db=db, decision="rejected",
    )


@router.post("/equipment", response_model=EquipmentView, status_code=201)
async def create_equipment(payload: EquipmentCreate, actor: Annotated[User, Depends(require_permission("equipment.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = Equipment(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="equipment.create", entity_type="equipment", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/equipment", response_model=list[EquipmentView])
async def list_equipment(_: Annotated[User, Depends(require_permission("equipment.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(Equipment).order_by(Equipment.id.desc()))).all())


def _validate_equipment_status_transition(*, old_status: str, new_status: str, active_usage_id: int | None = None) -> None:
    if old_status == "retired" and new_status != "retired":
        raise HTTPException(409, "Retired equipment cannot be reactivated")
    if old_status == "out_of_service" and new_status not in {"out_of_service", "retired"}:
        raise HTTPException(409, "Out-of-service equipment must pass the controlled return-to-service workflow before use")
    if new_status == "in_use" and old_status != "in_use":
        raise HTTPException(409, "Equipment in-use status is managed automatically by test task execution")
    if old_status == "in_use" and new_status != "in_use" and active_usage_id is not None:
        raise HTTPException(409, "Equipment with an active task usage record cannot be manually released")
    if active_usage_id is not None and new_status in {"out_of_service", "retired"}:
        raise HTTPException(409, "Equipment cannot be taken out of service or retired while an active test task is using it; complete or cancel the task first")


def _equipment_status_after_task_usage_close(*, current_status: str, end_status: str) -> str:
    """Release only equipment still marked in-use; never repair a broken status invariant implicitly."""
    if current_status == "in_use":
        return "available"
    if current_status == "out_of_service" and end_status == "cancelled":
        return "out_of_service"
    raise HTTPException(409, "Equipment status is inconsistent with the active task usage record")


async def _close_equipment_task_usage(db: AsyncSession, *, task: TestTask, actor: User, ended_at: datetime, end_status: str) -> dict | None:
    if task.equipment_id is None:
        return None
    equipment = await db.scalar(_locked_equipment_query(task.equipment_id))
    if equipment is None:
        raise HTTPException(409, "Assigned equipment no longer exists")
    usage = await db.scalar(select(EquipmentUsageRecord).where(
        EquipmentUsageRecord.task_id == task.id,
        EquipmentUsageRecord.equipment_id == task.equipment_id,
    ).with_for_update())
    if usage is None or usage.ended_at is not None:
        raise HTTPException(409, "An open equipment usage record is required to close this equipment task")
    if usage.operator_user_id != actor.id:
        raise HTTPException(409, "Equipment usage operator does not match the task executor")
    previous_status = equipment.status
    next_status = _equipment_status_after_task_usage_close(
        current_status=previous_status, end_status=end_status,
    )
    usage.ended_at = ended_at
    usage.end_status = end_status
    equipment.status = next_status
    return {
        "equipment_id": equipment.id,
        "equipment_status_before": previous_status,
        "equipment_status_after": equipment.status,
        "usage_record_id": usage.id,
        "usage_end_status": end_status,
    }


@router.patch("/equipment/{equipment_id}/status", response_model=EquipmentView)
async def set_equipment_status(equipment_id: int, payload: EquipmentStatusUpdate, actor: Annotated[User, Depends(require_permission("equipment.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.scalar(select(Equipment).where(Equipment.id == equipment_id).with_for_update())
    if item is None:
        raise HTTPException(404, "Equipment not found")
    old_status = item.status
    active_usage_id = None
    if payload.status != old_status and (
        payload.status in {"out_of_service", "retired"} or old_status == "in_use"
    ):
        active_usage_id = await db.scalar(_active_equipment_usage_query(item.id))
    _validate_equipment_status_transition(
        old_status=old_status, new_status=payload.status, active_usage_id=active_usage_id,
    )
    item.status = payload.status
    if payload.notes:
        item.notes = payload.notes
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.status",
        entity_type="equipment", entity_id=str(item.id),
        details={
            "old": old_status, "new": item.status, "notes": payload.notes,
            "active_usage_id_at_transition": active_usage_id,
        },
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/test-templates", response_model=TemplateView, status_code=201)
async def create_template(payload: TemplateCreate, actor: Annotated[User, Depends(require_permission("templates.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    method_document_id = payload.method_document_id
    if method_document_id is not None:
        doc = await db.scalar(select(ControlledDocument).where(
            ControlledDocument.id == method_document_id,
        ).with_for_update())
        if doc is None:
            raise HTTPException(422, "Referenced controlled method does not exist")
        document_version = await db.scalar(select(DocumentVersion).where(
            DocumentVersion.document_id == doc.id,
            DocumentVersion.version == doc.current_version,
        ).with_for_update())
        _validate_template_method_revision_for_creation(
            document_status=doc.status, current_version=doc.current_version,
            requested_version=payload.method_version,
            document_version_status=document_version.status if document_version else None,
        )
    item = TestTemplate(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="template.create",
        entity_type="test_template", entity_id=str(item.id),
        details={
            "method_document_id": method_document_id,
            "method_version": item.method_version,
            "test_type": item.test_type,
        },
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/test-templates", response_model=list[TemplateView])
async def list_templates(_: Annotated[User, Depends(require_permission("templates.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(TestTemplate).order_by(TestTemplate.id.desc()))).all())


@router.post("/tasks", response_model=TaskView, status_code=201)
async def create_task(payload: TaskCreate, actor: Annotated[User, Depends(require_permission("tasks.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    sample = await db.scalar(_locked_sample_query(payload.sample_id))
    template = await db.scalar(select(TestTemplate).where(TestTemplate.id == payload.template_id).with_for_update())
    if sample is None or template is None or not template.is_active:
        raise HTTPException(422, "Sample and active test template are required")
    if sample.receipt_status != "accepted" or sample.status not in {"accepted_for_testing", "in_testing"}:
        raise HTTPException(409, "Sample must remain accepted and in laboratory custody before a test task can be created")
    if template.method_document_id is None:
        raise HTTPException(409, "A controlled method document must be linked before creating a test task")
    method_document = await db.scalar(
        select(ControlledDocument)
        .where(ControlledDocument.id == template.method_document_id)
        .with_for_update()
    )
    if method_document is None:
        raise HTTPException(409, "The test template's controlled method document does not exist")
    payload.method_version = _validate_task_method_document_for_creation(
        document_status=method_document.status,
        task_version=payload.method_version,
        template_version=template.method_version,
        current_version=method_document.current_version,
    )
    await _ensure_no_pending_custody_transfer(db, sample.id)
    await _ensure_no_whole_sample_lifecycle_reservation(db, sample.id)
    await _ensure_no_open_reliability_studies(db, sample.id)
    await _ensure_no_untracked_aliquot_allocation(db, sample.id)
    if payload.external_due_at is not None and payload.external_provider_id is None:
        raise HTTPException(422, "An external delivery deadline can only be set for an outsourced task")
    if payload.external_due_at is not None and payload.external_due_at.tzinfo is None:
        payload.external_due_at = payload.external_due_at.replace(tzinfo=timezone.utc)
    if payload.assigned_to is not None:
        assignee = await db.scalar(select(User).where(User.id == payload.assigned_to).with_for_update())
        _validate_task_assignee_active(
            assigned_to=payload.assigned_to,
            person_exists=assignee is not None,
            person_active=bool(assignee.is_active) if assignee is not None else False,
        )
        if payload.external_provider_id is None:
            await _require_task_executor_authorization(
                db, actor_id=payload.assigned_to, template=template,
                method_document=method_document, at=datetime.now(timezone.utc),
            )
    if payload.external_provider_id is not None:
        provider = await db.scalar(select(LaboratoryExternalProvider).where(LaboratoryExternalProvider.id == payload.external_provider_id).with_for_update())
        if provider is None:
            raise HTTPException(404, "External test provider not found")
        latest_evaluation = await db.scalar(select(LaboratoryExternalProviderEvaluation).where(
            LaboratoryExternalProviderEvaluation.provider_id == provider.id
        ).order_by(LaboratoryExternalProviderEvaluation.evaluation_date.desc(), LaboratoryExternalProviderEvaluation.id.desc()).limit(1))
        _validate_external_provider_for_task(
            provider.status, latest_evaluation.result if latest_evaluation else None,
            latest_evaluation.next_review_date if latest_evaluation else None,
        )
    if payload.equipment_id is not None:
        equipment = await db.scalar(_locked_equipment_query(payload.equipment_id))
        now = datetime.now(timezone.utc)
        if equipment is None:
            raise HTTPException(409, "Equipment is unavailable")
        _validate_equipment_available_for_testing(
            status=equipment.status, calibration_due_at=equipment.calibration_due_at,
            maintenance_due_at=equipment.maintenance_due_at, now=now,
        )
        await _ensure_no_pending_equipment_calibration_impact(db, equipment.id)
    item = TestTask(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="task.create", entity_type="test_task", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/tasks/{task_id}/reassign", response_model=TaskView)
async def reassign_task(
    task_id: int,
    payload: TaskReassign,
    actor: Annotated[User, Depends(require_permission("tasks.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(TestTask).where(TestTask.id == task_id).with_for_update())
    if item is None:
        raise HTTPException(404, "Task not found")
    _validate_task_reassignment_state(status=item.status, started_at=item.started_at)
    previous_assignee = item.assigned_to
    if previous_assignee == payload.assigned_to:
        raise HTTPException(409, "The new assignee must differ from the current assignee")
    if payload.assigned_to is not None:
        assignee = await db.scalar(select(User).where(User.id == payload.assigned_to).with_for_update())
        _validate_task_assignee_active(
            assigned_to=payload.assigned_to,
            person_exists=assignee is not None,
            person_active=bool(assignee.is_active) if assignee is not None else False,
        )
        if item.external_provider_id is None:
            template = await db.scalar(select(TestTemplate).where(TestTemplate.id == item.template_id).with_for_update())
            if template is None or not template.is_active or template.method_document_id is None:
                raise HTTPException(409, "An active controlled test template and method are required for reassignment")
            method_document = await db.get(ControlledDocument, template.method_document_id)
            if method_document is None or method_document.status != "active":
                raise HTTPException(409, "The reassigned task's controlled method is not active")
            await _require_task_executor_authorization(
                db, actor_id=payload.assigned_to, template=template,
                method_document=method_document, at=datetime.now(timezone.utc),
            )
    item.assigned_to = payload.assigned_to
    await write_audit(
        db, actor_user_id=actor.id, action="task.reassign",
        entity_type="test_task", entity_id=str(item.id),
        details={
            "task_code": item.task_code,
            "previous_assigned_to": previous_assignee,
            "new_assigned_to": payload.assigned_to,
            "reason": payload.reason,
            "status": item.status,
        },
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/tasks/execution-risk-review")
async def review_in_progress_task_execution_risks(
    _: Annotated[User, Depends(require_permission("tasks.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Read-only review of in-progress tasks whose personnel eligibility needs attention."""
    rows = (await db.execute(
        select(TestTask, User, TestTemplate, ControlledDocument)
        .outerjoin(User, User.id == TestTask.assigned_to)
        .outerjoin(TestTemplate, TestTemplate.id == TestTask.template_id)
        .outerjoin(ControlledDocument, ControlledDocument.id == TestTemplate.method_document_id)
        .where(TestTask.status == "in_progress")
        .order_by(TestTask.id)
    )).all()
    now = datetime.now(timezone.utc)
    findings = []
    for task, assignee, template, method_document in rows:
        risks = _task_execution_risk_codes(
            assigned_to=task.assigned_to,
            assignee_active=(assignee.is_active if assignee is not None else None),
            external_provider_id=task.external_provider_id,
        )
        authorization_valid = None
        if task.external_provider_id is None:
            if assignee is None or not assignee.is_active:
                authorization_valid = False
            elif template is None or method_document is None or not method_document.is_active:
                authorization_valid = False
                risks.append("controlled_method_unavailable")
            else:
                try:
                    await _require_task_executor_authorization(
                        db, actor_id=assignee.id, template=template,
                        method_document=method_document, at=now,
                    )
                    authorization_valid = True
                except HTTPException:
                    authorization_valid = False
            if authorization_valid is False:
                risks.append("method_authorization_missing_expired_or_revoked")
            elif authorization_valid is True and "method_authorization_check_required" in risks:
                risks.remove("method_authorization_check_required")
        execution_held = await _task_has_active_supervisor_hold(db, task.id)
        if execution_held:
            risks.append("supervisor_hold_active")
        findings.append({
            "task_id": task.id,
            "task_code": task.task_code,
            "sample_id": task.sample_id,
            "assigned_to": task.assigned_to,
            "assignee_active": bool(assignee and assignee.is_active),
            "external_provider_id": task.external_provider_id,
            "started_at": task.started_at.isoformat() if task.started_at else None,
            "method_code": method_document.document_code if method_document else None,
            "authorization_valid": authorization_valid,
            "execution_held": execution_held,
            "risk_codes": sorted(set(risks)),
            "requires_supervisor_review": bool(risks),
        })
    return {
        "reviewed_at": now.isoformat(),
        "in_progress_count": len(rows),
        "at_risk_count": sum(1 for item in findings if item["requires_supervisor_review"]),
        "items": findings,
    }


@router.get("/tasks", response_model=list[TaskView])
async def list_tasks(_: Annotated[User, Depends(require_permission("tasks.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(TestTask).order_by(TestTask.id.desc()))).all())


@router.post("/tasks/{task_id}/start", response_model=TaskView)
async def start_task(task_id: int, actor: Annotated[User, Depends(require_permission("tasks.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.scalar(select(TestTask).where(TestTask.id == task_id).with_for_update())
    if item is None:
        raise HTTPException(404, "Task not found")
    if item.status != "planned":
        raise HTTPException(409, "Only planned tasks can be started")
    _validate_task_assignee(item.assigned_to, actor.id)
    if item.external_provider_id is not None:
        provider = await db.scalar(select(LaboratoryExternalProvider).where(LaboratoryExternalProvider.id == item.external_provider_id).with_for_update())
        if provider is None:
            raise HTTPException(409, "Assigned external test provider no longer exists")
        latest_evaluation = await db.scalar(select(LaboratoryExternalProviderEvaluation).where(
            LaboratoryExternalProviderEvaluation.provider_id == provider.id
        ).order_by(LaboratoryExternalProviderEvaluation.evaluation_date.desc(), LaboratoryExternalProviderEvaluation.id.desc()).limit(1))
        _validate_external_provider_for_task(
            provider.status, latest_evaluation.result if latest_evaluation else None,
            latest_evaluation.next_review_date if latest_evaluation else None,
        )
    sample = await db.scalar(_locked_sample_query(item.sample_id))
    if sample is None or sample.receipt_status != "accepted" or sample.status not in {"accepted_for_testing", "in_testing"}:
        raise HTTPException(409, "Sample must remain accepted and in laboratory custody before testing")
    await _ensure_no_pending_custody_transfer(db, sample.id)
    await _ensure_no_whole_sample_lifecycle_reservation(db, sample.id)
    await _ensure_no_open_reliability_studies(db, sample.id)
    await _ensure_no_untracked_aliquot_allocation(db, sample.id)
    template = await db.scalar(select(TestTemplate).where(TestTemplate.id == item.template_id).with_for_update())
    if template is None or not template.is_active:
        raise HTTPException(409, "Active test template is required")
    if template.method_document_id is None:
        raise HTTPException(409, "A controlled method document must be linked before starting this task")
    method_document = await db.scalar(select(ControlledDocument).where(ControlledDocument.id == template.method_document_id).with_for_update())
    if method_document is None or method_document.status != "active":
        raise HTTPException(409, "The controlled test method is not active")
    pinned_method_version = _validate_task_method_revision(
        item.method_version, template.method_version, method_document.current_version
    )
    item.method_version = pinned_method_version
    required_validation_family = _method_validation_requirement(template)
    if required_validation_family is not None:
        approved_validation = await db.scalar(_approved_method_validation_query(
            method_document_id=method_document.id,
            method_version=pinned_method_version,
            test_stage=template.test_type,
            product_family=required_validation_family,
        ))
        if approved_validation is None:
            raise HTTPException(409, "This test template requires an approved method verification/validation record for the exact controlled method revision, test stage and product family")
    await _require_task_executor_authorization(
        db, actor_id=actor.id, template=template, method_document=method_document,
        at=datetime.now(timezone.utc),
    )
    now = datetime.now(timezone.utc)
    if _template_requires_equipment(template) and item.equipment_id is None:
        raise HTTPException(409, "This test template requires an assigned, in-calibration equipment item")
    if item.equipment_id:
        equipment = await db.scalar(_locked_equipment_query(item.equipment_id))
        if equipment is None:
            raise HTTPException(409, "Equipment is unavailable, uncalibrated or overdue")
        _validate_equipment_available_for_testing(
            status=equipment.status, calibration_due_at=equipment.calibration_due_at,
            maintenance_due_at=equipment.maintenance_due_at, now=now,
        )
        await _ensure_no_pending_equipment_calibration_impact(db, equipment.id)
        latest_calibration = await db.scalar(
            select(EquipmentCalibration)
            .where(EquipmentCalibration.equipment_id == equipment.id)
            .order_by(EquipmentCalibration.calibrated_at.desc(), EquipmentCalibration.id.desc())
            .limit(1)
            .with_for_update()
        )
        _validate_latest_calibration_for_testing(
            calibration_result=latest_calibration.result if latest_calibration is not None else None,
            calibration_valid_until=latest_calibration.valid_until if latest_calibration is not None else None,
            equipment_calibration_due_at=equipment.calibration_due_at,
            now=now,
        )
        certificate_file = await db.scalar(
            select(EquipmentCalibrationCertificateFile)
            .where(EquipmentCalibrationCertificateFile.calibration_id == latest_calibration.id)
            .with_for_update()
        ) if latest_calibration is not None else None
        _verify_task_calibration_certificate_archive(
            certificate_file,
            storage_root=Path(settings.attachment_storage_root).expanduser().resolve() / "equipment-calibration",
        )
        calibration_snapshot = _equipment_calibration_start_snapshot(
            equipment=equipment, calibration=latest_calibration,
            certificate_file=certificate_file,
        )
        active_usage_id = await db.scalar(_active_equipment_usage_query(item.equipment_id))
        if active_usage_id is not None:
            raise HTTPException(409, "Equipment already has an active task usage record")
    await _require_current_task_environment(db, template, now)
    item.status = "in_progress"
    item.started_at = now
    if item.equipment_id is not None:
        db.add(EquipmentUsageRecord(
            equipment_id=item.equipment_id, task_id=item.id,
            operator_user_id=actor.id, started_at=now,
            purpose=f"Laboratory test task {item.task_code}",
        ))
        equipment.status = "in_use"
    await write_audit(db, actor_user_id=actor.id, action="task.start", entity_type="test_task", entity_id=str(item.id),
        details={
            "equipment_id": item.equipment_id, "started_at": now.isoformat(),
            "equipment_status_after_start": "in_use" if item.equipment_id is not None else None,
            "equipment_calibration_snapshot": calibration_snapshot if item.equipment_id is not None else None,
        })
    await db.commit()
    await db.refresh(item)
    return item



def _validate_task_supervisor_hold_state(*, status_value: str, currently_held: bool, action: str) -> None:
    if status_value != "in_progress":
        raise HTTPException(409, "Supervisor intervention is only available for in-progress tasks")
    if action == "hold" and currently_held:
        raise HTTPException(409, "Task is already under supervisor hold")
    if action == "resume" and not currently_held:
        raise HTTPException(409, "Task is not under supervisor hold")


async def _task_has_active_supervisor_hold(db: AsyncSession, task_id: int) -> bool:
    latest = await db.scalar(
        select(AuditLog).where(
            AuditLog.entity_type == "test_task",
            AuditLog.entity_id == str(task_id),
            AuditLog.action.in_(["task.execution_hold", "task.execution_resume"]),
        ).order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(1)
    )
    return latest is not None and latest.action == "task.execution_hold"


@router.get("/tasks/{task_id}/supervisor-interventions")
async def list_task_supervisor_interventions(
    task_id: int,
    _: Annotated[User, Depends(require_permission("tasks.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(TestTask, task_id)
    if item is None:
        raise HTTPException(404, "Task not found")
    entries = (await db.scalars(
        select(AuditLog).where(
            AuditLog.entity_type == "test_task",
            AuditLog.entity_id == str(task_id),
            AuditLog.action.in_(["task.execution_hold", "task.execution_resume"]),
        ).order_by(AuditLog.created_at, AuditLog.id)
    )).all()
    return [{
        "action": entry.action,
        "actor_user_id": entry.actor_user_id,
        "occurred_at": entry.created_at.isoformat(),
        "details": entry.details,
    } for entry in entries]


@router.post("/tasks/{task_id}/supervisor-hold")
async def place_task_supervisor_hold(
    task_id: int,
    payload: TaskExecutionIntervention,
    actor: Annotated[User, Depends(require_permission("tasks.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(_locked_task_query(task_id))
    if item is None:
        raise HTTPException(404, "Task not found")
    held = await _task_has_active_supervisor_hold(db, item.id)
    _validate_task_supervisor_hold_state(status_value=item.status, currently_held=held, action="hold")
    now = datetime.now(timezone.utc)
    await write_audit(
        db, actor_user_id=actor.id, action="task.execution_hold",
        entity_type="test_task", entity_id=str(item.id),
        details={"task_code": item.task_code, "assigned_to": item.assigned_to,
                 "reason": payload.reason, "held_at": now.isoformat()},
    )
    await db.commit()
    return {"task_id": item.id, "task_code": item.task_code, "status": item.status,
            "execution_held": True, "held_at": now.isoformat(), "reason": payload.reason}


@router.post("/tasks/{task_id}/supervisor-resume")
async def resume_task_after_supervisor_hold(
    task_id: int,
    payload: TaskExecutionIntervention,
    actor: Annotated[User, Depends(require_permission("tasks.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(_locked_task_query(task_id))
    if item is None:
        raise HTTPException(404, "Task not found")
    held = await _task_has_active_supervisor_hold(db, item.id)
    _validate_task_supervisor_hold_state(status_value=item.status, currently_held=held, action="resume")
    if item.assigned_to is None:
        raise HTTPException(409, "A task without an assigned executor cannot resume")
    template = await db.scalar(select(TestTemplate).where(TestTemplate.id == item.template_id).with_for_update())
    if template is None or template.method_document_id is None:
        raise HTTPException(409, "A controlled method is required before task resumption")
    method_document = await db.scalar(select(ControlledDocument).where(
        ControlledDocument.id == template.method_document_id
    ).with_for_update())
    if method_document is None or method_document.status != "active":
        raise HTTPException(409, "The controlled method is not active")
    if item.external_provider_id is None:
        await _require_task_executor_authorization(
            db, actor_id=item.assigned_to, template=template,
            method_document=method_document, at=datetime.now(timezone.utc),
        )
    assignee = await db.get(User, item.assigned_to, with_for_update=True)
    if assignee is None or not assignee.is_active:
        raise HTTPException(409, "The assigned executor is inactive; resolve personnel eligibility before resuming")
    now = datetime.now(timezone.utc)
    await write_audit(
        db, actor_user_id=actor.id, action="task.execution_resume",
        entity_type="test_task", entity_id=str(item.id),
        details={"task_code": item.task_code, "assigned_to": item.assigned_to,
                 "reason": payload.reason, "resumed_at": now.isoformat()},
    )
    await db.commit()
    return {"task_id": item.id, "task_code": item.task_code, "status": item.status,
            "execution_held": False, "resumed_at": now.isoformat(), "reason": payload.reason}


@router.post("/tasks/{task_id}/complete", response_model=TaskView)
async def complete_task(
    task_id: int,
    payload: TaskComplete,
    actor: Annotated[User, Depends(require_permission("tasks.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(TestTask).where(TestTask.id == task_id).with_for_update())
    if item is None:
        raise HTTPException(404, "Task not found")
    if item.status != "in_progress" or item.started_at is None:
        raise HTTPException(409, "Only an in-progress task with a recorded start time can be completed")
    if await _task_has_active_supervisor_hold(db, item.id):
        raise HTTPException(409, "Task is under supervisor hold and cannot be completed")
    _validate_task_assignee(item.assigned_to, actor.id)
    sample = await db.scalar(_locked_sample_query(item.sample_id))
    if sample is None or sample.receipt_status != "accepted" or sample.status not in {"accepted_for_testing", "in_testing"}:
        raise HTTPException(409, "Sample must remain accepted and in laboratory custody when the task is completed")
    now = datetime.now(timezone.utc)
    template = await db.scalar(select(TestTemplate).where(TestTemplate.id == item.template_id).with_for_update())
    if template is None:
        raise HTTPException(409, "The controlled task template no longer exists")
    if template.method_document_id is None or not item.method_version:
        raise HTTPException(409, "The task must retain its controlled method document and pinned revision")
    method_document = await db.scalar(
        select(ControlledDocument)
        .where(ControlledDocument.id == template.method_document_id)
        .with_for_update()
    )
    if method_document is None or method_document.status != "active":
        raise HTTPException(409, "The task's controlled method is no longer active")
    assessment = None
    if method_document.current_version != item.method_version:
        assessment = await db.scalar(select(MethodChangeImpactAssessment).where(
            MethodChangeImpactAssessment.method_document_id == method_document.id,
            MethodChangeImpactAssessment.from_version == item.method_version,
            MethodChangeImpactAssessment.to_version == method_document.current_version,
        ))
    _validate_in_progress_task_method_transition(
        task_method_version=item.method_version,
        current_method_version=method_document.current_version,
        assessment_status=assessment.status if assessment is not None else None,
        disposition=assessment.proposed_disposition if assessment is not None else None,
    )
    # Authorization must remain valid through completion, not merely at task start.
    await _require_task_executor_authorization(
        db, actor_id=actor.id, template=template, method_document=method_document, at=now,
    )
    evidence_ids: list[int] = []
    if item.external_provider_id is not None:
        submission = await db.scalar(select(ExternalTestResultSubmission).where(
            ExternalTestResultSubmission.task_id == item.id,
            ExternalTestResultSubmission.provider_id == item.external_provider_id,
        ).order_by(ExternalTestResultSubmission.received_at.desc(), ExternalTestResultSubmission.id.desc()).limit(1).with_for_update())
        review = await db.scalar(select(ExternalTestResultReview).where(
            ExternalTestResultReview.submission_id == submission.id,
        ).with_for_update()) if submission is not None else None
        _validate_task_completion_requirements(
            external_provider_id=item.external_provider_id,
            internal_result_count=0,
            external_review_decision=review.decision if review is not None else None,
        )
        evidence_ids = [submission.id]
    else:
        records = list((await db.scalars(select(LaboratoryOptocouplerTestRecord).where(
            LaboratoryOptocouplerTestRecord.task_id == item.id,
        ).order_by(LaboratoryOptocouplerTestRecord.measured_at, LaboratoryOptocouplerTestRecord.id).with_for_update())).all())
        _validate_task_completion_requirements(
            external_provider_id=None, internal_result_count=len(records),
            external_review_decision=None,
        )
        for record in records:
            _validate_task_result_matches_execution(
                record=record, task=item, template=template, now=now,
            )
        evidence_ids = [record.id for record in records]
    equipment_usage_closure = await _close_equipment_task_usage(
        db, task=item, actor=actor, ended_at=now, end_status="completed",
    )
    item.status = "completed"
    item.completed_at = now
    item.completion_evidence = payload.completion_evidence
    await write_audit(
        db, actor_user_id=actor.id, action="task.complete",
        entity_type="test_task", entity_id=str(item.id),
        details={
            "task_code": item.task_code, "sample_id": item.sample_id,
            "external_provider_id": item.external_provider_id,
            "evidence_type": "external_report_submission" if item.external_provider_id is not None else "laboratory_test_records",
            "evidence_ids": evidence_ids, "completion_evidence": item.completion_evidence,
            "equipment_usage_closure": equipment_usage_closure,
        },
    )
    await db.commit()
    await db.refresh(item)
    return item

def _validate_task_cancellation_state(status_value: str) -> None:
    if status_value not in {"planned", "in_progress"}:
        raise HTTPException(409, "Only planned or in-progress tasks can be cancelled")


@router.post("/tasks/{task_id}/cancel", response_model=TaskView)
async def cancel_task(
    task_id: int,
    payload: TaskCancel,
    actor: Annotated[User, Depends(require_permission("tasks.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(TestTask).where(TestTask.id == task_id).with_for_update())
    if item is None:
        raise HTTPException(404, "Task not found")
    _validate_task_cancellation_state(item.status)
    _validate_task_assignee(item.assigned_to, actor.id)
    now = datetime.now(timezone.utc)
    equipment_usage_closure = None
    if item.started_at is not None:
        equipment_usage_closure = await _close_equipment_task_usage(
            db, task=item, actor=actor, ended_at=now, end_status="cancelled",
        )
    item.status = "cancelled"
    item.cancelled_at = now
    item.cancellation_reason = payload.cancellation_reason
    await write_audit(
        db, actor_user_id=actor.id, action="task.cancel",
        entity_type="test_task", entity_id=str(item.id),
        details={
            "task_code": item.task_code,
            "previous_status": "in_progress" if item.started_at is not None else "planned",
            "sample_id": item.sample_id,
            "started_at": item.started_at.isoformat() if item.started_at else None,
            "cancellation_reason": item.cancellation_reason,
            "equipment_usage_closure": equipment_usage_closure,
        },
    )
    await db.commit()
    await db.refresh(item)
    return item

