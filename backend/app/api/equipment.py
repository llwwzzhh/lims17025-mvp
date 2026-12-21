"""Equipment calibration, intermediate verification and maintenance endpoints."""
from datetime import datetime, timedelta, timezone
import hashlib
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, File, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.config import settings
from app.core.security import require_permission
from app.db import get_db
from app.models.core import Equipment, EquipmentUsageRecord, EquipmentCalibration, EquipmentCalibrationCertificateFile, EquipmentCalibrationImpactAssessment, EquipmentCalibrationImpactNonconformity, EquipmentCalibrationImpactReportAction, EquipmentCalibrationReportRestriction, EquipmentCalibrationReportRestrictionNotice, EquipmentCheck, EquipmentMaintenance, Sample
from app.models.optocoupler import LaboratoryOptocouplerReport, LaboratoryOptocouplerTestRecord, LaboratoryOptocouplerReportDelivery, LaboratoryOptocouplerReportNotice, LaboratoryOptocouplerRetest, LaboratoryOptocouplerImportBatch, EquipmentCalibrationRetestWorkItem
from app.models.identity import User
from app.models.quality import Nonconformity, NonconformityEvent
from app.models.laboratory_reliability import LaboratoryReliabilityStudy, LaboratoryReliabilityReport
from app.models.semiconductor_quality import ICElectricalMeasurement, ICPackageInspection, ICReliabilityStudy, ICReliabilityReport

router = APIRouter(prefix="/api/equipment", tags=["equipment lifecycle"])

async def _load_complete_equipment_rows(db: AsyncSession, query, batch_size: int = 500):
    """Read all matching equipment history in bounded, deterministic batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)



def _require_aware_timestamp(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include an explicit timezone")
    return value

def _locked_calibration_report_restriction_query(restriction_id: int):
    return select(EquipmentCalibrationReportRestriction).where(
        EquipmentCalibrationReportRestriction.id == restriction_id
    ).with_for_update()


async def _lock_calibration_report_restriction_for_approval(db: AsyncSession, restriction_id: int):
    """Lock assessment -> action -> report -> restriction, matching action completion."""
    candidate = await db.get(EquipmentCalibrationReportRestriction, restriction_id)
    if candidate is None:
        raise HTTPException(404, "Report restriction not found")
    action_candidate = await db.get(EquipmentCalibrationImpactReportAction, candidate.report_action_id)
    if action_candidate is None:
        raise HTTPException(409, "The restriction action is no longer available")
    assessment = await db.scalar(_locked_calibration_impact_assessment_query(action_candidate.assessment_id))
    if assessment is None:
        raise HTTPException(409, "The restriction assessment is no longer available")
    action = await db.scalar(_locked_calibration_report_action_query(action_candidate.id))
    if action is None or action.assessment_id != assessment.id:
        raise HTTPException(409, "The restriction action relationship changed")
    report = await db.get(LaboratoryOptocouplerReport, action.report_id, with_for_update=True)
    if report is None:
        raise HTTPException(409, "The issued report is no longer available")
    item = await db.scalar(_locked_calibration_report_restriction_query(restriction_id))
    if item is None or item.report_action_id != action.id or item.report_id != report.id:
        raise HTTPException(409, "The restriction relationship changed while acquiring locks")
    return item, action, report


async def _lock_calibration_report_restriction_for_release(db: AsyncSession, restriction_id: int):
    """Lock report -> restriction before checking delivery and notice coverage."""
    candidate = await db.get(EquipmentCalibrationReportRestriction, restriction_id)
    if candidate is None:
        raise HTTPException(404, "Report restriction not found")
    report = await db.scalar(_locked_report_restriction_report_query(candidate.report_id))
    if report is None:
        raise HTTPException(409, "The restricted report is no longer available")
    item = await db.scalar(_locked_calibration_report_restriction_query(restriction_id))
    if item is None or item.report_id != report.id:
        raise HTTPException(409, "The restriction relationship changed while acquiring locks")
    return item, report


def _locked_equipment_retest_sample_query(sample_id: int):
    """Serialize retest-result attachment with report preparation for the same sample."""
    return select(Sample).where(Sample.id == sample_id).with_for_update()


async def _lock_calibration_retest_sample(db: AsyncSession, original_record_id: int):
    """Resolve the original result, then lock its sample before assessment/batch/result rows."""
    original_candidate = await db.get(LaboratoryOptocouplerTestRecord, original_record_id)
    if original_candidate is None:
        raise HTTPException(409, "The original failed test record for this retest work item is missing")
    sample = await db.scalar(_locked_equipment_retest_sample_query(original_candidate.sample_id))
    if sample is None:
        raise HTTPException(409, "The customer sample for this retest work item no longer exists")
    return original_candidate, sample


def _is_equipment_deadline_overdue(due_at: datetime | None, now: datetime) -> bool:
    """Treat an exact deadline as due, consistent with the task execution interlock."""
    normalized_due = _as_utc(due_at) if due_at is not None else None
    return normalized_due is not None and normalized_due <= _as_utc(now)


def _equipment_due_query(cutoff: datetime):
    """Find equipment with calibration or preventive maintenance due by the cutoff."""
    return (
        select(Equipment)
        .where(or_(
            Equipment.calibration_due_at <= cutoff,
            Equipment.maintenance_due_at <= cutoff,
        ))
        .order_by(Equipment.equipment_code.asc(), Equipment.id.asc())
        .limit(500)
    )


def _equipment_due_page_query(cutoff: datetime, *, limit: int, offset: int):
    """Build a stable page and matching total for the complete equipment due worklist."""
    conditions = or_(
        Equipment.calibration_due_at <= cutoff,
        Equipment.maintenance_due_at <= cutoff,
    )
    page = select(Equipment).where(conditions).order_by(
        Equipment.equipment_code.asc(), Equipment.id.asc()
    ).limit(limit).offset(offset)
    count = select(func.count(Equipment.id)).where(conditions)
    return page, count


@router.get("/due")
async def list_equipment_due(
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    within_days: int = 30,
):
    """List expired and soon-due calibration/maintenance dates for the lab."""
    if within_days < 0 or within_days > 365:
        raise HTTPException(422, "within_days must be between 0 and 365")
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(days=within_days)
    equipment = await db.scalars(_equipment_due_query(cutoff))
    result = []
    for item in equipment.all():
        calibration_due = _as_utc(item.calibration_due_at) if item.calibration_due_at else None
        maintenance_due = _as_utc(item.maintenance_due_at) if item.maintenance_due_at else None
        result.append({
            "id": item.id,
            "equipment_code": item.equipment_code,
            "name": item.name,
            "status": item.status,
            "calibration_due_at": item.calibration_due_at,
            "maintenance_due_at": item.maintenance_due_at,
            # Match the task-start interlock: a deadline at the current instant is already due.
            "calibration_overdue": _is_equipment_deadline_overdue(item.calibration_due_at, now),
            "maintenance_overdue": _is_equipment_deadline_overdue(item.maintenance_due_at, now),
        })
    return result


@router.get("/due/paged")
async def list_equipment_due_paged(
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    within_days: int = 30,
    limit: int = 100,
    offset: int = 0,
):
    """Return a page of due equipment while exposing the complete matching total."""
    if within_days < 0 or within_days > 365:
        raise HTTPException(422, "within_days must be between 0 and 365")
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(422, "limit must be between 1 and 500 and offset must be non-negative")
    now = datetime.now(timezone.utc)
    cutoff = now + timedelta(days=within_days)
    page_query, count_query = _equipment_due_page_query(cutoff, limit=limit, offset=offset)
    equipment = list((await db.scalars(page_query)).all())
    total = int(await db.scalar(count_query) or 0)
    items = []
    for item in equipment:
        items.append({
            "id": item.id,
            "equipment_code": item.equipment_code,
            "name": item.name,
            "status": item.status,
            "calibration_due_at": item.calibration_due_at,
            "maintenance_due_at": item.maintenance_due_at,
            "calibration_overdue": _is_equipment_deadline_overdue(item.calibration_due_at, now),
            "maintenance_overdue": _is_equipment_deadline_overdue(item.maintenance_due_at, now),
        })
    return {
        "items": items, "total": total, "limit": limit, "offset": offset,
        "has_more": offset + len(items) < total,
    }


class CalibrationCreate(BaseModel):
    certificate_number: str = Field(min_length=1, max_length=120)
    calibrated_at: datetime
    valid_until: datetime
    result: str = Field(pattern="^(pass|fail|limited)$")
    certificate_reference: str | None = Field(default=None, max_length=500)

    @field_validator("certificate_number")
    @classmethod
    def clean_certificate_number(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Certificate number is required")
        return value

    @field_validator("calibrated_at")
    @classmethod
    def calibration_not_in_future(cls, value: datetime) -> datetime:
        if _as_utc(value) > datetime.now(timezone.utc):
            raise ValueError("Calibration date cannot be in the future")
        return value

    @field_validator("valid_until")
    @classmethod
    def validity_after_calibration(cls, value: datetime, info: ValidationInfo) -> datetime:
        calibrated_at = info.data.get("calibrated_at")
        if calibrated_at is not None and _as_utc(value) <= _as_utc(calibrated_at):
            raise ValueError("Calibration validity must end after calibration date")
        return value


class CheckCreate(BaseModel):
    check_type: str = Field(min_length=1, max_length=60)
    checked_at: datetime | None = None
    result: str = Field(pattern="^(pass|fail|conditional)$")
    observations: str = Field(min_length=1, max_length=4000)

    @field_validator("checked_at")
    @classmethod
    def check_not_in_future(cls, value: datetime | None) -> datetime | None:
        if value is not None and _as_utc(value) > datetime.now(timezone.utc):
            raise ValueError("Check date cannot be in the future")
        return value

    @field_validator("check_type", "observations")
    @classmethod
    def clean_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A non-empty value is required")
        return value


class MaintenanceCreate(BaseModel):
    maintenance_type: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=4000)
    performed_at: datetime
    next_due_at: datetime | None = None

    @field_validator("performed_at")
    @classmethod
    def maintenance_not_in_future(cls, value: datetime) -> datetime:
        if _as_utc(value) > datetime.now(timezone.utc):
            raise ValueError("Maintenance date cannot be in the future")
        return value

    @field_validator("next_due_at")
    @classmethod
    def next_due_after_performance(cls, value: datetime | None, info: ValidationInfo) -> datetime | None:
        performed_at = info.data.get("performed_at")
        if value is not None and performed_at is not None and _as_utc(value) <= _as_utc(performed_at):
            raise ValueError("Next maintenance due date must be after performed date")
        return value

    @field_validator("maintenance_type", "description")
    @classmethod
    def clean_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A non-empty value is required")
        return value



class ReturnToServiceRequest(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)

    @field_validator("reason")
    @classmethod
    def validate_reason(cls, value: str) -> str:
        if len(value.strip()) < 5:
            raise ValueError("A meaningful return-to-service reason is required")
        return value.strip()



class CalibrationImpactAssessmentCreate(BaseModel):
    assessment_rationale: str = Field(min_length=10, max_length=4000)
    evidence_reference: str = Field(min_length=3, max_length=1000)

    @field_validator("assessment_rationale", "evidence_reference")
    @classmethod
    def trim_impact_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Assessment rationale and evidence are required")
        return value


class CalibrationImpactAssessmentReview(BaseModel):
    disposition: str = Field(pattern="^(no_impact|retest_required|report_restriction|report_revision|report_withdrawal)$")
    review_notes: str = Field(min_length=10, max_length=4000)

    @field_validator("review_notes")
    @classmethod
    def trim_review_notes(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Independent review notes are required")
        return value



def _calibration_record_audit_details(*, equipment, item) -> dict:
    """Preserve the calibration certificate facts and resulting equipment state."""
    return {
        "equipment_id": equipment.id,
        "equipment_code": equipment.equipment_code,
        "equipment_name": equipment.name,
        "calibration_id": item.id,
        "certificate_number": item.certificate_number,
        "calibrated_at": item.calibrated_at.isoformat() if item.calibrated_at else None,
        "valid_until": item.valid_until.isoformat() if item.valid_until else None,
        "result": item.result,
        "certificate_reference": item.certificate_reference,
        "recorded_by": item.recorded_by,
        "equipment_status_after_recording": equipment.status,
        "equipment_calibration_due_at_after_recording": (
            equipment.calibration_due_at.isoformat() if equipment.calibration_due_at else None
        ),
    }


def _calibration_impact_assessment_audit_details(item, *, certificate_evidence: dict | None = None) -> dict:
    return {
        "calibration_certificate_evidence": certificate_evidence or {"archive_status": "not_checked"},
        "equipment_id": item.equipment_id,
        "calibration_id": item.calibration_id,
        "candidate_test_record_ids": list(item.candidate_test_record_ids or []),
        "candidate_ic_electrical_measurement_ids": list(getattr(item, "candidate_ic_electrical_measurement_ids", None) or []),
        "candidate_ic_package_inspection_ids": list(getattr(item, "candidate_ic_package_inspection_ids", None) or []),
        "candidate_ic_reliability_study_ids": list(getattr(item, "candidate_ic_reliability_study_ids", None) or []),
        "affected_ic_reliability_report_ids": list(getattr(item, "affected_ic_reliability_report_ids", None) or []),
        "candidate_usage_record_ids": list(item.candidate_usage_record_ids or []),
        "candidate_task_ids": list(item.candidate_task_ids or []),
        "candidate_reliability_study_ids": list(item.candidate_reliability_study_ids or []),
        "affected_report_ids": list(item.affected_report_ids or []),
        "affected_reliability_report_ids": list(item.affected_reliability_report_ids or []),
        "assessment_rationale": item.assessment_rationale,
        "evidence_reference": item.evidence_reference,
        "status": item.status,
        "disposition": item.disposition,
        "review_notes": item.review_notes,
        "created_by": item.created_by,
        "reviewed_by": item.reviewed_by,
        "reviewed_at": item.reviewed_at.isoformat() if item.reviewed_at else None,
    }



def _validate_calibration_impact_snapshot(*, recorded_test_ids: list[int], current_test_ids: set[int], recorded_usage_ids: list[int], current_usage_ids: set[int], recorded_task_ids: list[int], current_task_ids: set[int], recorded_report_ids: list[int], current_report_ids: set[int], recorded_ic_electrical_ids: list[int] | None = None, current_ic_electrical_ids: set[int] | None = None, recorded_ic_package_ids: list[int] | None = None, current_ic_package_ids: set[int] | None = None, recorded_ic_reliability_study_ids: list[int] | None = None, current_ic_reliability_study_ids: set[int] | None = None, recorded_ic_reliability_report_ids: list[int] | None = None, current_ic_reliability_report_ids: set[int] | None = None, recorded_reliability_study_ids: list[int] | None = None, current_reliability_study_ids: set[int] | None = None, recorded_reliability_report_ids: list[int] | None = None, current_reliability_report_ids: set[int] | None = None) -> None:
    """Require the independently reviewed scope to match the live locked evidence."""
    raw_snapshots = (
        (recorded_test_ids, current_test_ids, "test records"),
        (recorded_ic_electrical_ids or [], current_ic_electrical_ids or set(), "IC electrical measurements"),
        (recorded_ic_package_ids or [], current_ic_package_ids or set(), "IC package inspections"),
        (recorded_ic_reliability_study_ids or [], current_ic_reliability_study_ids or set(), "IC reliability studies"),
        (recorded_ic_reliability_report_ids or [], current_ic_reliability_report_ids or set(), "IC reliability reports"),
        (recorded_usage_ids, current_usage_ids, "equipment usage records"),
        (recorded_task_ids, current_task_ids, "test tasks"),
        (recorded_report_ids, current_report_ids, "issued reports"),
        (recorded_reliability_study_ids or [], current_reliability_study_ids or set(), "reliability studies"),
        (recorded_reliability_report_ids or [], current_reliability_report_ids or set(), "reliability reports"),
    )
    snapshots = []
    for recorded_ids, current_ids, label in raw_snapshots:
        if (
            not isinstance(recorded_ids, list)
            or any(type(identifier) is not int or identifier <= 0 for identifier in recorded_ids)
            or len(recorded_ids) != len(set(recorded_ids))
        ):
            raise HTTPException(409, f"Calibration impact snapshot contains invalid or duplicate identifiers for {label}; recreate assessment")
        snapshots.append((set(recorded_ids), current_ids, label))
    changed = [label for recorded, current, label in snapshots if recorded != current]
    if changed:
        raise HTTPException(409, "Calibration impact evidence changed since assessment creation; recreate assessment. Changed scope: " + ", ".join(changed))


def _validate_impact_assessment_review(*, status: str, created_by: int, actor_id: int) -> None:
    if status != "pending":
        raise HTTPException(409, "Only pending impact assessments can be reviewed")
    if created_by == actor_id:
        raise HTTPException(403, "The assessment author cannot independently review the same assessment")



def _validate_calibration_impact_nc_link(*, assessment_status: str, nc_status: str, already_linked: bool) -> None:
    if assessment_status != "reviewed":
        raise HTTPException(409, "Calibration impact assessment must be independently reviewed before NCR linkage")
    if nc_status == "closed":
        raise HTTPException(409, "A closed nonconformity cannot be linked to a new calibration impact assessment")
    if already_linked:
        raise HTTPException(409, "This nonconformity is already linked to the calibration impact assessment")


class CalibrationImpactNonconformityLinkCreate(BaseModel):
    nonconformity_id: int
    linkage_reason: str = Field(min_length=5, max_length=4000)

    @field_validator("linkage_reason")
    @classmethod
    def trim_linkage_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Linkage reason is required")
        return value


class CalibrationImpactReportActionCreate(BaseModel):
    report_id: int
    action_type: str = Field(pattern="^(no_action|retest|restrict|revise|withdraw)$")
    rationale: str = Field(min_length=10, max_length=4000)

    @field_validator("rationale")
    @classmethod
    def trim_action_rationale(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Report action rationale is required")
        return value


class CalibrationReportRestrictionCreate(BaseModel):
    restriction_scope: str = Field(min_length=10, max_length=4000)
    reason: str = Field(min_length=10, max_length=4000)
    effective_at: datetime
    expires_at: datetime | None = None

    @field_validator("restriction_scope", "reason")
    @classmethod
    def trim_restriction_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Restriction scope and reason are required")
        return value

    @field_validator("effective_at")
    @classmethod
    def effective_time_requires_timezone(cls, value: datetime) -> datetime:
        return _require_aware_timestamp(value, "Restriction effective time")

    @field_validator("expires_at")
    @classmethod
    def expiry_after_effective(cls, value: datetime | None, info: ValidationInfo) -> datetime | None:
        effective = info.data.get("effective_at")
        if value is not None and effective is not None and _as_utc(value) <= _as_utc(effective):
            raise ValueError("Restriction expiry must be later than its effective time")
        return value


class CalibrationReportRestrictionApproval(BaseModel):
    approval_notes: str = Field(min_length=10, max_length=4000)

    @field_validator("approval_notes")
    @classmethod
    def trim_approval_notes(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Independent approval notes are required")
        return value


class CalibrationReportRestrictionRelease(BaseModel):
    release_reason: str = Field(min_length=10, max_length=4000)
    release_evidence: str = Field(min_length=3, max_length=1000)

    @field_validator("release_reason", "release_evidence")
    @classmethod
    def trim_release_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Release reason and evidence are required")
        return value


class CalibrationReportRestrictionNoticeCreate(BaseModel):
    original_delivery_id: int = Field(gt=0)
    channel: str = Field(pattern="^(email|portal|physical)$")
    sent_at: datetime
    evidence_reference: str = Field(min_length=3, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("sent_at")
    @classmethod
    def sent_time_requires_timezone(cls, value: datetime) -> datetime:
        return _require_aware_timestamp(value, "Customer notice sent time")

    @field_validator("evidence_reference")
    @classmethod
    def trim_notice_evidence(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Notice delivery evidence is required")
        return value


class CalibrationReportRestrictionAcknowledgement(BaseModel):
    acknowledged_by_name: str = Field(min_length=2, max_length=200)
    acknowledged_at: datetime
    acknowledgement_reference: str = Field(min_length=3, max_length=1000)

    @field_validator("acknowledged_at")
    @classmethod
    def acknowledgement_time_requires_timezone(cls, value: datetime) -> datetime:
        return _require_aware_timestamp(value, "Customer acknowledgement time")

    @field_validator("acknowledged_by_name", "acknowledgement_reference")
    @classmethod
    def trim_acknowledgement_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Customer acknowledgement contact and evidence are required")
        return value



def _calibration_restriction_notice_audit_details(item) -> dict:
    return {
        "restriction_id": item.restriction_id,
        "report_id": item.report_id,
        "original_delivery_id": item.original_delivery_id,
        "channel": item.channel,
        "recipient_name": item.recipient_name,
        "recipient_email": item.recipient_email,
        "sent_at": item.sent_at.isoformat() if item.sent_at else None,
        "evidence_reference": item.evidence_reference,
        "notes": item.notes,
    }


def _calibration_restriction_acknowledgement_audit_details(item, *, report_id: int) -> dict:
    return {
        "restriction_id": item.restriction_id,
        "report_id": report_id,
        "acknowledged_by_name": item.acknowledged_by_name,
        "acknowledged_at": item.acknowledged_at.isoformat() if item.acknowledged_at else None,
        "acknowledgement_reference": item.acknowledgement_reference,
        "acknowledgement_recorded_by": item.acknowledgement_recorded_by,
    }



def _validate_calibration_report_restriction_action(
    *, action_type: str, action_status: str, failed_retest: bool = False,
) -> None:
    valid_restriction = action_type == "restrict"
    failed_retest_restriction = action_type == "retest" and failed_retest
    if action_status != "planned" or not (valid_restriction or failed_retest_restriction):
        raise HTTPException(
            409,
            "A report restriction requires a planned restrict action or a reviewed failed retest action",
        )


def _validate_calibration_report_restriction_approval(
    *, action_type: str, action_status: str, action_report_id: int,
    restriction_report_id: int, report_status: str, failed_retest: bool = False,
) -> None:
    _validate_calibration_report_restriction_action(
        action_type=action_type, action_status=action_status, failed_retest=failed_retest,
    )
    if action_report_id != restriction_report_id:
        raise HTTPException(409, "Restriction report no longer matches its disposition action")
    if report_status not in {"approved", "superseded"}:
        raise HTTPException(409, "Only an issued report can receive an active use restriction")


def _validate_report_restriction_approval(*, status: str, created_by: int, actor_id: int) -> None:
    if status != "pending":
        raise HTTPException(409, "Only pending report restrictions can be approved")
    if created_by == actor_id:
        raise HTTPException(403, "The restriction author cannot approve the same restriction")


def _validate_report_restriction_release(
    *, status: str, created_by: int, approved_by: int | None, actor_id: int,
) -> None:
    if status != "active":
        raise HTTPException(409, "Only active report restrictions can be released")
    if actor_id in {created_by, approved_by}:
        raise HTTPException(403, "Restriction release must be independent of its author and approver")



def _validate_restriction_notice_recording(
    *, status: str, report_matches: bool, channel: str, recipient_email: str | None,
    sent_at: datetime, now: datetime, expires_at: datetime | None,
) -> None:
    if status != "active":
        raise HTTPException(409, "Customer notices can only be recorded for an approved active restriction")
    if expires_at is not None and _as_utc(expires_at) <= _as_utc(now):
        raise HTTPException(409, "An expired report restriction cannot receive a new customer notice")
    if not report_matches:
        raise HTTPException(422, "Notice must reference an original delivery of this exact report")
    if _as_utc(sent_at) > _as_utc(now):
        raise HTTPException(422, "Notice sent time cannot be in the future")
    if channel == "email" and not recipient_email:
        raise HTTPException(422, "The original recipient has no email address; use portal or physical notice evidence")



def _locked_report_restriction_report_query(report_id: int):
    """Lock the report row to serialize restriction release with new customer deliveries."""
    return (
        select(LaboratoryOptocouplerReport)
        .where(LaboratoryOptocouplerReport.id == report_id)
        .order_by(LaboratoryOptocouplerReport.id.asc())
        .with_for_update()
    )


def _locked_report_restriction_delivery_query(report_id: int):
    """Lock the report's delivery population while a restriction is being released."""
    return (
        select(LaboratoryOptocouplerReportDelivery)
        .where(LaboratoryOptocouplerReportDelivery.report_id == report_id)
        .order_by(LaboratoryOptocouplerReportDelivery.id.asc())
        .with_for_update()
    )


def _locked_report_restriction_notice_query(restriction_id: int):
    """Lock recorded customer notices before validating restriction release."""
    return (
        select(EquipmentCalibrationReportRestrictionNotice)
        .where(EquipmentCalibrationReportRestrictionNotice.restriction_id == restriction_id)
        .order_by(EquipmentCalibrationReportRestrictionNotice.original_delivery_id.asc(),
                  EquipmentCalibrationReportRestrictionNotice.id.asc())
        .with_for_update()
    )


def _validate_restriction_release_customer_notices(
    *, original_delivery_ids: set[int], notified_delivery_ids: set[int],
) -> None:
    missing = original_delivery_ids - notified_delivery_ids
    if missing:
        raise HTTPException(
            409,
            "Before releasing a report restriction, record a customer notice for every original delivery; missing delivery IDs: "
            + ", ".join(str(item) for item in sorted(missing)),
        )


def _validate_restriction_notice_acknowledgement(
    *, already_acknowledged: bool, sent_at: datetime, acknowledged_at: datetime, now: datetime,
) -> None:
    if already_acknowledged:
        raise HTTPException(409, "Customer acknowledgement has already been recorded")
    acknowledged = _as_utc(acknowledged_at)
    if acknowledged > _as_utc(now) or acknowledged < _as_utc(sent_at):
        raise HTTPException(422, "Acknowledgement time must be between notice delivery and now")


def _calibration_retest_product_customer_impact_snapshot(*, report: Any, deliveries: list[Any]) -> dict[str, Any]:
    """Freeze product/report/customer-delivery context for a failed calibration retest."""
    delivery_snapshot = [
        {
            "delivery_id": delivery.id,
            "channel": delivery.channel,
            "recipient_name": delivery.recipient_name,
            "delivered_at": delivery.delivered_at.isoformat(),
            "evidence_reference": delivery.evidence_reference,
        }
        for delivery in deliveries
    ]
    return {
        "report_id": report.id,
        "report_code": report.report_code,
        "report_version": report.version,
        "report_status": report.status,
        "product_id": report.product_id,
        "sample_id": report.sample_id,
        "customer_notification_required": bool(delivery_snapshot),
        "original_deliveries": delivery_snapshot,
    }


def _validate_calibration_retest_review(
    *, status: str, creator_id: int, assignee_id: int, result_recorder_id: int, actor_id: int, verdict: str,
) -> None:
    if status != "result_imported":
        raise HTTPException(409, "Only an imported retest result can be technically reviewed")
    if actor_id in {creator_id, assignee_id, result_recorder_id}:
        raise HTTPException(403, "Retest technical review must be independent of creator, tester, and result recorder")
    if verdict not in {"pass", "fail"}:
        raise HTTPException(409, "Retest result must have a recognized pass/fail verdict")


def _validate_calibration_retest_closure(
    *, status: str, verdict: str | None, actor_id: int,
    creator_id: int, assignee_id: int, reviewer_id: int, result_recorder_id: int,
) -> None:
    if status != "reviewed" or verdict != "pass":
        raise HTTPException(409, "A passing retest result and independent technical review are required before closing the retest action")
    if actor_id in {creator_id, assignee_id, reviewer_id, result_recorder_id}:
        raise HTTPException(403, "Retest closure must be completed by someone independent of assignment, testing, review, and result recording")


class CalibrationRetestWorkItemCreate(BaseModel):
    original_test_record_id: int = Field(gt=0)
    assigned_to: int = Field(gt=0)
    reason: str = Field(min_length=10, max_length=4000)

    @field_validator("reason")
    @classmethod
    def clean_retest_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A documented retest reason is required")
        return value


class CalibrationRetestReview(BaseModel):
    review_notes: str = Field(min_length=10, max_length=4000)

    @field_validator("review_notes")
    @classmethod
    def clean_retest_review(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Independent technical review notes are required")
        return value


class CalibrationImpactReportActionComplete(BaseModel):
    evidence_reference: str = Field(min_length=3, max_length=1000)
    replacement_report_id: int | None = None

    @field_validator("evidence_reference")
    @classmethod
    def trim_action_evidence(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Completion evidence is required")
        return value


def _expected_report_action(disposition: str) -> str:
    return {
        "no_impact": "no_action",
        "retest_required": "retest",
        "report_restriction": "restrict",
        "report_revision": "revise",
        "report_withdrawal": "withdraw",
    }[disposition]


def _validate_calibration_report_action(*, assessment_status: str, disposition: str | None, action_type: str, report_is_candidate: bool, already_exists: bool) -> None:
    if assessment_status != "reviewed" or disposition is None:
        raise HTTPException(409, "Calibration impact assessment must be reviewed before report disposition")
    if action_type != _expected_report_action(disposition):
        raise HTTPException(422, "Report action must match the independently approved assessment disposition")
    if not report_is_candidate:
        raise HTTPException(422, "Report is not listed among this assessment's affected report candidates")
    if already_exists:
        raise HTTPException(409, "A disposition action already exists for this report and assessment")


def _validate_replacement_report(*, action_type: str, original_report: LaboratoryOptocouplerReport, replacement_report: LaboratoryOptocouplerReport | None) -> None:
    if action_type == "revise":
        if replacement_report is None:
            raise HTTPException(422, "A replacement report is required to complete a report revision")
        if replacement_report.supersedes_report_id != original_report.id or replacement_report.sample_id != original_report.sample_id:
            raise HTTPException(422, "Replacement report must supersede the original report for the same sample")
        if replacement_report.status != "approved":
            raise HTTPException(409, "Replacement report must be approved before the revision action can be completed")
    elif replacement_report is not None:
        raise HTTPException(422, "Replacement report is only accepted for a revision action")

def _validate_calibration_report_recall_closure(
    *, report_status: str, original_delivery_count: int, recall_notice_count: int,
) -> None:
    if report_status != "recalled":
        raise HTTPException(409, "The report must be formally recalled before withdrawal action completion")
    if recall_notice_count != original_delivery_count:
        raise HTTPException(409, "Every original customer delivery must have a traceable recall notice")


def _validate_calibration_report_revision_delivery_closure(
    *, original_deliveries: list[Any], replacement_deliveries: list[Any],
    supersession_notices: list[Any],
) -> None:
    """Require one exact replacement and supersession notice for every original delivery."""
    originals = {item.id: item for item in original_deliveries}
    replacements_by_original: dict[int, Any] = {}
    for replacement in replacement_deliveries:
        predecessor_id = replacement.replaces_delivery_id
        if predecessor_id not in originals or predecessor_id in replacements_by_original:
            raise HTTPException(409, "Replacement deliveries must map one-to-one to the exact original customer deliveries")
        original = originals[predecessor_id]
        if (
            (replacement.recipient_name or "").strip().casefold()
            != (original.recipient_name or "").strip().casefold()
            or (replacement.recipient_email or "").strip().casefold()
            != (original.recipient_email or "").strip().casefold()
        ):
            raise HTTPException(409, "Each replacement delivery must preserve its original customer recipient")
        replacements_by_original[predecessor_id] = replacement

    notices_by_original: dict[int, Any] = {}
    for notice in supersession_notices:
        original_id = notice.original_delivery_id
        if original_id not in originals or original_id in notices_by_original:
            raise HTTPException(409, "Supersession notices must map one-to-one to the exact original customer deliveries")
        replacement = replacements_by_original.get(original_id)
        original = originals[original_id]
        if (
            replacement is None
            or notice.original_report_id != original.report_id
            or notice.replacement_report_id != replacement.report_id
            or notice.replacement_delivery_id != replacement.id
            or (notice.recipient_name or "").strip().casefold()
            != (original.recipient_name or "").strip().casefold()
            or (notice.recipient_email or "").strip().casefold()
            != (original.recipient_email or "").strip().casefold()
        ):
            raise HTTPException(409, "Each supersession notice must identify the exact original and replacement delivery for the same recipient")
        notices_by_original[original_id] = notice

    expected = set(originals)
    if set(replacements_by_original) != expected or set(notices_by_original) != expected:
        raise HTTPException(409, "Every original customer delivery requires exactly one matching replacement delivery and supersession notice")


def _validate_report_action_customer_closure(
    *, action_type: str, original_delivery_count: int,
    replacement_delivery_count: int, customer_notice_count: int,
) -> None:
    """Prevent an action from being marked complete before customer-facing controls exist."""
    if action_type == "no_action":
        return
    if action_type == "withdraw":
        if replacement_delivery_count != 0 or customer_notice_count != original_delivery_count:
            raise HTTPException(
                409,
                "A withdrawn report requires a recorded recall notice for every original customer delivery",
            )
        return
    if action_type != "revise":
        raise HTTPException(
            409,
            "This action type needs its own controlled execution workflow; it cannot be closed by attaching a generic evidence reference",
        )
    if replacement_delivery_count != original_delivery_count:
        raise HTTPException(
            409,
            "Deliver the approved replacement report to every original recipient before completing the calibration-impact action",
        )
    if customer_notice_count != original_delivery_count:
        raise HTTPException(
            409,
            "Record a supersession notice with evidence for every original customer delivery before completing the action",
        )


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _equipment_check_audit_details(*, equipment: Equipment, item: EquipmentCheck) -> dict[str, Any]:
    return {
        "equipment_id": equipment.id,
        "equipment_code": equipment.equipment_code,
        "equipment_name": equipment.name,
        "check_id": item.id,
        "check_type": item.check_type,
        "checked_at": item.checked_at.isoformat() if item.checked_at else None,
        "result": item.result,
        "observations": item.observations,
        "performed_by": item.performed_by,
        "reviewed_by": item.reviewed_by,
        "equipment_status_after_check": equipment.status,
    }


def _maintenance_audit_details(*, equipment: Equipment, item: EquipmentMaintenance) -> dict[str, Any]:
    return {
        "equipment_id": equipment.id,
        "equipment_code": equipment.equipment_code,
        "equipment_name": equipment.name,
        "maintenance_id": item.id,
        "maintenance_type": item.maintenance_type,
        "description": item.description,
        "performed_at": item.performed_at.isoformat(),
        "next_due_at": item.next_due_at.isoformat() if item.next_due_at else None,
        "performed_by": item.performed_by,
        "equipment_status_after_maintenance": equipment.status,
        "equipment_maintenance_due_at_after_maintenance": (
            equipment.maintenance_due_at.isoformat() if equipment.maintenance_due_at else None
        ),
    }


def _should_apply_maintenance_to_equipment_state(
    *, performed_at: datetime, latest_performed_at: datetime | None,
) -> bool:
    """Only the latest maintenance event may change the current maintenance schedule."""
    return latest_performed_at is None or _as_utc(performed_at) >= _as_utc(latest_performed_at)


def _should_apply_calibration_to_equipment_state(
    *, calibrated_at: datetime, latest_calibrated_at: datetime | None,
) -> bool:
    """Only the chronologically latest calibration may change current equipment state."""
    return latest_calibrated_at is None or _as_utc(calibrated_at) >= _as_utc(latest_calibrated_at)


def _latest_equipment_calibration_query(equipment_id: int):
    return select(EquipmentCalibration).where(
        EquipmentCalibration.equipment_id == equipment_id
    ).order_by(
        EquipmentCalibration.calibrated_at.desc(), EquipmentCalibration.id.desc()
    ).limit(1).with_for_update()


def _latest_equipment_check_query(equipment_id: int):
    return select(EquipmentCheck).where(
        EquipmentCheck.equipment_id == equipment_id
    ).order_by(
        EquipmentCheck.checked_at.desc(), EquipmentCheck.id.desc()
    ).limit(1).with_for_update()


def _latest_equipment_maintenance_query(equipment_id: int):
    return select(EquipmentMaintenance).where(
        EquipmentMaintenance.equipment_id == equipment_id
    ).order_by(
        EquipmentMaintenance.performed_at.desc(), EquipmentMaintenance.id.desc()
    ).limit(1).with_for_update()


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
    if check_result != "pass":
        raise HTTPException(409, "A latest passing intermediate check is required before return to service")
    if actor_id in {calibration_recorder_id, check_performer_id, maintenance_performer_id}:
        raise HTTPException(403, "Return-to-service approval must be independent of calibration, check and maintenance performers")


@router.get("/{equipment_id}/usage")
async def list_equipment_usage(
    equipment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(Equipment, equipment_id) is None:
        raise HTTPException(404, "Equipment not found")
    return await _load_complete_equipment_rows(db,
        select(EquipmentUsageRecord)
        .where(EquipmentUsageRecord.equipment_id == equipment_id)
        .order_by(EquipmentUsageRecord.started_at.desc(), EquipmentUsageRecord.id.desc()))


async def _equipment_history_page(db: AsyncSession, equipment_id: int, model, order_column, limit: int, offset: int):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be between 1 and 500 and offset must be non-negative")
    if await db.get(Equipment, equipment_id) is None:
        raise HTTPException(404, "Equipment not found")
    filtered = select(model).where(model.equipment_id == equipment_id)
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    query = filtered.order_by(order_column.desc(), model.id.desc()).offset(offset).limit(limit)
    items = list((await db.scalars(query)).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


@router.get("/{equipment_id}/usage/paged")
async def list_equipment_usage_paged(
    equipment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    return await _equipment_history_page(db, equipment_id, EquipmentUsageRecord, EquipmentUsageRecord.started_at, limit, offset)


@router.post("/{equipment_id}/calibrations", status_code=201)
async def add_calibration(
    equipment_id: int,
    payload: CalibrationCreate,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    equipment = await db.get(Equipment, equipment_id, with_for_update=True)
    if equipment is None:
        raise HTTPException(404, "Equipment not found")
    _validate_equipment_not_in_use(equipment.status)
    await _ensure_no_active_equipment_usage(db, equipment_id=equipment.id)
    latest_calibration = await db.scalar(
        select(EquipmentCalibration)
        .where(EquipmentCalibration.equipment_id == equipment.id)
        .order_by(EquipmentCalibration.calibrated_at.desc(), EquipmentCalibration.id.desc())
        .limit(1)
        .with_for_update()
    )
    updates_current_state = _should_apply_calibration_to_equipment_state(
        calibrated_at=payload.calibrated_at,
        latest_calibrated_at=latest_calibration.calibrated_at if latest_calibration else None,
    )
    item = EquipmentCalibration(**payload.model_dump(), equipment_id=equipment.id, recorded_by=actor.id)
    db.add(item)
    if updates_current_state:
        if payload.result == "pass" and _as_utc(payload.valid_until) > datetime.now(timezone.utc):
            equipment.calibration_due_at = payload.valid_until
        else:
            equipment.status = "out_of_service"
            if payload.result == "pass":
                equipment.calibration_due_at = payload.valid_until
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="equipment.calibration.record", entity_type="equipment", entity_id=str(equipment.id), details=_calibration_record_audit_details(equipment=equipment, item=item))
    await db.commit()
    await db.refresh(item)
    return item



def _verify_calibration_certificate_file(*, item, storage_root: Path) -> bool:
    """Verify path containment, archived size and SHA-256 before serving a certificate."""
    try:
        root = storage_root.expanduser().resolve()
        archived = (root / item.storage_key).resolve()
        if archived.parent != root or not archived.is_file() or item.size_bytes <= 0:
            return False
        if archived.stat().st_size != item.size_bytes:
            return False
        digest = hashlib.sha256()
        with archived.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest() == item.sha256
    except (OSError, ValueError, TypeError):
        return False



def _require_calibration_certificate_archive_integrity(*, certificate_file, storage_root: Path) -> dict:
    """Require any archived certificate to remain byte-for-byte verifiable before equipment release."""
    if certificate_file is None:
        return {"archive_status": "not_archived", "file_id": None, "sha256": None}
    if not _verify_calibration_certificate_file(item=certificate_file, storage_root=storage_root):
        raise HTTPException(409, "The archived calibration certificate failed its integrity check; resolve the archive issue before returning equipment to service")
    return {
        "archive_status": "verified",
        "file_id": certificate_file.id,
        "file_name": certificate_file.file_name,
        "size_bytes": certificate_file.size_bytes,
        "sha256": certificate_file.sha256,
    }


async def _calibration_certificate_evidence_snapshot(db: AsyncSession, *, calibration_id: int) -> dict:
    """Return verified certificate archive metadata without confusing it with a text reference."""
    archived = await db.scalar(select(EquipmentCalibrationCertificateFile).where(
        EquipmentCalibrationCertificateFile.calibration_id == calibration_id
    ))
    if archived is None:
        return {"archive_status": "not_archived", "file_id": None, "sha256": None}
    storage_root = Path(settings.attachment_storage_root).expanduser().resolve() / "equipment-calibration"
    if not _verify_calibration_certificate_file(item=archived, storage_root=storage_root):
        raise HTTPException(409, "The archived calibration certificate failed its integrity check; resolve the archive issue before impact assessment")
    return {
        "archive_status": "verified",
        "file_id": archived.id,
        "file_name": archived.file_name,
        "content_type": archived.content_type,
        "size_bytes": archived.size_bytes,
        "sha256": archived.sha256,
        "uploaded_by": archived.uploaded_by,
        "uploaded_at": archived.uploaded_at.isoformat() if archived.uploaded_at else None,
    }


class CalibrationCertificateFileView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    calibration_id: int
    file_name: str
    content_type: str
    size_bytes: int
    sha256: str
    uploaded_by: int
    uploaded_at: datetime


@router.post("/{equipment_id}/calibrations/{calibration_id}/certificate", response_model=CalibrationCertificateFileView, status_code=201)
async def upload_calibration_certificate(
    equipment_id: int,
    calibration_id: int,
    file: Annotated[UploadFile, File(...)],
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    equipment = await db.scalar(_locked_equipment_query(equipment_id))
    if equipment is None:
        raise HTTPException(404, "Equipment not found")
    calibration = await db.scalar(select(EquipmentCalibration).where(
        EquipmentCalibration.id == calibration_id,
        EquipmentCalibration.equipment_id == equipment_id,
    ).with_for_update())
    if calibration is None:
        raise HTTPException(404, "Calibration record not found for this equipment")
    existing = await db.scalar(select(EquipmentCalibrationCertificateFile.id).where(
        EquipmentCalibrationCertificateFile.calibration_id == calibration.id
    ).limit(1))
    if existing is not None:
        raise HTTPException(409, "A certificate file is already archived; create a new calibration record for a corrected certificate")

    file_name = file.filename or ""
    if (
        not file_name or len(file_name) > 255
        or Path(file_name).name != file_name
        or "/" in file_name or chr(92) in file_name
        or not file_name.lower().endswith(".pdf")
    ):
        raise HTTPException(422, "Calibration certificate must be uploaded as a PDF with a plain filename")

    root = Path(settings.attachment_storage_root).expanduser().resolve() / "equipment-calibration"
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
                    raise HTTPException(413, "Calibration certificate exceeds the configured attachment size limit")
                digest.update(chunk)
                output.write(chunk)
        with destination.open("rb") as archived:
            if archived.read(5) != b"%PDF-":
                raise HTTPException(422, "Uploaded calibration certificate is not a valid PDF file")
        if size_bytes <= 0:
            raise HTTPException(422, "Calibration certificate file is empty")
        item = EquipmentCalibrationCertificateFile(
            calibration_id=calibration.id, storage_key=storage_key,
            file_name=file_name, content_type="application/pdf",
            size_bytes=size_bytes, sha256=digest.hexdigest(), uploaded_by=actor.id,
        )
        db.add(item)
        await db.flush()
        await write_audit(
            db, actor_user_id=actor.id, action="equipment.calibration.certificate_upload",
            entity_type="equipment_calibration_certificate_file", entity_id=str(item.id),
            details={
                "equipment_id": equipment_id, "calibration_id": calibration.id,
                "certificate_number": calibration.certificate_number,
                "file_name": file_name, "size_bytes": size_bytes, "sha256": item.sha256,
            },
        )
        await db.commit()
        committed = True
        await db.refresh(item)
        return item
    except Exception:
        if not committed:
            await db.rollback()
            destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@router.get("/{equipment_id}/calibrations/{calibration_id}/certificate", response_model=None)
async def download_calibration_certificate(
    equipment_id: int,
    calibration_id: int,
    actor: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    calibration = await db.scalar(select(EquipmentCalibration).where(
        EquipmentCalibration.id == calibration_id,
        EquipmentCalibration.equipment_id == equipment_id,
    ))
    if calibration is None:
        raise HTTPException(404, "Calibration record not found for this equipment")
    item = await db.scalar(select(EquipmentCalibrationCertificateFile).where(
        EquipmentCalibrationCertificateFile.calibration_id == calibration.id
    ))
    if item is None:
        raise HTTPException(404, "No certificate file is archived for this calibration record")
    root = Path(settings.attachment_storage_root).expanduser().resolve() / "equipment-calibration"
    archived = (root / item.storage_key).resolve()
    if archived.parent != root.resolve() or not _verify_calibration_certificate_file(item=item, storage_root=root):
        raise HTTPException(410, "The archived calibration certificate is unavailable or failed its integrity check")
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration.certificate_download",
        entity_type="equipment_calibration_certificate_file", entity_id=str(item.id),
        details={"equipment_id": equipment_id, "calibration_id": calibration.id, "filename": item.file_name, "content_type": item.content_type, "size_bytes": item.size_bytes, "sha256": item.sha256},
    )
    await db.commit()
    return FileResponse(archived, media_type="application/pdf", filename=item.file_name)


def _locked_equipment_query(equipment_id: int):
    """Acquire the equipment parent lock before changing calibration evidence."""
    return select(Equipment).where(Equipment.id == equipment_id).with_for_update()


def _active_equipment_usage_query(equipment_id: int):
    return (
        select(EquipmentUsageRecord.id)
        .where(
            EquipmentUsageRecord.equipment_id == equipment_id,
            EquipmentUsageRecord.ended_at.is_(None),
        )
        .order_by(EquipmentUsageRecord.id)
        .limit(1)
        .with_for_update()
    )


async def _ensure_no_active_equipment_usage(db: AsyncSession, *, equipment_id: int) -> None:
    """Serialize maintenance/evidence recording against an active test task session."""
    active_usage_id = await db.scalar(_active_equipment_usage_query(equipment_id))
    _validate_no_active_equipment_usage(active_usage_id)


def _validate_equipment_not_in_use(status: str) -> None:
    """Reject calibration, check or maintenance evidence while equipment is marked in use."""
    if status == "in_use":
        raise HTTPException(409, "Equipment evidence cannot be recorded while the equipment is marked in use")


def _validate_no_active_equipment_usage(active_usage_id: int | None) -> None:
    if active_usage_id is not None:
        raise HTTPException(409, "Equipment cannot return to service while an active test task usage record remains; complete or cancel the task first")


def _validate_no_pending_calibration_impact_assessments(*, assessment_ids: list[int]) -> None:
    """Do not release equipment while an adverse calibration assessment is unresolved."""
    if assessment_ids:
        identifiers = ", ".join(str(item) for item in sorted(set(assessment_ids)))
        raise HTTPException(
            409,
            "Equipment return-to-service is blocked by pending calibration impact assessment(s): "
            + identifiers,
        )


@router.post("/{equipment_id}/return-to-service")
async def return_equipment_to_service(
    equipment_id: int,
    payload: ReturnToServiceRequest,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    equipment = await db.get(Equipment, equipment_id, with_for_update=True)
    if equipment is None:
        raise HTTPException(404, "Equipment not found")
    active_usage_id = await db.scalar(
        select(EquipmentUsageRecord.id)
        .where(
            EquipmentUsageRecord.equipment_id == equipment_id,
            EquipmentUsageRecord.ended_at.is_(None),
        )
        .limit(1)
        .with_for_update()
    )
    _validate_no_active_equipment_usage(active_usage_id)
    calibration = await db.scalar(_latest_equipment_calibration_query(equipment_id))
    certificate_file = await db.scalar(
        select(EquipmentCalibrationCertificateFile)
        .where(EquipmentCalibrationCertificateFile.calibration_id == calibration.id)
        .with_for_update()
    ) if calibration is not None else None
    certificate_archive_evidence = _require_calibration_certificate_archive_integrity(
        certificate_file=certificate_file,
        storage_root=Path(settings.attachment_storage_root).expanduser().resolve() / "equipment-calibration",
    )
    check = await db.scalar(_latest_equipment_check_query(equipment_id))
    maintenance = await db.scalar(_latest_equipment_maintenance_query(equipment_id))
    pending_impact_ids = list((await db.scalars(
        select(EquipmentCalibrationImpactAssessment.id)
        .where(
            EquipmentCalibrationImpactAssessment.equipment_id == equipment_id,
            EquipmentCalibrationImpactAssessment.status == "pending",
        )
        .order_by(EquipmentCalibrationImpactAssessment.id)
        .with_for_update()
    )).all())
    _validate_no_pending_calibration_impact_assessments(
        assessment_ids=pending_impact_ids,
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
            "calibration_certificate_archive": certificate_archive_evidence,
            "pending_calibration_impact_assessment_ids": pending_impact_ids,
        },
    )
    await db.commit()
    await db.refresh(equipment)
    return {"equipment_id": equipment.id, "status": equipment.status, "returned_at": now, "reason": payload.reason.strip()}


def _reports_referencing_test_records(reports, test_record_ids: set[int]) -> list[dict]:
    """Return issued report snapshots that cite any candidate original test record."""
    matches = []
    for report in reports:
        linked_ids = {
            observation.get("record_id")
            for observation in (report.content or {}).get("observations", [])
            if isinstance(observation, dict)
        }
        overlap = sorted(
            test_record_ids.intersection(
                record_id for record_id in linked_ids if isinstance(record_id, int) and not isinstance(record_id, bool)
            )
        )
        if overlap:
            matches.append({
                "report_id": report.id,
                "report_code": report.report_code,
                "version": report.version,
                "status": report.status,
                "sample_id": report.sample_id,
                "linked_test_record_ids": overlap,
                "review_required": True,
            })
    return matches


def _calibration_impact_query(*, equipment_id: int, start_at: datetime | None, end_at: datetime):
    """Find customer-sample observations in the potentially affected calibration interval."""
    query = (
        select(
            LaboratoryOptocouplerTestRecord,
            Sample.sample_code.label("sample_code"),
            Sample.model.label("sample_model"),
        )
        .join(Sample, Sample.id == LaboratoryOptocouplerTestRecord.sample_id)
        .where(
            LaboratoryOptocouplerTestRecord.equipment_id == equipment_id,
            LaboratoryOptocouplerTestRecord.measured_at <= end_at,
        )
    )
    if start_at is not None:
        query = query.where(LaboratoryOptocouplerTestRecord.measured_at >= start_at)
    return query.order_by(LaboratoryOptocouplerTestRecord.measured_at, LaboratoryOptocouplerTestRecord.id)


def _locked_calibration_impact_query(*, equipment_id: int, start_at: datetime | None, end_at: datetime):
    """Lock original test observations while freezing the calibration impact candidate set."""
    return _calibration_impact_query(
        equipment_id=equipment_id, start_at=start_at, end_at=end_at
    ).with_for_update()


def _calibration_impact_usage_query(*, equipment_id: int, start_at: datetime | None, end_at: datetime):
    """Find equipment sessions overlapping the potentially affected calibration interval."""
    query = select(EquipmentUsageRecord).where(
        EquipmentUsageRecord.equipment_id == equipment_id,
        EquipmentUsageRecord.started_at <= end_at,
    )
    if start_at is not None:
        query = query.where(
            or_(
                EquipmentUsageRecord.ended_at.is_(None),
                EquipmentUsageRecord.ended_at >= start_at,
            )
        )
    return query.order_by(
        EquipmentUsageRecord.started_at, EquipmentUsageRecord.id
    )


def _locked_calibration_impact_usage_query(*, equipment_id: int, start_at: datetime | None, end_at: datetime):
    """Lock usage-session evidence while freezing the calibration impact candidate set."""
    return _calibration_impact_usage_query(
        equipment_id=equipment_id, start_at=start_at, end_at=end_at
    ).with_for_update()


def _calibration_impact_reliability_study_query(*, equipment_id: int, start_at: datetime | None, end_at: datetime):
    """Find reliability studies that used this equipment during the calibration interval."""
    query = select(LaboratoryReliabilityStudy).where(
        LaboratoryReliabilityStudy.equipment_id == equipment_id,
        LaboratoryReliabilityStudy.started_at.is_not(None),
        LaboratoryReliabilityStudy.started_at <= end_at,
    )
    if start_at is not None:
        query = query.where(or_(
            LaboratoryReliabilityStudy.completed_at.is_(None),
            LaboratoryReliabilityStudy.completed_at >= start_at,
        ))
    return query.order_by(
        LaboratoryReliabilityStudy.started_at, LaboratoryReliabilityStudy.id
    )


def _locked_calibration_impact_reliability_study_query(*, equipment_id: int, start_at: datetime | None, end_at: datetime):
    """Lock reliability study intervals while freezing the calibration impact scope."""
    return _calibration_impact_reliability_study_query(
        equipment_id=equipment_id, start_at=start_at, end_at=end_at
    ).with_for_update()


def _locked_calibration_impact_reliability_reports_query(study_ids: set[int]):
    return select(LaboratoryReliabilityReport).where(
        LaboratoryReliabilityReport.study_id.in_(study_ids)
    ).order_by(
        LaboratoryReliabilityReport.report_code,
        LaboratoryReliabilityReport.version,
        LaboratoryReliabilityReport.id,
    ).with_for_update()


def _locked_calibration_impact_reports_query(sample_ids: set[int]):
    return select(LaboratoryOptocouplerReport).where(
        LaboratoryOptocouplerReport.sample_id.in_(sample_ids),
        LaboratoryOptocouplerReport.status.in_(["approved", "superseded"]),
    ).order_by(LaboratoryOptocouplerReport.id).with_for_update()


def _calibration_impact_ic_electrical_query(*, equipment_id: int, start_at: datetime | None, end_at: datetime):
    query = select(ICElectricalMeasurement).where(
        ICElectricalMeasurement.equipment_id == equipment_id,
        ICElectricalMeasurement.measured_at <= end_at,
    )
    if start_at is not None:
        query = query.where(ICElectricalMeasurement.measured_at >= start_at)
    return query.order_by(ICElectricalMeasurement.measured_at, ICElectricalMeasurement.id)


def _locked_calibration_impact_ic_electrical_query(*, equipment_id: int, start_at: datetime | None, end_at: datetime):
    return _calibration_impact_ic_electrical_query(
        equipment_id=equipment_id, start_at=start_at, end_at=end_at
    ).with_for_update()


def _calibration_impact_ic_reliability_study_query(*, equipment_id: int, start_at: datetime | None, end_at: datetime):
    # A study with an unknown start timestamp cannot safely be excluded from
    # an adverse calibration interval. Include it so the reviewer must resolve
    # the missing chronology instead of silently omitting potentially affected work.
    query = select(ICReliabilityStudy).where(
        ICReliabilityStudy.equipment_id == equipment_id,
        or_(
            ICReliabilityStudy.started_at.is_(None),
            ICReliabilityStudy.started_at <= end_at,
        ),
    )
    if start_at is not None:
        query = query.where(or_(
            ICReliabilityStudy.started_at.is_(None),
            ICReliabilityStudy.completed_at.is_(None),
            ICReliabilityStudy.completed_at >= start_at,
        ))
    return query.order_by(ICReliabilityStudy.started_at, ICReliabilityStudy.id)


def _locked_calibration_impact_ic_reliability_study_query(*, equipment_id: int, start_at: datetime | None, end_at: datetime):
    return _calibration_impact_ic_reliability_study_query(
        equipment_id=equipment_id, start_at=start_at, end_at=end_at
    ).with_for_update()


def _locked_calibration_impact_ic_reliability_reports_query(study_ids: set[int]):
    return select(ICReliabilityReport).where(
        ICReliabilityReport.study_id.in_(study_ids) if study_ids else ICReliabilityReport.id == -1
    ).order_by(ICReliabilityReport.report_code, ICReliabilityReport.version, ICReliabilityReport.id).with_for_update()


def _calibration_impact_ic_package_query(*, equipment_id: int, start_at: datetime | None, end_at: datetime):
    query = select(ICPackageInspection).where(
        ICPackageInspection.equipment_id == equipment_id,
        ICPackageInspection.inspected_at <= end_at,
    )
    if start_at is not None:
        query = query.where(ICPackageInspection.inspected_at >= start_at)
    return query.order_by(ICPackageInspection.inspected_at, ICPackageInspection.id)


def _locked_calibration_impact_ic_package_query(*, equipment_id: int, start_at: datetime | None, end_at: datetime):
    return _calibration_impact_ic_package_query(
        equipment_id=equipment_id, start_at=start_at, end_at=end_at
    ).with_for_update()


def _locked_calibration_impact_assessment_query(assessment_id: int):
    return select(EquipmentCalibrationImpactAssessment).where(
        EquipmentCalibrationImpactAssessment.id == assessment_id
    ).with_for_update()


def _locked_calibration_report_action_query(action_id: int):
    return select(EquipmentCalibrationImpactReportAction).where(
        EquipmentCalibrationImpactReportAction.id == action_id
    ).with_for_update()


def _locked_calibration_retest_work_item_query(work_item_id: int):
    return select(EquipmentCalibrationRetestWorkItem).where(
        EquipmentCalibrationRetestWorkItem.id == work_item_id
    ).with_for_update()


@router.get("/{equipment_id}/calibration-impact/{calibration_id}")
async def calibration_impact_assessment_candidates(
    equipment_id: int,
    calibration_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """List candidate customer results for documented technical impact assessment."""
    equipment = await db.get(Equipment, equipment_id)
    if equipment is None:
        raise HTTPException(404, "Equipment not found")
    calibration = await db.get(EquipmentCalibration, calibration_id, with_for_update=True)
    if calibration is None or calibration.equipment_id != equipment_id:
        raise HTTPException(404, "Calibration record not found for this equipment")
    if calibration.result == "pass":
        raise HTTPException(409, "Impact candidate listing is intended for limited or failed calibration results")
    previous_pass = await db.scalar(
        select(EquipmentCalibration)
        .where(
            EquipmentCalibration.equipment_id == equipment_id,
            EquipmentCalibration.result == "pass",
            EquipmentCalibration.calibrated_at < calibration.calibrated_at,
        )
        .order_by(EquipmentCalibration.calibrated_at.desc(), EquipmentCalibration.id.desc())
        .limit(1)
    )
    start_at = previous_pass.calibrated_at if previous_pass else None
    rows = (await db.execute(_calibration_impact_query(
        equipment_id=equipment_id,
        start_at=start_at,
        end_at=calibration.calibrated_at,
    ))).all()
    candidates = [
        {
            "test_record_id": row.LaboratoryOptocouplerTestRecord.id,
            "sample_code": row.sample_code,
            "sample_model": row.sample_model,
            "unit_identifier": row.LaboratoryOptocouplerTestRecord.unit_identifier,
            "parameter_code": row.LaboratoryOptocouplerTestRecord.parameter_code,
            "measured_value": row.LaboratoryOptocouplerTestRecord.measured_value,
            "unit": row.LaboratoryOptocouplerTestRecord.unit,
            "verdict": row.LaboratoryOptocouplerTestRecord.verdict,
            "source_verdict": row.LaboratoryOptocouplerTestRecord.source_verdict,
            "measured_at": row.LaboratoryOptocouplerTestRecord.measured_at,
            "measurement_time_basis": row.LaboratoryOptocouplerTestRecord.measurement_time_basis,
            "import_batch_id": row.LaboratoryOptocouplerTestRecord.import_batch_id,
            "source_file_row": row.LaboratoryOptocouplerTestRecord.source_file_row,
            "method_version": row.LaboratoryOptocouplerTestRecord.method_version,
            "specification_revision": row.LaboratoryOptocouplerTestRecord.specification_revision,
        }
        for row in rows
    ]
    candidate_record_ids = {item["test_record_id"] for item in candidates}
    ic_electrical_rows = list((await db.scalars(_calibration_impact_ic_electrical_query(
        equipment_id=equipment_id, start_at=start_at, end_at=calibration.calibrated_at,
    ))).all())
    ic_package_rows = list((await db.scalars(_calibration_impact_ic_package_query(
        equipment_id=equipment_id, start_at=start_at, end_at=calibration.calibrated_at,
    ))).all())
    ic_reliability_studies = list((await db.scalars(_calibration_impact_ic_reliability_study_query(
        equipment_id=equipment_id, start_at=start_at, end_at=calibration.calibrated_at,
    ))).all())
    ic_reliability_study_ids = {study.id for study in ic_reliability_studies}
    ic_reliability_reports = list((await db.scalars(
        _locked_calibration_impact_ic_reliability_reports_query(ic_reliability_study_ids)
    )).all())
    candidate_ic_reliability_studies = [
        {
            "study_id": study.id, "study_number": study.study_number,
            "test_type": study.test_type, "status": study.status,
            "started_at": study.started_at, "completed_at": study.completed_at,
            "equipment_id": study.equipment_id,
        } for study in ic_reliability_studies
    ]
    candidate_ic_reliability_reports = [
        {
            "report_id": report.id, "report_code": report.report_code,
            "version": report.version, "status": report.status,
            "study_id": report.study_id,
        } for report in ic_reliability_reports
    ]
    candidate_ic_electrical_measurements = [
        {
            "measurement_id": row.id, "product_id": row.product_id,
            "lot_id": row.lot_id, "unit_identifier": row.unit_identifier,
            "parameter_code": row.parameter_code, "measured_value": row.measured_value,
            "unit": row.unit, "verdict": row.verdict, "measured_at": row.measured_at,
        } for row in ic_electrical_rows
    ]
    candidate_ic_package_inspections = [
        {
            "inspection_id": row.id, "product_id": row.product_id,
            "lot_id": row.lot_id, "unit_identifier": row.unit_identifier,
            "inspection_item": row.inspection_item, "result": row.result,
            "inspected_at": row.inspected_at,
        } for row in ic_package_rows
    ]
    usage_records = (await db.scalars(_calibration_impact_usage_query(
        equipment_id=equipment_id, start_at=start_at, end_at=calibration.calibrated_at,
    ))).all()
    candidate_usage_records = [
        {
            "usage_record_id": usage.id,
            "task_id": usage.task_id,
            "operator_user_id": usage.operator_user_id,
            "started_at": usage.started_at,
            "ended_at": usage.ended_at,
            "end_status": usage.end_status,
            "purpose": usage.purpose,
        }
        for usage in usage_records
    ]
    candidate_sample_ids = {row.LaboratoryOptocouplerTestRecord.sample_id for row in rows}
    issued_reports = []
    if candidate_sample_ids:
        reports = list((await db.scalars(
            select(LaboratoryOptocouplerReport)
            .where(
                LaboratoryOptocouplerReport.sample_id.in_(candidate_sample_ids),
                LaboratoryOptocouplerReport.status.in_(["approved", "superseded"]),
            )
            .order_by(LaboratoryOptocouplerReport.report_code, LaboratoryOptocouplerReport.version)
        )).all())
        issued_reports = _reports_referencing_test_records(reports, candidate_record_ids)

    return {
        "equipment_id": equipment_id,
        "calibration_id": calibration.id,
        "calibration_result": calibration.result,
        "calibrated_at": calibration.calibrated_at,
        "previous_passing_calibration_id": previous_pass.id if previous_pass else None,
        "assessment_window_start": start_at,
        "assessment_window_end": calibration.calibrated_at,
        "candidate_count": len(candidates),
        "candidate_usage_record_count": len(candidate_usage_records),
        "candidate_usage_records": candidate_usage_records,
        "candidate_ic_electrical_measurement_count": len(candidate_ic_electrical_measurements),
        "candidate_ic_electrical_measurements": candidate_ic_electrical_measurements,
        "candidate_ic_package_inspection_count": len(candidate_ic_package_inspections),
        "candidate_ic_package_inspections": candidate_ic_package_inspections,
        "candidate_ic_reliability_study_count": len(candidate_ic_reliability_studies),
        "candidate_ic_reliability_studies": candidate_ic_reliability_studies,
        "affected_ic_reliability_report_count": len(candidate_ic_reliability_reports),
        "affected_ic_reliability_reports": candidate_ic_reliability_reports,
        "affected_issued_report_count": len(issued_reports),
        "affected_issued_report_candidates": issued_reports,
        "assessment_status": "technical_review_required",
        "notice": "These are candidate records only. A competent person must assess measurement impact, uncertainty, affected reports and customer notification; this endpoint does not declare results invalid or automatically notify customers. Records marked import_time_fallback use the file-import time rather than a verified test-system measurement time; verify the original export before making a calibration-impact decision.",
        "candidate_records": candidates,
    }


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


@router.get("/{equipment_id}/calibrations/paged")
async def list_calibrations_paged(
    equipment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    return await _equipment_history_page(db, equipment_id, EquipmentCalibration, EquipmentCalibration.calibrated_at, limit, offset)


@router.post("/{equipment_id}/checks", status_code=201)
async def add_check(
    equipment_id: int,
    payload: CheckCreate,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    equipment = await db.get(Equipment, equipment_id, with_for_update=True)
    if equipment is None:
        raise HTTPException(404, "Equipment not found")
    _validate_equipment_not_in_use(equipment.status)
    await _ensure_no_active_equipment_usage(db, equipment_id=equipment.id)
    item = EquipmentCheck(equipment_id=equipment.id, performed_by=actor.id, checked_at=payload.checked_at or datetime.now(timezone.utc), **payload.model_dump(exclude={"checked_at"}))
    db.add(item)
    if payload.result != "pass":
        equipment.status = "out_of_service"
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="equipment.check.record", entity_type="equipment", entity_id=str(equipment.id), details=_equipment_check_audit_details(equipment=equipment, item=item))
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


@router.get("/{equipment_id}/checks/paged")
async def list_checks_paged(
    equipment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    return await _equipment_history_page(db, equipment_id, EquipmentCheck, EquipmentCheck.checked_at, limit, offset)


@router.post("/{equipment_id}/maintenance", status_code=201)
async def add_maintenance(
    equipment_id: int,
    payload: MaintenanceCreate,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    equipment = await db.get(Equipment, equipment_id, with_for_update=True)
    if equipment is None:
        raise HTTPException(404, "Equipment not found")
    _validate_equipment_not_in_use(equipment.status)
    await _ensure_no_active_equipment_usage(db, equipment_id=equipment.id)
    latest_maintenance = await db.scalar(
        select(EquipmentMaintenance)
        .where(EquipmentMaintenance.equipment_id == equipment.id)
        .order_by(EquipmentMaintenance.performed_at.desc(), EquipmentMaintenance.id.desc())
        .limit(1)
        .with_for_update()
    )
    updates_current_schedule = _should_apply_maintenance_to_equipment_state(
        performed_at=payload.performed_at,
        latest_performed_at=latest_maintenance.performed_at if latest_maintenance else None,
    )
    item = EquipmentMaintenance(equipment_id=equipment.id, performed_by=actor.id, **payload.model_dump())
    db.add(item)
    if updates_current_schedule:
        equipment.maintenance_due_at = payload.next_due_at
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="equipment.maintenance.record", entity_type="equipment", entity_id=str(equipment.id), details=_maintenance_audit_details(equipment=equipment, item=item))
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


@router.get("/{equipment_id}/maintenance/paged")
async def list_maintenance_paged(
    equipment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    return await _equipment_history_page(db, equipment_id, EquipmentMaintenance, EquipmentMaintenance.performed_at, limit, offset)


@router.post("/{equipment_id}/calibrations/{calibration_id}/impact-assessments", status_code=201)
async def create_calibration_impact_assessment(
    equipment_id: int,
    calibration_id: int,
    payload: CalibrationImpactAssessmentCreate,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    equipment = await db.get(Equipment, equipment_id, with_for_update=True)
    calibration = await db.get(EquipmentCalibration, calibration_id, with_for_update=True)
    if equipment is None:
        raise HTTPException(404, "Equipment not found")
    if calibration is None or calibration.equipment_id != equipment_id:
        raise HTTPException(404, "Calibration record not found for this equipment")
    if calibration.result == "pass":
        raise HTTPException(409, "A passing calibration does not require an adverse calibration impact assessment")
    certificate_evidence = await _calibration_certificate_evidence_snapshot(db, calibration_id=calibration.id)
    existing = await db.scalar(select(EquipmentCalibrationImpactAssessment.id).where(
        EquipmentCalibrationImpactAssessment.calibration_id == calibration_id
    ).with_for_update())
    if existing is not None:
        raise HTTPException(409, "An impact assessment already exists for this calibration")

    previous_pass = await db.scalar(
        select(EquipmentCalibration)
        .where(
            EquipmentCalibration.equipment_id == equipment_id,
            EquipmentCalibration.result == "pass",
            EquipmentCalibration.calibrated_at < calibration.calibrated_at,
        )
        .order_by(EquipmentCalibration.calibrated_at.desc(), EquipmentCalibration.id.desc())
        .limit(1)
        .with_for_update()
    )
    rows = (await db.execute(_locked_calibration_impact_query(
        equipment_id=equipment_id,
        start_at=previous_pass.calibrated_at if previous_pass else None,
        end_at=calibration.calibrated_at,
    ))).all()
    interval_start = previous_pass.calibrated_at if previous_pass else None
    usage_records = list((await db.scalars(_locked_calibration_impact_usage_query(
        equipment_id=equipment_id, start_at=interval_start, end_at=calibration.calibrated_at,
    ))).all())
    reliability_studies = list((await db.scalars(_locked_calibration_impact_reliability_study_query(
        equipment_id=equipment_id, start_at=interval_start, end_at=calibration.calibrated_at,
    ))).all())
    reliability_study_ids = {study.id for study in reliability_studies}
    reliability_reports = list((await db.scalars(
        _locked_calibration_impact_reliability_reports_query(reliability_study_ids)
    )).all()) if reliability_study_ids else []
    ic_electrical = list((await db.scalars(_locked_calibration_impact_ic_electrical_query(
        equipment_id=equipment_id, start_at=interval_start, end_at=calibration.calibrated_at,
    ))).all())
    ic_package = list((await db.scalars(_locked_calibration_impact_ic_package_query(
        equipment_id=equipment_id, start_at=interval_start, end_at=calibration.calibrated_at,
    ))).all())
    ic_reliability_studies = list((await db.scalars(_locked_calibration_impact_ic_reliability_study_query(
        equipment_id=equipment_id, start_at=interval_start, end_at=calibration.calibrated_at,
    ))).all())
    ic_reliability_study_ids = {study.id for study in ic_reliability_studies}
    ic_reliability_reports = list((await db.scalars(
        _locked_calibration_impact_ic_reliability_reports_query(ic_reliability_study_ids)
    )).all())
    test_record_ids = sorted({row.LaboratoryOptocouplerTestRecord.id for row in rows})
    sample_ids = {row.LaboratoryOptocouplerTestRecord.sample_id for row in rows}
    report_ids = []
    if sample_ids and test_record_ids:
        reports = list((await db.scalars(
            _locked_calibration_impact_reports_query(sample_ids)
        )).all())
        report_ids = sorted(
            item["report_id"]
            for item in _reports_referencing_test_records(reports, set(test_record_ids))
        )
    item = EquipmentCalibrationImpactAssessment(
        equipment_id=equipment_id,
        calibration_id=calibration_id,
        candidate_test_record_ids=test_record_ids,
        candidate_ic_electrical_measurement_ids=sorted(row.id for row in ic_electrical),
        candidate_ic_package_inspection_ids=sorted(row.id for row in ic_package),
        candidate_ic_reliability_study_ids=sorted(ic_reliability_study_ids),
        affected_ic_reliability_report_ids=sorted(report.id for report in ic_reliability_reports),
        candidate_usage_record_ids=sorted(item.id for item in usage_records),
        candidate_task_ids=sorted({item.task_id for item in usage_records}),
        candidate_reliability_study_ids=sorted(reliability_study_ids),
        affected_report_ids=report_ids,
        affected_reliability_report_ids=sorted(report.id for report in reliability_reports),
        assessment_rationale=payload.assessment_rationale,
        evidence_reference=payload.evidence_reference,
        status="pending",
        created_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.assessment.create",
        entity_type="equipment_calibration_impact_assessment", entity_id=str(item.id),
        details=_calibration_impact_assessment_audit_details(item, certificate_evidence=certificate_evidence),
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/calibration-impact-assessments/{assessment_id}/review")
async def review_calibration_impact_assessment(
    assessment_id: int,
    payload: CalibrationImpactAssessmentReview,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(EquipmentCalibrationImpactAssessment, assessment_id)
    if candidate is None:
        raise HTTPException(404, "Calibration impact assessment not found")
    equipment = await db.get(Equipment, candidate.equipment_id, with_for_update=True)
    calibration = await db.get(EquipmentCalibration, candidate.calibration_id, with_for_update=True)
    if equipment is None or calibration is None or calibration.equipment_id != equipment.id:
        raise HTTPException(409, "Assessment equipment or calibration source is no longer valid")
    item = await db.scalar(_locked_calibration_impact_assessment_query(assessment_id))
    if item is None or item.calibration_id != calibration.id:
        raise HTTPException(409, "Calibration impact assessment relationship changed during review")
    _validate_impact_assessment_review(status=item.status, created_by=item.created_by, actor_id=actor.id)
    certificate_evidence = await _calibration_certificate_evidence_snapshot(db, calibration_id=calibration.id)
    previous_pass = await db.scalar(
        select(EquipmentCalibration)
        .where(
            EquipmentCalibration.equipment_id == equipment.id,
            EquipmentCalibration.result == "pass",
            EquipmentCalibration.calibrated_at < calibration.calibrated_at,
        )
        .order_by(EquipmentCalibration.calibrated_at.desc(), EquipmentCalibration.id.desc())
        .limit(1)
        .with_for_update()
    )
    start_at = previous_pass.calibrated_at if previous_pass else None
    current_rows = (await db.execute(_locked_calibration_impact_query(
        equipment_id=equipment.id, start_at=start_at, end_at=calibration.calibrated_at,
    ))).all()
    current_usage = list((await db.scalars(_locked_calibration_impact_usage_query(
        equipment_id=equipment.id, start_at=start_at, end_at=calibration.calibrated_at,
    ))).all())
    current_reliability_studies = list((await db.scalars(
        _locked_calibration_impact_reliability_study_query(
            equipment_id=equipment.id, start_at=start_at, end_at=calibration.calibrated_at,
        )
    )).all())
    current_reliability_study_ids = {study.id for study in current_reliability_studies}
    current_reliability_reports = list((await db.scalars(
        _locked_calibration_impact_reliability_reports_query(current_reliability_study_ids)
    )).all()) if current_reliability_study_ids else []
    current_ic_electrical = list((await db.scalars(_locked_calibration_impact_ic_electrical_query(
        equipment_id=equipment.id, start_at=start_at, end_at=calibration.calibrated_at,
    ))).all())
    current_ic_package = list((await db.scalars(_locked_calibration_impact_ic_package_query(
        equipment_id=equipment.id, start_at=start_at, end_at=calibration.calibrated_at,
    ))).all())
    current_ic_reliability_studies = list((await db.scalars(_locked_calibration_impact_ic_reliability_study_query(
        equipment_id=equipment.id, start_at=start_at, end_at=calibration.calibrated_at,
    ))).all())
    current_ic_reliability_study_ids = {study.id for study in current_ic_reliability_studies}
    current_ic_reliability_reports = list((await db.scalars(
        _locked_calibration_impact_ic_reliability_reports_query(current_ic_reliability_study_ids)
    )).all())
    current_test_ids = {row.LaboratoryOptocouplerTestRecord.id for row in current_rows}
    current_sample_ids = {row.LaboratoryOptocouplerTestRecord.sample_id for row in current_rows}
    current_report_ids = set()
    if current_test_ids and current_sample_ids:
        current_reports = list((await db.scalars(_locked_calibration_impact_reports_query(current_sample_ids))).all())
        current_report_ids = {
            report["report_id"]
            for report in _reports_referencing_test_records(current_reports, current_test_ids)
        }
    _validate_calibration_impact_snapshot(
        recorded_test_ids=item.candidate_test_record_ids or [], current_test_ids=current_test_ids,
        recorded_ic_electrical_ids=item.candidate_ic_electrical_measurement_ids or [],
        current_ic_electrical_ids={row.id for row in current_ic_electrical},
        recorded_ic_package_ids=item.candidate_ic_package_inspection_ids or [],
        current_ic_package_ids={row.id for row in current_ic_package},
        recorded_ic_reliability_study_ids=getattr(item, "candidate_ic_reliability_study_ids", None) or [],
        current_ic_reliability_study_ids=current_ic_reliability_study_ids,
        recorded_ic_reliability_report_ids=getattr(item, "affected_ic_reliability_report_ids", None) or [],
        current_ic_reliability_report_ids={report.id for report in current_ic_reliability_reports},
        recorded_usage_ids=item.candidate_usage_record_ids or [],
        current_usage_ids={usage.id for usage in current_usage},
        recorded_task_ids=item.candidate_task_ids or [],
        current_task_ids={usage.task_id for usage in current_usage},
        recorded_report_ids=item.affected_report_ids or [], current_report_ids=current_report_ids,
        recorded_reliability_study_ids=item.candidate_reliability_study_ids or [],
        current_reliability_study_ids=current_reliability_study_ids,
        recorded_reliability_report_ids=item.affected_reliability_report_ids or [],
        current_reliability_report_ids={report.id for report in current_reliability_reports},
    )
    item.disposition = payload.disposition
    item.review_notes = payload.review_notes
    item.status = "reviewed"
    item.reviewed_by = actor.id
    item.reviewed_at = datetime.now(timezone.utc)
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.assessment.review",
        entity_type="equipment_calibration_impact_assessment", entity_id=str(item.id),
        details=_calibration_impact_assessment_audit_details(item, certificate_evidence=certificate_evidence),
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/{equipment_id}/calibration-impact-assessments")
async def list_calibration_impact_assessments(
    equipment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(Equipment, equipment_id) is None:
        raise HTTPException(404, "Equipment not found")
    return list((await db.scalars(
        select(EquipmentCalibrationImpactAssessment)
        .where(EquipmentCalibrationImpactAssessment.equipment_id == equipment_id)
        .order_by(EquipmentCalibrationImpactAssessment.created_at.desc(), EquipmentCalibrationImpactAssessment.id.desc())
    )).all())


@router.get("/{equipment_id}/calibration-impact-assessments/paged")
async def list_calibration_impact_assessments_paged(
    equipment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    return await _equipment_history_page(
        db, equipment_id, EquipmentCalibrationImpactAssessment,
        EquipmentCalibrationImpactAssessment.created_at, limit, offset,
    )


@router.post("/calibration-impact-assessments/{assessment_id}/nonconformities", status_code=201)
async def link_calibration_impact_nonconformity(
    assessment_id: int,
    payload: CalibrationImpactNonconformityLinkCreate,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    assessment = await db.scalar(_locked_calibration_impact_assessment_query(assessment_id))
    if assessment is None:
        raise HTTPException(404, "Calibration impact assessment not found")
    nc = await db.get(Nonconformity, payload.nonconformity_id, with_for_update=True)
    if nc is None:
        raise HTTPException(404, "Nonconformity not found")
    existing = await db.scalar(
        select(EquipmentCalibrationImpactNonconformity.id).where(
            EquipmentCalibrationImpactNonconformity.assessment_id == assessment_id,
            EquipmentCalibrationImpactNonconformity.nonconformity_id == nc.id,
        )
    )
    _validate_calibration_impact_nc_link(
        assessment_status=assessment.status,
        nc_status=nc.status,
        already_linked=existing is not None,
    )
    item = EquipmentCalibrationImpactNonconformity(
        assessment_id=assessment.id,
        nonconformity_id=nc.id,
        linkage_reason=payload.linkage_reason,
        linked_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.nonconformity.link",
        entity_type="equipment_calibration_impact_assessment", entity_id=str(assessment.id),
        details={"nonconformity_id": nc.id, "link_id": item.id, "linkage_reason": payload.linkage_reason},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/calibration-impact-assessments/{assessment_id}/nonconformities")
async def list_calibration_impact_nonconformities(
    assessment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(EquipmentCalibrationImpactAssessment, assessment_id) is None:
        raise HTTPException(404, "Calibration impact assessment not found")
    return list((await db.scalars(
        select(EquipmentCalibrationImpactNonconformity)
        .where(EquipmentCalibrationImpactNonconformity.assessment_id == assessment_id)
        .order_by(EquipmentCalibrationImpactNonconformity.linked_at, EquipmentCalibrationImpactNonconformity.id)
    )).all())


def _calibration_impact_report_action_integrity(*, candidate_report_ids: list[int], actions: list[Any], disposition: str | None) -> list[dict[str, Any]]:
    """Expose missing, duplicate, out-of-scope and mismatched report disposition links."""
    warnings: list[dict[str, Any]] = []
    if (not isinstance(candidate_report_ids, list)
            or any(type(value) is not int or value <= 0 for value in candidate_report_ids)
            or len(candidate_report_ids) != len(set(candidate_report_ids))):
        return [{"code": "invalid_affected_report_snapshot"}]
    expected_action = _expected_report_action(disposition) if disposition in {
        "no_impact", "retest_required", "report_restriction", "report_revision", "report_withdrawal"
    } else None
    by_report: dict[int, list[Any]] = {}
    for action in actions:
        report_id = getattr(action, "report_id", None)
        if type(report_id) is not int or report_id <= 0:
            warnings.append({"code": "invalid_report_action_report_id", "action_id": getattr(action, "id", None)})
            continue
        by_report.setdefault(report_id, []).append(action)
        if report_id not in set(candidate_report_ids):
            warnings.append({"code": "report_action_outside_affected_snapshot", "action_id": getattr(action, "id", None), "report_id": report_id})
    for report_id in candidate_report_ids:
        linked = by_report.get(report_id, [])
        if not linked:
            warnings.append({"code": "missing_report_disposition_action", "report_id": report_id})
        elif len(linked) > 1:
            warnings.append({"code": "duplicate_report_disposition_actions", "report_id": report_id, "action_ids": sorted(getattr(item, "id", 0) for item in linked)})
        for action in linked:
            if expected_action is not None and getattr(action, "action_type", None) != expected_action:
                warnings.append({"code": "report_disposition_action_mismatch", "action_id": getattr(action, "id", None), "report_id": report_id, "expected_action": expected_action, "actual_action": getattr(action, "action_type", None)})
    return warnings

@router.get("/calibration-impact-assessments/{assessment_id}/report-actions")
async def list_calibration_impact_report_actions(
    assessment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Return a traceable action register, including outstanding customer/report dispositions."""
    assessment = await db.get(EquipmentCalibrationImpactAssessment, assessment_id)
    if assessment is None:
        raise HTTPException(404, "Calibration impact assessment not found")
    rows = (await db.execute(
        select(EquipmentCalibrationImpactReportAction, LaboratoryOptocouplerReport)
        .join(
            LaboratoryOptocouplerReport,
            LaboratoryOptocouplerReport.id == EquipmentCalibrationImpactReportAction.report_id,
        )
        .where(EquipmentCalibrationImpactReportAction.assessment_id == assessment_id)
        .order_by(
            EquipmentCalibrationImpactReportAction.created_at,
            EquipmentCalibrationImpactReportAction.id,
        )
    )).all()
    actions = []
    for action, report in rows:
        actions.append({
            "id": action.id,
            "assessment_id": action.assessment_id,
            "report_id": action.report_id,
            "report_code": report.report_code,
            "report_version": report.version,
            "report_status": report.status,
            "action_type": action.action_type,
            "status": action.status,
            "rationale": action.rationale,
            "evidence_reference": action.evidence_reference,
            "replacement_report_id": action.replacement_report_id,
            "created_by": action.created_by,
            "created_at": action.created_at,
            "completed_by": action.completed_by,
            "completed_at": action.completed_at,
        })
    integrity_warnings = _calibration_impact_report_action_integrity(
        candidate_report_ids=assessment.affected_report_ids or [],
        actions=[row[0] for row in rows], disposition=assessment.disposition,
    )
    return {
        "assessment_id": assessment.id,
        "assessment_status": assessment.status,
        "disposition": assessment.disposition,
        "candidate_report_count": len(assessment.affected_report_ids or []),
        "action_count": len(actions),
        "completed_count": sum(1 for item in actions if item["status"] == "completed"),
        "outstanding_count": sum(1 for item in actions if item["status"] != "completed"),
        "integrity_status": "consistent" if not integrity_warnings else "attention_required",
        "integrity_warnings": integrity_warnings,
        "actions": actions,
    }


@router.post("/calibration-impact-assessments/{assessment_id}/report-actions", status_code=201)
async def create_calibration_impact_report_action(
    assessment_id: int,
    payload: CalibrationImpactReportActionCreate,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(EquipmentCalibrationImpactAssessment, assessment_id)
    if candidate is None:
        raise HTTPException(404, "Calibration impact assessment not found")
    assessment = await db.get(EquipmentCalibrationImpactAssessment, assessment_id, with_for_update=True)
    if assessment is None or assessment.calibration_id != candidate.calibration_id:
        raise HTTPException(409, "Calibration impact assessment changed while preparing report action")
    report = await db.get(LaboratoryOptocouplerReport, payload.report_id, with_for_update=True)
    if report is None:
        raise HTTPException(404, "Affected report not found")
    if report.status not in {"approved", "superseded"}:
        raise HTTPException(409, "Only an issued report can receive a calibration impact action")
    existing = await db.scalar(select(EquipmentCalibrationImpactReportAction.id).where(
        EquipmentCalibrationImpactReportAction.assessment_id == assessment_id,
        EquipmentCalibrationImpactReportAction.report_id == payload.report_id,
    ))
    _validate_calibration_report_action(
        assessment_status=assessment.status,
        disposition=assessment.disposition,
        action_type=payload.action_type,
        report_is_candidate=payload.report_id in (assessment.affected_report_ids or []),
        already_exists=existing is not None,
    )
    item = EquipmentCalibrationImpactReportAction(
        assessment_id=assessment.id, report_id=report.id,
        action_type=payload.action_type, rationale=payload.rationale,
        created_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.report_action.create",
        entity_type="equipment_calibration_impact_report_action", entity_id=str(item.id),
        details={"assessment_id": assessment.id, "report_id": report.id, "action_type": item.action_type},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/calibration-impact-report-actions/{action_id}/complete")
async def complete_calibration_impact_report_action(
    action_id: int,
    payload: CalibrationImpactReportActionComplete,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(EquipmentCalibrationImpactReportAction, action_id)
    if candidate is None:
        raise HTTPException(404, "Report disposition action not found")
    assessment = await db.get(EquipmentCalibrationImpactAssessment, candidate.assessment_id, with_for_update=True)
    if assessment is None or assessment.status != "reviewed":
        raise HTTPException(409, "A reviewed calibration impact assessment is required to complete report actions")
    item = await db.scalar(_locked_calibration_report_action_query(action_id))
    if item is None or item.assessment_id != assessment.id:
        raise HTTPException(409, "Report action relationship changed during completion")
    if item.status != "planned":
        raise HTTPException(409, "Only planned report actions can be completed")
    report = await db.get(LaboratoryOptocouplerReport, item.report_id, with_for_update=True)
    replacement = None
    if payload.replacement_report_id is not None:
        replacement = await db.get(LaboratoryOptocouplerReport, payload.replacement_report_id, with_for_update=True)
        if replacement is None:
            raise HTTPException(404, "Replacement report not found")
    _validate_replacement_report(action_type=item.action_type, original_report=report, replacement_report=replacement)
    if item.action_type == "revise" and replacement is None:
        raise HTTPException(422, "Revision completion requires an approved replacement report")
    if item.action_type in {"revise", "withdraw"}:
        original_deliveries = list((await db.scalars(
            select(LaboratoryOptocouplerReportDelivery).where(
                LaboratoryOptocouplerReportDelivery.report_id == report.id
            ).order_by(LaboratoryOptocouplerReportDelivery.id).with_for_update()
        )).all())
        original_delivery_ids = [delivery.id for delivery in original_deliveries]
        replacement_delivery_count = 0
        notice_count = 0
        if item.action_type == "withdraw":
            if original_delivery_ids:
                notice_count = len((await db.scalars(
                    select(LaboratoryOptocouplerReportNotice.id).where(
                        LaboratoryOptocouplerReportNotice.original_delivery_id.in_(original_delivery_ids),
                        LaboratoryOptocouplerReportNotice.original_report_id == report.id,
                        LaboratoryOptocouplerReportNotice.notice_type == "recalled",
                        LaboratoryOptocouplerReportNotice.replacement_report_id.is_(None),
                        LaboratoryOptocouplerReportNotice.replacement_delivery_id.is_(None),
                    ).order_by(LaboratoryOptocouplerReportNotice.id).with_for_update()
                )).all())
            _validate_calibration_report_recall_closure(
                report_status=report.status,
                original_delivery_count=len(original_delivery_ids),
                recall_notice_count=notice_count,
            )
        elif original_delivery_ids:
            replacement_deliveries = list((await db.scalars(
                select(LaboratoryOptocouplerReportDelivery).where(
                    LaboratoryOptocouplerReportDelivery.report_id == replacement.id,
                    LaboratoryOptocouplerReportDelivery.replaces_delivery_id.in_(original_delivery_ids),
                ).order_by(LaboratoryOptocouplerReportDelivery.id).with_for_update()
            )).all())
            supersession_notices = list((await db.scalars(
                select(LaboratoryOptocouplerReportNotice).where(
                    LaboratoryOptocouplerReportNotice.original_delivery_id.in_(original_delivery_ids),
                    LaboratoryOptocouplerReportNotice.replacement_report_id == replacement.id,
                    LaboratoryOptocouplerReportNotice.notice_type == "superseded",
                ).order_by(LaboratoryOptocouplerReportNotice.id).with_for_update()
            )).all())
            _validate_calibration_report_revision_delivery_closure(
                original_deliveries=original_deliveries,
                replacement_deliveries=replacement_deliveries,
                supersession_notices=supersession_notices,
            )
            replacement_delivery_count = len(replacement_deliveries)
            notice_count = len(supersession_notices)
        _validate_report_action_customer_closure(
            action_type=item.action_type,
            original_delivery_count=len(original_delivery_ids),
            replacement_delivery_count=replacement_delivery_count,
            customer_notice_count=notice_count,
        )
    elif item.action_type == "retest":
        work_item = await db.scalar(select(EquipmentCalibrationRetestWorkItem).where(
            EquipmentCalibrationRetestWorkItem.report_action_id == item.id
        ).with_for_update())
        if work_item is None or work_item.retest_test_record_id is None:
            raise HTTPException(409, "A completed retest import and independent technical review are required")
        retest_result = await db.get(LaboratoryOptocouplerTestRecord, work_item.retest_test_record_id, with_for_update=True)
        _validate_calibration_retest_closure(
            status=work_item.status, verdict=retest_result.verdict if retest_result else None,
            actor_id=actor.id, creator_id=work_item.created_by, assignee_id=work_item.assigned_to,
            reviewer_id=work_item.reviewed_by, result_recorder_id=retest_result.recorded_by if retest_result else 0,
        )
        if work_item.report_id != report.id:
            raise HTTPException(409, "Retest work item does not apply to this report")
        work_item.status = "completed"
        work_item.completed_by = actor.id
        work_item.completed_at = datetime.now(timezone.utc)
    elif item.action_type == "restrict":
        restriction = await db.scalar(select(EquipmentCalibrationReportRestriction).where(
            EquipmentCalibrationReportRestriction.report_action_id == item.id
        ).with_for_update())
        now = datetime.now(timezone.utc)
        if restriction is None or restriction.status != "active":
            raise HTTPException(409, "A separately approved active report restriction is required before closing this action")
        if _as_utc(restriction.effective_at) > now or (
            restriction.expires_at is not None and _as_utc(restriction.expires_at) <= now
        ):
            raise HTTPException(409, "The approved report restriction is not currently effective")
        if restriction.report_id != report.id:
            raise HTTPException(409, "Restriction does not apply to this report")
    else:
        _validate_report_action_customer_closure(
            action_type=item.action_type,
            original_delivery_count=0,
            replacement_delivery_count=0,
            customer_notice_count=0,
        )
    item.evidence_reference = payload.evidence_reference
    item.replacement_report_id = replacement.id if replacement else None
    item.status = "completed"
    item.completed_by = actor.id
    item.completed_at = datetime.now(timezone.utc)
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.report_action.complete",
        entity_type="equipment_calibration_impact_report_action", entity_id=str(item.id),
        details={"report_id": item.report_id, "action_type": item.action_type,
                 "replacement_report_id": item.replacement_report_id, "evidence_reference": item.evidence_reference},
    )
    await db.commit()
    await db.refresh(item)
    return item



async def _has_failed_reviewed_calibration_retest(
    db: AsyncSession, action: EquipmentCalibrationImpactReportAction,
) -> bool:
    if action.action_type != "retest":
        return False
    work = await db.scalar(
        select(EquipmentCalibrationRetestWorkItem)
        .where(EquipmentCalibrationRetestWorkItem.report_action_id == action.id)
        .with_for_update()
    )
    if work is None or work.status != "reviewed" or work.retest_test_record_id is None:
        return False
    result = await db.get(
        LaboratoryOptocouplerTestRecord, work.retest_test_record_id, with_for_update=True,
    )
    return result is not None and result.verdict == "fail"


async def _ensure_pending_failed_retest_report_restriction(
    db: AsyncSession, *, work: EquipmentCalibrationRetestWorkItem,
    report: LaboratoryOptocouplerReport, actor_id: int,
) -> EquipmentCalibrationReportRestriction | None:
    """Create a pending, independently approvable use restriction for an issued report."""
    if report.status not in {"approved", "superseded"}:
        return None
    action = await db.scalar(_locked_calibration_report_action_query(work.report_action_id))
    if (
        action is None or action.report_id != report.id
        or action.action_type != "retest" or action.status != "planned"
    ):
        raise HTTPException(409, "The failed retest no longer has a planned matching report action")
    locked_report = await db.scalar(
        select(LaboratoryOptocouplerReport)
        .where(LaboratoryOptocouplerReport.id == report.id)
        .with_for_update()
    )
    if locked_report is None or locked_report.status not in {"approved", "superseded"}:
        raise HTTPException(409, "The issued report changed while the failed-retest restriction was being created")
    existing = await db.scalar(
        select(EquipmentCalibrationReportRestriction)
        .where(EquipmentCalibrationReportRestriction.report_action_id == action.id)
        .with_for_update()
    )
    if existing is not None:
        if existing.report_id != report.id:
            raise HTTPException(409, "The existing report restriction does not match the failed retest report")
        return existing
    item = EquipmentCalibrationReportRestriction(
        report_action_id=action.id,
        report_id=report.id,
        restriction_scope=(
            "Customer use and further distribution of this report pending investigation "
            "of a failed calibration-impact retest"
        ),
        reason=(
            f"Calibration-impact retest work item {work.id} failed; the original result "
            "cannot be relied upon until product impact and corrective action are resolved."
        ),
        effective_at=datetime.now(timezone.utc),
        expires_at=None,
        status="pending",
        created_by=actor_id,
    )
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor_id,
        action="equipment.calibration_impact.report_restriction.propose_from_failed_retest",
        entity_type="equipment_calibration_report_restriction", entity_id=str(item.id),
        details={
            "work_item_id": work.id, "action_id": action.id,
            "report_id": report.id, "restriction_status": item.status,
        },
    )
    return item


@router.post("/calibration-impact-report-actions/{action_id}/restriction", status_code=201)
async def create_calibration_report_restriction(
    action_id: int,
    payload: CalibrationReportRestrictionCreate,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    action_candidate = await db.get(EquipmentCalibrationImpactReportAction, action_id)
    if action_candidate is None:
        raise HTTPException(404, "Report disposition action not found")
    assessment = await db.scalar(_locked_calibration_impact_assessment_query(action_candidate.assessment_id))
    if assessment is None or assessment.status != "reviewed":
        raise HTTPException(409, "A reviewed calibration impact assessment is required to propose a report restriction")
    action = await db.scalar(_locked_calibration_report_action_query(action_id))
    if action is None or action.assessment_id != assessment.id:
        raise HTTPException(409, "The report action relationship changed while acquiring restriction locks")
    failed_retest = await _has_failed_reviewed_calibration_retest(db, action)
    _validate_calibration_report_restriction_action(
        action_type=action.action_type, action_status=action.status, failed_retest=failed_retest,
    )
    existing = await db.scalar(select(EquipmentCalibrationReportRestriction.id).where(
        EquipmentCalibrationReportRestriction.report_action_id == action.id
    ))
    if existing is not None:
        raise HTTPException(409, "A restriction proposal already exists for this action")
    report = await db.get(LaboratoryOptocouplerReport, action.report_id, with_for_update=True)
    if report is None or report.status not in {"approved", "superseded"}:
        raise HTTPException(409, "Only an issued report can receive a use restriction")
    now = datetime.now(timezone.utc)
    effective_at = _as_utc(payload.effective_at)
    if effective_at < now:
        raise HTTPException(422, "Restriction effective time cannot be in the past")
    item = EquipmentCalibrationReportRestriction(
        report_action_id=action.id, report_id=report.id,
        restriction_scope=payload.restriction_scope, reason=payload.reason,
        effective_at=payload.effective_at, expires_at=payload.expires_at,
        status="pending", created_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.report_restriction.create",
        entity_type="equipment_calibration_report_restriction", entity_id=str(item.id),
        details={"action_id": action.id, "report_id": report.id, "scope": item.restriction_scope},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/calibration-report-restrictions/{restriction_id}/approve")
async def approve_calibration_report_restriction(
    restriction_id: int,
    payload: CalibrationReportRestrictionApproval,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item, action, report = await _lock_calibration_report_restriction_for_approval(db, restriction_id)
    _validate_report_restriction_approval(status=item.status, created_by=item.created_by, actor_id=actor.id)
    failed_retest = await _has_failed_reviewed_calibration_retest(db, action)
    _validate_calibration_report_restriction_approval(
        action_type=action.action_type, action_status=action.status,
        action_report_id=action.report_id, restriction_report_id=item.report_id,
        report_status=report.status, failed_retest=failed_retest,
    )
    if item.expires_at is not None and _as_utc(item.expires_at) <= datetime.now(timezone.utc):
        raise HTTPException(409, "An expired restriction proposal cannot be approved")
    item.status = "active"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    item.approval_notes = payload.approval_notes
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.report_restriction.approve",
        entity_type="equipment_calibration_report_restriction", entity_id=str(item.id),
        details={"report_id": item.report_id, "approval_notes": item.approval_notes},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/calibration-report-restrictions/{restriction_id}/release")
async def release_calibration_report_restriction(
    restriction_id: int,
    payload: CalibrationReportRestrictionRelease,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    # Match report-action completion and delivery creation: report before restriction.
    # The parent report lock also prevents a concurrent delivery phantom.
    item, report = await _lock_calibration_report_restriction_for_release(db, restriction_id)
    _validate_report_restriction_release(
        status=item.status, created_by=item.created_by,
        approved_by=item.approved_by, actor_id=actor.id,
    )
    original_deliveries = (await db.scalars(
        _locked_report_restriction_delivery_query(item.report_id)
    )).all()
    recorded_notices = (await db.scalars(
        _locked_report_restriction_notice_query(item.id)
    )).all()
    original_delivery_ids = {delivery.id for delivery in original_deliveries}
    notified_delivery_ids = {notice.original_delivery_id for notice in recorded_notices}
    _validate_restriction_release_customer_notices(
        original_delivery_ids=original_delivery_ids, notified_delivery_ids=notified_delivery_ids,
    )
    item.status = "released"
    item.released_by = actor.id
    item.released_at = datetime.now(timezone.utc)
    item.release_reason = payload.release_reason
    item.release_evidence = payload.release_evidence
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.report_restriction.release",
        entity_type="equipment_calibration_report_restriction", entity_id=str(item.id),
        details={"report_id": item.report_id, "release_reason": item.release_reason,
                 "release_evidence": item.release_evidence},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/calibration-report-restrictions/{restriction_id}/notices", status_code=201)
async def record_calibration_report_restriction_notice(
    restriction_id: int,
    payload: CalibrationReportRestrictionNoticeCreate,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    # Serialize notice registration with restriction release so the release check
    # cannot miss a notice being committed concurrently.
    restriction = await db.get(
        EquipmentCalibrationReportRestriction, restriction_id, with_for_update=True
    )
    if restriction is None:
        raise HTTPException(404, "Report restriction not found")
    delivery = await db.get(LaboratoryOptocouplerReportDelivery, payload.original_delivery_id)
    if delivery is not None and delivery.report_id == restriction.report_id:
        existing_notice = await db.scalar(
            select(EquipmentCalibrationReportRestrictionNotice.id).where(
                EquipmentCalibrationReportRestrictionNotice.restriction_id == restriction.id,
                EquipmentCalibrationReportRestrictionNotice.original_delivery_id == delivery.id,
            )
        )
        if existing_notice is not None:
            raise HTTPException(409, "A customer notice is already recorded for this original delivery under this restriction")
    _validate_restriction_notice_recording(
        status=restriction.status, report_matches=delivery is not None and delivery.report_id == restriction.report_id,
        channel=payload.channel, recipient_email=delivery.recipient_email if delivery else None,
        sent_at=payload.sent_at, now=datetime.now(timezone.utc), expires_at=restriction.expires_at,
    )
    item = EquipmentCalibrationReportRestrictionNotice(
        restriction_id=restriction.id, original_delivery_id=delivery.id,
        channel=payload.channel, recipient_name=delivery.recipient_name,
        recipient_email=delivery.recipient_email, sent_at=payload.sent_at,
        evidence_reference=payload.evidence_reference, notes=payload.notes,
        recorded_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.report_restriction.notice",
        entity_type="equipment_calibration_report_restriction_notice", entity_id=str(item.id),
        details=_calibration_restriction_notice_audit_details(item),
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/calibration-report-restriction-notices/{notice_id}/acknowledge")
async def acknowledge_calibration_report_restriction_notice(
    notice_id: int,
    payload: CalibrationReportRestrictionAcknowledgement,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(EquipmentCalibrationReportRestrictionNotice, notice_id, with_for_update=True)
    if item is None:
        raise HTTPException(404, "Restriction notice not found")
    _validate_restriction_notice_acknowledgement(
        already_acknowledged=item.acknowledged_at is not None, sent_at=item.sent_at,
        acknowledged_at=payload.acknowledged_at, now=datetime.now(timezone.utc),
    )
    item.acknowledged_at = payload.acknowledged_at
    item.acknowledged_by_name = payload.acknowledged_by_name
    item.acknowledgement_reference = payload.acknowledgement_reference
    item.acknowledgement_recorded_by = actor.id
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.report_restriction.acknowledge",
        entity_type="equipment_calibration_report_restriction_notice", entity_id=str(item.id),
        details=_calibration_restriction_acknowledgement_audit_details(
            item,
            report_id=(await db.get(
                EquipmentCalibrationReportRestriction, item.restriction_id
            )).report_id,
        ),
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/calibration-report-restrictions/{restriction_id}/notices")
async def list_calibration_report_restriction_notices(
    restriction_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    restriction = await db.get(EquipmentCalibrationReportRestriction, restriction_id)
    if restriction is None:
        raise HTTPException(404, "Report restriction not found")
    return (await db.scalars(
        select(EquipmentCalibrationReportRestrictionNotice)
        .where(EquipmentCalibrationReportRestrictionNotice.restriction_id == restriction_id)
        .order_by(EquipmentCalibrationReportRestrictionNotice.sent_at.asc(),
                  EquipmentCalibrationReportRestrictionNotice.id.asc())
    )).all()


@router.get("/calibration-report-restrictions/{restriction_id}")
async def get_calibration_report_restriction(
    restriction_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(EquipmentCalibrationReportRestriction, restriction_id)
    if item is None:
        raise HTTPException(404, "Report restriction not found")
    return item


@router.post("/calibration-impact-report-actions/{action_id}/retest-work-items", status_code=201)
async def create_calibration_retest_work_item(
    action_id: int,
    payload: CalibrationRetestWorkItemCreate,
    actor: Annotated[User, Depends(require_permission("equipment.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(EquipmentCalibrationImpactReportAction, action_id)
    if candidate is None:
        raise HTTPException(404, "Report disposition action not found")
    assessment = await db.get(EquipmentCalibrationImpactAssessment, candidate.assessment_id, with_for_update=True)
    if assessment is None or assessment.status != "reviewed":
        raise HTTPException(409, "A reviewed calibration impact assessment is required before assigning a retest")
    action = await db.scalar(_locked_calibration_report_action_query(action_id))
    if action is None or action.assessment_id != assessment.id:
        raise HTTPException(409, "Retest action relationship changed during assignment")
    if action.action_type != "retest" or action.status != "planned":
        raise HTTPException(409, "A retest work item requires a planned retest action")
    if await db.scalar(select(EquipmentCalibrationRetestWorkItem.id).where(
        EquipmentCalibrationRetestWorkItem.report_action_id == action.id
    )) is not None:
        raise HTTPException(409, "A retest work item already exists for this action")
    report = await db.get(LaboratoryOptocouplerReport, action.report_id, with_for_update=True)
    original = await db.get(LaboratoryOptocouplerTestRecord, payload.original_test_record_id, with_for_update=True)
    assignee = await db.get(User, payload.assigned_to, with_for_update=True)
    if assessment is None or report is None or original is None or assignee is None or not assignee.is_active:
        raise HTTPException(404, "Assessment, report, original test record, or active assignee not found")
    if payload.original_test_record_id not in (assessment.candidate_test_record_ids or []):
        raise HTTPException(422, "The original test record is not part of this calibration impact assessment")
    if original.sample_id != report.sample_id or original.verdict != "fail":
        raise HTTPException(409, "Retest must target a failed original record belonging to the affected report sample")
    if original.equipment_id != assessment.equipment_id:
        raise HTTPException(409, "The original test record was not produced using the affected equipment")
    if original.recorded_by == payload.assigned_to:
        # Allowed operationally, but an independent reviewer is still mandatory; retain this as an audit fact.
        pass
    work = EquipmentCalibrationRetestWorkItem(
        report_action_id=action.id, assessment_id=assessment.id, report_id=report.id,
        original_test_record_id=original.id, assigned_to=payload.assigned_to,
        reason=payload.reason, status="assigned", created_by=actor.id,
    )
    db.add(work)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.retest.assign",
        entity_type="equipment_calibration_retest_work_item", entity_id=str(work.id),
        details={"action_id": action.id, "report_id": report.id, "original_test_record_id": original.id,
                 "assigned_to": payload.assigned_to, "reason": payload.reason},
    )
    await db.commit()
    await db.refresh(work)
    return work


@router.post("/calibration-retest-work-items/{work_item_id}/attach-result")
async def attach_calibration_retest_result(
    work_item_id: int,
    import_batch_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.opto_tests.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(EquipmentCalibrationRetestWorkItem, work_item_id)
    if candidate is None:
        raise HTTPException(404, "Retest work item not found")
    original_candidate, locked_sample = await _lock_calibration_retest_sample(
        db, candidate.original_test_record_id
    )
    assessment = await db.get(EquipmentCalibrationImpactAssessment, candidate.assessment_id, with_for_update=True)
    if assessment is None or assessment.status != "reviewed":
        raise HTTPException(409, "Retest work requires a reviewed calibration impact assessment")
    work = await db.scalar(_locked_calibration_retest_work_item_query(work_item_id))
    if (
        work is None or work.assessment_id != assessment.id
        or work.original_test_record_id != original_candidate.id
    ):
        raise HTTPException(409, "Retest work relationship changed while attaching result")
    if work.status != "assigned" or work.retest_test_record_id is not None:
        raise HTTPException(409, "Only an assigned retest work item without a result can accept a result")
    if actor.id != work.assigned_to:
        raise HTTPException(403, "Only the assigned testing person may attach the retest result")
    batch = await db.get(LaboratoryOptocouplerImportBatch, import_batch_id, with_for_update=True)
    if batch is None or batch.status != "committed" or batch.imported_by != actor.id:
        raise HTTPException(409, "A committed source-file import created by the assigned tester is required")
    original = await db.get(LaboratoryOptocouplerTestRecord, work.original_test_record_id, with_for_update=True)
    if original is None or original.sample_id != locked_sample.id:
        raise HTTPException(409, "The original failed result no longer belongs to the locked customer sample")
    if batch.retest_of_record_id != original.id:
        raise HTTPException(409, "The committed import batch does not reference this original failed result")
    link = await db.scalar(
        select(LaboratoryOptocouplerRetest)
        .join(
            LaboratoryOptocouplerTestRecord,
            LaboratoryOptocouplerTestRecord.id == LaboratoryOptocouplerRetest.retest_test_record_id,
        )
        .where(
            LaboratoryOptocouplerRetest.original_test_record_id == original.id,
            LaboratoryOptocouplerTestRecord.import_batch_id == batch.id,
            LaboratoryOptocouplerTestRecord.recorded_by == actor.id,
        )
    )
    if link is None:
        raise HTTPException(409, "The committed source batch has no matching immutable original-to-retest relationship")
    result = await db.get(LaboratoryOptocouplerTestRecord, link.retest_test_record_id, with_for_update=True)
    if result is None or result.import_batch_id != batch.id or result.recorded_by != actor.id:
        raise HTTPException(409, "The retest result does not match the assigned tester's committed source batch")
    work.retest_test_record_id = result.id
    work.import_batch_id = batch.id
    work.status = "result_imported"
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.retest.attach_result",
        entity_type="equipment_calibration_retest_work_item", entity_id=str(work.id),
        details={"retest_record_id": result.id, "import_batch_id": batch.id, "verdict": result.verdict},
    )
    await db.commit()
    await db.refresh(work)
    return {"work_item": work, "result_verdict": result.verdict, "nonconformity_required": result.verdict == "fail"}


@router.post("/calibration-retest-work-items/{work_item_id}/review")
async def review_calibration_retest_result(
    work_item_id: int,
    payload: CalibrationRetestReview,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(EquipmentCalibrationRetestWorkItem, work_item_id)
    if candidate is None:
        raise HTTPException(404, "Retest work item not found")
    assessment = await db.get(EquipmentCalibrationImpactAssessment, candidate.assessment_id, with_for_update=True)
    if assessment is None or assessment.status != "reviewed":
        raise HTTPException(409, "Retest review requires a reviewed calibration impact assessment")
    work = await db.scalar(_locked_calibration_retest_work_item_query(work_item_id))
    if work is None or work.assessment_id != assessment.id:
        raise HTTPException(409, "Retest work relationship changed during review")
    if work.retest_test_record_id is None:
        raise HTTPException(409, "Retest result is missing")
    result = await db.get(LaboratoryOptocouplerTestRecord, work.retest_test_record_id, with_for_update=True)
    if result is None:
        raise HTTPException(409, "Retest result is missing")
    _validate_calibration_retest_review(
        status=work.status, creator_id=work.created_by, assignee_id=work.assigned_to,
        result_recorder_id=result.recorded_by, actor_id=actor.id, verdict=result.verdict,
    )
    work.status = "reviewed"
    work.reviewed_by = actor.id
    work.reviewed_at = datetime.now(timezone.utc)
    work.review_notes = payload.review_notes
    linked_nonconformity = None
    if result.verdict == "fail":
        # Freeze the customer/product impact context at the point the failure
        # is independently reviewed. Delivery IDs let QA reconcile every
        # already-issued copy against the controlled customer-notice workflow.
        impact_report = await db.get(LaboratoryOptocouplerReport, work.report_id)
        if impact_report is None or impact_report.sample_id != result.sample_id:
            raise HTTPException(409, "The retest report is missing or no longer matches the failed sample")
        pending_restriction = await _ensure_pending_failed_retest_report_restriction(
            db, work=work, report=impact_report, actor_id=actor.id,
        )
        # The helper locks the report before we freeze its delivery population;
        # delivery creation uses the same parent-report lock.
        report_deliveries = list((await db.scalars(
            select(LaboratoryOptocouplerReportDelivery)
            .where(LaboratoryOptocouplerReportDelivery.report_id == impact_report.id)
            .order_by(LaboratoryOptocouplerReportDelivery.id)
            .with_for_update()
        )).all())
        impact_snapshot = _calibration_retest_product_customer_impact_snapshot(
            report=impact_report, deliveries=report_deliveries,
        )
        impact_snapshot["restriction_id"] = pending_restriction.id if pending_restriction else None
        impact_snapshot["restriction_status"] = pending_restriction.status if pending_restriction else None
        delivery_snapshot = impact_snapshot["original_deliveries"]
        # A failed retest is reviewable evidence, but it must never close the
        # calibration action. Create (or recover) the NC and append the link
        # in the same transaction so the failure cannot be left untracked.
        linked_nonconformity = await db.scalar(
            select(Nonconformity).where(
                Nonconformity.laboratory_optocoupler_test_record_id == result.id
            ).with_for_update()
        )
        if linked_nonconformity is None:
            linked_nonconformity = Nonconformity(
                nc_code=f"NC-CAL-RETEST-{work.id}",
                title=f"Calibration retest failed for sample {result.sample_id}",
                description=(
                    f"Calibration impact retest work item {work.id} failed. "
                    f"Original test record: {work.original_test_record_id}; "
                    f"retest test record: {result.id}; report: {work.report_id}. "
                    f"Independent review: {payload.review_notes}"
                ),
                source="calibration_retest",
                sample_id=result.sample_id,
                laboratory_optocoupler_test_record_id=result.id,
                immediate_action=(
                    "Keep the affected report/action open; assess product impact and initiate corrective action. "
                    + ("Reconcile and notify every recorded customer delivery through the controlled report-notice workflow."
                       if delivery_snapshot else
                       "Confirm whether any customer copy was issued before disposition.")
                ),
                risk_level="high",
                risk_assessment="A failed calibration-impact retest indicates the original result may remain unreliable; independent quality investigation is required.",
                created_by=actor.id,
            )
            db.add(linked_nonconformity)
            await db.flush()
            db.add(NonconformityEvent(
                nonconformity_id=linked_nonconformity.id,
                event_type="created",
                actor_id=actor.id,
                details={
                    "source": "calibration_retest",
                    "work_item_id": work.id,
                    "assessment_id": work.assessment_id,
                    "report_id": work.report_id,
                    "original_test_record_id": work.original_test_record_id,
                    "retest_test_record_id": result.id,
                    "verdict": result.verdict,
                    "review_notes": payload.review_notes,
                    "product_customer_impact_snapshot": impact_snapshot,
                },
            ))
            await write_audit(
                db, actor_user_id=actor.id, action="nonconformity.create_from_calibration_retest",
                entity_type="nonconformity", entity_id=str(linked_nonconformity.id),
                details={
                    "work_item_id": work.id,
                    "retest_test_record_id": result.id,
                    "product_customer_impact_snapshot": impact_snapshot,
                },
            )
        existing_link = await db.scalar(
            select(EquipmentCalibrationImpactNonconformity.id).where(
                EquipmentCalibrationImpactNonconformity.assessment_id == assessment.id,
                EquipmentCalibrationImpactNonconformity.nonconformity_id == linked_nonconformity.id,
            )
        )
        if existing_link is None:
            db.add(EquipmentCalibrationImpactNonconformity(
                assessment_id=assessment.id,
                nonconformity_id=linked_nonconformity.id,
                linkage_reason=(
                    f"Automatically linked after failed calibration-impact retest work item {work.id}; "
                    "the failure requires investigation and corrective action."
                ),
                linked_by=actor.id,
            ))
        db.add(NonconformityEvent(
            nonconformity_id=linked_nonconformity.id,
            event_type="calibration_retest_failure_escalated",
            actor_id=actor.id,
            details={
                "work_item_id": work.id,
                "assessment_id": assessment.id,
                "report_id": impact_report.id,
                "original_test_record_id": work.original_test_record_id,
                "retest_test_record_id": result.id,
                "product_customer_impact_snapshot": impact_snapshot,
                "capa_action_required": True,
                "required_follow_up": (
                    "Propose a correction/corrective action against this nonconformity; "
                    "obtain independent approval before implementation and independent "
                    "effectiveness verification before closure."
                ),
            },
        ))
        await write_audit(
            db, actor_user_id=actor.id, action="nonconformity.calibration_retest_escalated",
            entity_type="nonconformity", entity_id=str(linked_nonconformity.id),
            details={
                "work_item_id": work.id,
                "assessment_id": assessment.id,
                "report_id": impact_report.id,
                "capa_action_required": True,
            },
        )
    await write_audit(
        db, actor_user_id=actor.id, action="equipment.calibration_impact.retest.review",
        entity_type="equipment_calibration_retest_work_item", entity_id=str(work.id),
        details={
            "retest_record_id": result.id, "review_notes": payload.review_notes,
            "verdict": result.verdict,
            "nonconformity_id": linked_nonconformity.id if linked_nonconformity else None,
        },
    )
    await db.commit()
    await db.refresh(work)
    return work


@router.get("/calibration-impact-assessments/{assessment_id}/retest-work-items")
async def list_calibration_retest_work_items(
    assessment_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    assessment = await db.get(EquipmentCalibrationImpactAssessment, assessment_id)
    if assessment is None:
        raise HTTPException(404, "Calibration impact assessment not found")
    items = (await db.scalars(
        select(EquipmentCalibrationRetestWorkItem)
        .where(EquipmentCalibrationRetestWorkItem.assessment_id == assessment_id)
        .order_by(EquipmentCalibrationRetestWorkItem.created_at.desc(), EquipmentCalibrationRetestWorkItem.id.desc())
    )).all()
    return items


@router.get("/calibration-report-restrictions")
async def list_calibration_report_restrictions(
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    report_id: int | None = None,
    status: str | None = None,
):
    if status is not None and status not in {"pending", "active", "released"}:
        raise HTTPException(422, "Restriction status must be pending, active, or released")
    query = select(EquipmentCalibrationReportRestriction)
    if report_id is not None:
        query = query.where(EquipmentCalibrationReportRestriction.report_id == report_id)
    if status is not None:
        query = query.where(EquipmentCalibrationReportRestriction.status == status)
    query = query.order_by(EquipmentCalibrationReportRestriction.created_at.desc(), EquipmentCalibrationReportRestriction.id.desc())
    return (await db.scalars(query)).all()


@router.get("/calibration-report-restrictions/paged")
async def list_calibration_report_restrictions_paged(
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    report_id: int | None = None,
    status: str | None = None,
    limit: int = 100,
    offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be between 1 and 500 and offset must be non-negative")
    if status is not None and status not in {"pending", "active", "released"}:
        raise HTTPException(422, "Restriction status must be pending, active, or released")
    filtered = select(EquipmentCalibrationReportRestriction)
    if report_id is not None:
        filtered = filtered.where(EquipmentCalibrationReportRestriction.report_id == report_id)
    if status is not None:
        filtered = filtered.where(EquipmentCalibrationReportRestriction.status == status)
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    items = list((await db.scalars(
        filtered.order_by(
            EquipmentCalibrationReportRestriction.created_at.desc(),
            EquipmentCalibrationReportRestriction.id.desc(),
        ).offset(offset).limit(limit)
    )).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset,
            "has_more": offset + len(items) < total}


@router.get("/calibration-retest-work-items/{work_item_id}")
async def get_calibration_retest_work_item(
    work_item_id: int,
    _: Annotated[User, Depends(require_permission("equipment.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    work = await db.get(EquipmentCalibrationRetestWorkItem, work_item_id)
    if work is None:
        raise HTTPException(404, "Retest work item not found")
    result = await db.get(LaboratoryOptocouplerTestRecord, work.retest_test_record_id) if work.retest_test_record_id else None
    return {"work_item": work, "result": result}


