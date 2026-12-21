"""IC reliability, manual electrical test, package inspection and FA workflows."""
from datetime import datetime, timezone
import io
import hashlib
import json
import math
import os
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.personnel import require_current_authorization
from app.core.audit import write_audit
from app.core.config import settings
from app.core.security import require_permission
from app.db import get_db
from app.report_templates import load_report_template, report_identity_flowables, report_page_callback
from app.models.core import ControlledDocument, DocumentVersion, Equipment, EquipmentCalibrationImpactAssessment, Sample
from app.models.identity import User
from app.models.semiconductor import ICProduct, ICLot, ICTestRun
from app.models.optocoupler import ICOptocouplerSpecification
from app.models.quality import Nonconformity, NonconformityEvent, RawDataRecord, _canonical_raw_data_digest
from app.models.semiconductor_quality import ICFailureAnalysisEvidence, ICFailureAnalysisEvent, ICFailureAnalysisAttachment, ICPackageInspectionProfile
from app.models.semiconductor_quality import ICReliabilityStudy, ICReliabilityObservation, ICReliabilityReport, ICElectricalMeasurement, ICPackageInspection, ICFailureAnalysisCase, ICPackageInspectionReport

def _reject_boolean_integer(value):
    if isinstance(value, bool):
        raise ValueError("Boolean values are not valid semiconductor record identifiers")
    return value


def _reject_boolean_number(value):
    if isinstance(value, bool):
        raise ValueError("Boolean values are not valid measurement values")
    return value


router = APIRouter(prefix="/api/ic/quality", tags=["IC quality"])


async def _load_complete_ic_quality_rows(db: AsyncSession, query, batch_size: int = 500):
    """Read every matching historical row in bounded batches for legacy list clients."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)


async def _load_ic_quality_page(db: AsyncSession, query, *, limit: int, offset: int):
    """Return a stable, bounded page with total-count metadata."""
    total = int(await db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0)
    items = list((await db.scalars(query.limit(limit).offset(offset))).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset,
            "has_more": offset + len(items) < total}


def _locked_failure_case_query(case_id: int):
    """Serialize all mutations against the same FA case, including closure."""
    return select(ICFailureAnalysisCase).where(ICFailureAnalysisCase.id == case_id).with_for_update()


def _locked_failure_lot_query(lot_id: int):
    return select(ICLot).where(ICLot.id == lot_id).with_for_update()


def _locked_failure_test_run_query(run_id: int):
    return select(ICTestRun).where(ICTestRun.id == run_id).with_for_update()


def _is_report_identity_unique_conflict(
    error: IntegrityError, *, table_name: str, constraint_name: str,
) -> bool:
    """Recognize only the report-code/version uniqueness race, not unrelated DB errors."""
    diagnostic = getattr(getattr(error.orig, "diag", None), "constraint_name", None)
    if diagnostic == constraint_name:
        return True
    message = str(error.orig).lower()
    expected = f"unique constraint failed: {table_name}.report_code, {table_name}.version"
    return expected in message


async def _flush_initial_ic_report(
    db: AsyncSession, item: Any, *, table_name: str, constraint_name: str, conflict_message: str,
) -> None:
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        if _is_report_identity_unique_conflict(
            exc, table_name=table_name, constraint_name=constraint_name,
        ):
            raise HTTPException(409, conflict_message) from exc
        raise


def _locked_quality_report_query(report_model: Any, report_id: int):
    """Serialize review, approval and revision decisions for a report."""
    return select(report_model).where(report_model.id == report_id).with_for_update()


def _locked_reliability_report_for_study_query(*, study_id: int, report_id: int):
    return select(ICReliabilityReport).where(
        ICReliabilityReport.id == report_id,
        ICReliabilityReport.study_id == study_id,
    ).with_for_update()


def _locked_package_report_for_lot_query(*, lot_id: int, report_id: int):
    return select(ICPackageInspectionReport).where(
        ICPackageInspectionReport.id == report_id,
        ICPackageInspectionReport.lot_id == lot_id,
    ).with_for_update()


def _canonical_ic_report_snapshot(content: dict[str, Any]) -> str:
    """Serialize only strict JSON values so unsupported objects cannot be silently stringified."""
    payload = {key: value for key, value in content.items() if key != "snapshot_sha256"}
    try:
        return json.dumps(
            payload, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            409, "Report snapshot contains values that are not valid canonical JSON"
        ) from exc


def _seal_ic_report_snapshot(content: dict[str, Any]) -> str:
    """Embed a canonical digest in an IC report snapshot before it is persisted."""
    canonical = _canonical_ic_report_snapshot(content)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    content["snapshot_sha256"] = digest
    return digest


def _verify_ic_report_snapshot(content: dict[str, Any]) -> str:
    """Reject review, approval and export when a retained report snapshot was altered."""
    stored = content.get("snapshot_sha256")
    if not isinstance(stored, str) or len(stored) != 64 or any(ch not in "0123456789abcdef" for ch in stored):
        raise HTTPException(409, "Report snapshot has no valid integrity seal; review, approval and PDF export are blocked")
    canonical = _canonical_ic_report_snapshot(content)
    actual = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    if stored != actual:
        raise HTTPException(409, "Report snapshot integrity verification failed; review, approval and PDF export are blocked")
    return actual


def _locked_controlled_method_query(document_id: int):
    return select(ControlledDocument).where(
        ControlledDocument.id == document_id
    ).with_for_update()


def _locked_package_report_lot_query(lot_id: int):
    return select(ICLot).where(ICLot.id == lot_id).with_for_update()


def _locked_package_report_inspections_query(lot_id: int):
    return select(ICPackageInspection).where(
        ICPackageInspection.lot_id == lot_id
    ).order_by(
        ICPackageInspection.inspected_at, ICPackageInspection.id
    ).with_for_update()


def _locked_reliability_study_for_lot_query(*, lot_id: int, study_id: int):
    """Lock a reliability study only after its parent lot is locked."""
    return select(ICReliabilityStudy).where(
        ICReliabilityStudy.id == study_id,
        ICReliabilityStudy.lot_id == lot_id,
    ).with_for_update()


def _validate_reliability_observation_checkpoint(
    *, observation_time_hours: float, planned_observation_hours: list[float],
) -> None:
    """Only accept observations at explicitly approved study checkpoints."""
    if not any(
        math.isclose(observation_time_hours, point, rel_tol=0.0, abs_tol=1e-9)
        for point in planned_observation_hours
    ):
        raise HTTPException(
            409,
            "Observation time is not in the approved study schedule; revise the study before adding an unscheduled checkpoint",
        )


def _validate_reliability_unit_capacity(
    *, existing_unit_identifiers: set[str], new_unit_identifier: str, sample_quantity: int,
) -> None:
    """Prevent an observation log from silently exceeding the approved sample plan."""
    if new_unit_identifier not in existing_unit_identifiers and len(existing_unit_identifiers) >= sample_quantity:
        raise HTTPException(
            409,
            f"Study sample plan allows {sample_quantity} distinct units; add a formally revised study before recording another unit",
        )


def _validate_reliability_checkpoint_due(
    *, started_at: datetime | None, observation_time_hours: float, now: datetime,
) -> None:
    """Do not permit a future scheduled checkpoint to be recorded prematurely."""
    if started_at is None:
        raise HTTPException(409, "Reliability study start time is missing")
    start = started_at.replace(tzinfo=timezone.utc) if started_at.tzinfo is None else started_at.astimezone(timezone.utc)
    current = now.replace(tzinfo=timezone.utc) if now.tzinfo is None else now.astimezone(timezone.utc)
    elapsed_hours = max(0.0, (current - start).total_seconds() / 3600)
    if elapsed_hours + 1e-9 < observation_time_hours:
        raise HTTPException(
            409,
            f"Scheduled checkpoint {observation_time_hours:g} h is not due yet; elapsed study time is {elapsed_hours:.3f} h",
        )


def _locked_package_profile_query(profile_code: str, package_type: str):
    """Serialize activation of revisions sharing one package profile identity."""
    return (
        select(ICPackageInspectionProfile)
        .where(
            ICPackageInspectionProfile.profile_code == profile_code,
            ICPackageInspectionProfile.package_type == package_type,
        )
        .order_by(ICPackageInspectionProfile.id)
        .with_for_update()
    )


class ReliabilityStudyCreate(BaseModel):
    @field_validator("product_id", "lot_id", "sample_quantity", "equipment_id", "method_document_id", mode="before")
    @classmethod
    def reject_boolean_study_identifiers(cls, value):
        return _reject_boolean_integer(value)

    @field_validator("planned_duration_hours", mode="before")
    @classmethod
    def reject_boolean_duration(cls, value):
        return _reject_boolean_number(value)

    study_number: str = Field(min_length=1, max_length=100)
    product_id: int
    lot_id: int
    test_standard: str = Field(min_length=1, max_length=120)
    test_type: str = Field(min_length=1, max_length=60)
    sample_quantity: int = Field(gt=0)
    stress_conditions: dict[str, Any] = Field(min_length=1)
    planned_duration_hours: float = Field(gt=0, allow_inf_nan=False)
    planned_observation_hours: list[float] = Field(default_factory=list, max_length=100)
    equipment_id: int
    method_document_id: int
    method_version: str = Field(min_length=1, max_length=40)

    @model_validator(mode="after")
    def normalize_observation_schedule(self):
        schedule = self.planned_observation_hours or [self.planned_duration_hours]
        if any(not math.isfinite(point) or point < 0 or point > self.planned_duration_hours for point in schedule):
            raise ValueError("Observation schedule points must be finite and within the planned duration")
        if schedule != sorted(set(schedule)):
            raise ValueError("Observation schedule points must be unique and in ascending order")
        self.planned_observation_hours = schedule
        return self

    @field_validator("study_number", "test_standard", "test_type", "method_version")
    @classmethod
    def trim_required_study_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A non-empty study field is required")
        return value


class ReliabilityReportCreate(BaseModel):
    report_code: str = Field(min_length=3, max_length=80)

    @field_validator("report_code")
    @classmethod
    def clean_report_code(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Report code is required")
        return value


def _validate_reliability_report_technical_review(*, status: str, created_by: int, actor_id: int) -> None:
    if status != "draft":
        raise HTTPException(409, "Only draft reliability reports can enter technical review")
    if created_by == actor_id:
        raise HTTPException(403, "Reliability report author cannot review their own report")


def _validate_reliability_report_approval(
    *, status: str, created_by: int, technical_reviewed_by: int | None, actor_id: int
) -> None:
    if status != "technical_reviewed" or technical_reviewed_by is None:
        raise HTTPException(409, "Technical review is required before final reliability report approval")
    if actor_id in {created_by, technical_reviewed_by}:
        raise HTTPException(403, "Final approver must be independent of report author and technical reviewer")


def _reliability_report_view(item: ICReliabilityReport) -> dict[str, Any]:
    return {
        "id": item.id, "report_code": item.report_code, "version": item.version,
        "study_id": item.study_id, "status": item.status, "content": item.content,
        "created_by": item.created_by, "technical_reviewed_by": item.technical_reviewed_by,
        "technical_reviewed_at": item.technical_reviewed_at,
        "approved_by": item.approved_by, "approved_at": item.approved_at, "revision_reason": item.revision_reason,
        "supersedes_report_id": item.supersedes_report_id,
        "created_at": item.created_at,
    }


class ReliabilityObservationCreate(BaseModel):
    @field_validator("observation_time_hours", mode="before")
    @classmethod
    def reject_boolean_observation_time(cls, value):
        return _reject_boolean_number(value)

    observation_time_hours: float = Field(ge=0, allow_inf_nan=False)
    unit_identifier: str = Field(min_length=1, max_length=120)
    result: str = Field(pattern="^(pass|fail|invalid)$")
    measurements: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("unit_identifier")
    @classmethod
    def trim_unit_identifier(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Unit identifier is required")
        return value


class ElectricalMeasurementCreate(BaseModel):
    @field_validator("product_id", "lot_id", "equipment_id", "method_document_id", mode="before")
    @classmethod
    def reject_boolean_measurement_identifiers(cls, value):
        return _reject_boolean_integer(value)

    @field_validator("measured_value", mode="before")
    @classmethod
    def reject_boolean_measured_value(cls, value):
        return _reject_boolean_number(value)

    product_id: int
    lot_id: int | None = None
    unit_identifier: str
    parameter_code: str
    parameter_name: str
    measured_value: float = Field(allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=40)
    specification_revision: str = Field(min_length=1, max_length=40)
    test_conditions: dict[str, Any] = Field(default_factory=dict)
    equipment_id: int | None = None
    method_document_id: int | None = None
    method_version: str | None = None


class PackageInspectionCreate(BaseModel):
    @field_validator("product_id", "lot_id", "method_document_id", "profile_id", "equipment_id", mode="before")
    @classmethod
    def reject_boolean_inspection_identifiers(cls, value):
        return _reject_boolean_integer(value)

    product_id: int
    lot_id: int
    unit_identifier: str = Field(min_length=1, max_length=120)
    package_type: str = Field(min_length=1, max_length=100)
    inspection_item: str = Field(min_length=1, max_length=160)
    result: str = Field(pattern="^(pass|fail|conditional|not_applicable)$")
    defect_code: str | None = Field(default=None, max_length=60)
    evidence_reference: str | None = Field(default=None, max_length=500)
    inspection_data: dict[str, Any] = Field(default_factory=dict)
    method_document_id: int
    method_version: str = Field(min_length=1, max_length=40)
    profile_id: int
    equipment_id: int | None = None
    disposition: str = Field(default="pending", pattern="^(pending|accept|reject|rework|use_as_is)$")

    @model_validator(mode="after")
    def prevent_failed_package_acceptance(self):
        if self.result == "fail":
            if self.disposition in {"accept", "use_as_is"}:
                raise ValueError("A failed package inspection cannot be accepted or used as-is")
            if not self.defect_code:
                raise ValueError("A failed package inspection requires a defect code")
            if not self.evidence_reference and not self.inspection_data:
                raise ValueError("A failed package inspection requires evidence reference or structured inspection data")
        return self

    @field_validator("unit_identifier", "package_type", "inspection_item", "method_version")
    @classmethod
    def trim_package_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Package inspection fields cannot be blank")
        return value

    @field_validator("defect_code", "evidence_reference")
    @classmethod
    def trim_optional_package_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Optional package inspection text cannot be blank")
        return value


class FailureCaseCreate(BaseModel):
    @field_validator("product_id", "lot_id", "source_test_run_id", "owner_user_id", mode="before")
    @classmethod
    def reject_boolean_failure_case_identifiers(cls, value):
        return _reject_boolean_integer(value)

    case_number: str = Field(min_length=1, max_length=100)
    product_id: int
    lot_id: int | None = None
    unit_identifier: str = Field(min_length=1, max_length=120)
    source_test_run_id: int | None = None
    failure_symptom: str = Field(min_length=5, max_length=4000)
    owner_user_id: int | None = None

    @field_validator("case_number", "unit_identifier", "failure_symptom")
    @classmethod
    def clean_failure_case_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Failure case fields cannot be blank")
        return value


class FailureCaseUpdate(BaseModel):
    @field_validator("owner_user_id", mode="before")
    @classmethod
    def reject_boolean_owner_identifier(cls, value):
        return _reject_boolean_integer(value)

    failure_mode: str | None = Field(default=None, max_length=160)
    analysis_method: str | None = Field(default=None, max_length=160)
    root_cause: str | None = Field(default=None, max_length=4000)
    corrective_action: str | None = Field(default=None, max_length=4000)
    effectiveness_verification: str | None = Field(default=None, max_length=4000)
    evidence_references: list[str] | None = Field(default=None, max_length=100)
    owner_user_id: int | None = None

    @field_validator("failure_mode", "analysis_method", "root_cause", "corrective_action", "effectiveness_verification")
    @classmethod
    def trim_optional_analysis_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            raise ValueError("Analysis fields cannot be blank")
        return value

    @field_validator("evidence_references")
    @classmethod
    def validate_evidence_references(cls, values: list[str] | None) -> list[str] | None:
        if values is None:
            return None
        cleaned = [value.strip() for value in values]
        if any(not value or len(value) > 500 for value in cleaned):
            raise ValueError("Evidence references must be non-empty and at most 500 characters")
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("Evidence references must be unique")
        return cleaned


def _apply_electrical_failure_hold(*, lot: ICLot, nonconformity: Nonconformity, actor_id: int, held_at: datetime) -> bool:
    """Hold a lot when a recorded electrical measurement fails its approved specification."""
    if lot.status == "hold":
        return False
    if lot.status not in {"received", "in_testing", "tested"}:
        raise HTTPException(409, f"Lot status {lot.status} cannot enter electrical quality hold")
    lot.hold_previous_status = lot.status
    lot.hold_reason = f"电气检测 FAIL 自动隔离：{nonconformity.nc_code}"
    lot.hold_nc_id = nonconformity.id
    lot.held_by = actor_id
    lot.held_at = held_at
    lot.status = "hold"
    return True


def _apply_reliability_failure_hold(*, lot: ICLot, nonconformity: Nonconformity, actor_id: int, held_at: datetime) -> bool:
    """Atomically hold a lot after a failed reliability observation without overwriting prior hold evidence."""
    if lot.status == "hold":
        return False
    if lot.status not in {"received", "in_testing", "tested", "released"}:
        raise HTTPException(409, f"Lot status {lot.status} cannot enter reliability quality hold")
    lot.hold_previous_status = lot.status
    lot.hold_reason = f"可靠性试验 FAIL 自动隔离：{nonconformity.nc_code}"
    lot.hold_nc_id = nonconformity.id
    lot.held_by = actor_id
    lot.held_at = held_at
    lot.status = "hold"
    return True


def _validate_fa_raw_data_evidence_integrity(record: RawDataRecord) -> None:
    """Require a sealed, internally consistent raw-data snapshot before FA linkage."""
    values = getattr(record, "values", None)
    if not isinstance(values, dict):
        raise HTTPException(409, "FA raw-data evidence must contain a structured values object")
    try:
        calculated = _canonical_raw_data_digest(values)
    except (TypeError, ValueError):
        raise HTTPException(409, "FA raw-data evidence contains values that cannot be canonically verified")
    if not record.values_sha256 or calculated != record.values_sha256:
        raise HTTPException(409, "FA raw-data evidence failed its immutable values SHA-256 check")
    filename = record.source_filename
    source_digest = record.source_sha256
    if (filename is None) != (source_digest is None):
        raise HTTPException(409, "FA raw-data source filename and original-file digest must be retained together")
    if filename is not None and (not isinstance(filename, str) or not filename.strip()):
        raise HTTPException(409, "FA raw-data source filename cannot be blank")
    if source_digest is not None and (
        not isinstance(source_digest, str)
        or len(source_digest) != 64
        or any(character not in "0123456789abcdef" for character in source_digest)
    ):
        raise HTTPException(409, "FA raw-data original-file SHA-256 is malformed")


def _failure_case_attachment_is_intact(item: Any, storage_root: Path | None = None) -> bool:
    """Verify the exact retained FA evidence bytes before allowing case closure."""
    storage_key = getattr(item, "storage_key", None)
    digest = getattr(item, "sha256", None)
    size_bytes = getattr(item, "size_bytes", None)
    if (
        not isinstance(storage_key, str)
        or len(storage_key) != 32
        or any(character not in "0123456789abcdef" for character in storage_key)
        or type(size_bytes) is not int
        or size_bytes <= 0
        or not isinstance(digest, str)
        or len(digest) != 64
        or any(character not in "0123456789abcdef" for character in digest)
    ):
        return False
    root = (storage_root or Path(settings.attachment_storage_root)).expanduser().resolve()
    path = (root / storage_key).resolve()
    if path.parent != root or not path.is_file():
        return False
    try:
        if path.stat().st_size != size_bytes:
            return False
        hasher = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                hasher.update(chunk)
        actual = hasher.hexdigest()
    except OSError:
        return False
    return actual == digest


def _validate_failure_case_closure(case: Any, actor_user_id: int, evidence_count: int = 0) -> None:
    if case.status == "closed":
        raise HTTPException(409, "FA case is already closed")
    if case.created_by == actor_user_id:
        raise HTTPException(409, "FA case creator cannot approve closure of their own case")
    required = {
        "failure mode": case.failure_mode,
        "analysis method": case.analysis_method,
        "root cause": case.root_cause,
        "corrective action": case.corrective_action,
        "effectiveness verification": case.effectiveness_verification,
    }
    missing = [label for label, value in required.items() if not value or not value.strip()]
    if missing:
        raise HTTPException(409, "FA closure requires: " + ", ".join(missing))
    if evidence_count < 1:
        raise HTTPException(409, "FA closure requires at least one structured evidence link or uploaded attachment")


async def _active_method(db: AsyncSession, document_id: int, version: str) -> ControlledDocument:
    method = await db.scalar(_locked_controlled_method_query(document_id))
    if method is None or method.status != "active" or method.current_version != version:
        raise HTTPException(409, "An active controlled method with the exact current version is required")
    return method


async def _validate_package_profile_criteria_sources(db: AsyncSession, profile: ICPackageInspectionProfile) -> None:
    """Re-check every controlled acceptance source using a stable lock order."""
    if not profile.inspection_items:
        raise HTTPException(409, "Package inspection profile must contain inspection items")
    required_versions: dict[int, str] = {}
    for entry in profile.inspection_items:
        document_id = entry.get("criteria_document_id")
        document_version = entry.get("criteria_document_version")
        if (
            not isinstance(document_id, int)
            or isinstance(document_id, bool)
            or not isinstance(document_version, str)
            or not document_version.strip()
        ):
            raise HTTPException(409, "Every package profile item must retain its controlled criteria source")
        previous_version = required_versions.setdefault(document_id, document_version)
        if previous_version != document_version:
            raise HTTPException(409, "A package profile cannot reference multiple versions of the same controlled criteria document")
    # Concurrent profile approvals may share several controlled documents.
    # Acquire every method lock in ascending primary-key order.
    for document_id in sorted(required_versions):
        method = await db.scalar(
            select(ControlledDocument)
            .where(ControlledDocument.id == document_id)
            .with_for_update()
        )
        if method is None or method.status != "active" or method.current_version != required_versions[document_id]:
            raise HTTPException(409, "An active controlled method with the exact current version is required")


def _validate_ic_equipment_calibration_impact(
    *, equipment_id: int, assessments: list[Any],
) -> None:
    """Keep IC testing equipment out of service while calibration impact is unresolved."""
    blocked = [
        assessment.id for assessment in assessments
        if assessment.equipment_id == equipment_id
        and (
            assessment.status == "pending"
            or (
                assessment.status == "reviewed"
                and assessment.disposition != "no_impact"
            )
        )
    ]
    if blocked:
        raise HTTPException(
            409,
            "IC testing is blocked by unresolved calibration impact assessment(s): "
            + ", ".join(str(item_id) for item_id in sorted(set(blocked))),
        )


async def _lock_ic_report_calibration_impact_context(
    db: AsyncSession, equipment_id: int | None,
) -> None:
    """Serialize IC report review and approval against calibration-impact decisions."""
    if equipment_id is None:
        return
    equipment = await db.scalar(
        select(Equipment).where(Equipment.id == equipment_id).with_for_update()
    )
    if equipment is None:
        raise HTTPException(409, "Reliability report equipment no longer exists")
    assessments = list((await db.scalars(
        select(EquipmentCalibrationImpactAssessment)
        .where(
            EquipmentCalibrationImpactAssessment.equipment_id == equipment_id,
            EquipmentCalibrationImpactAssessment.status.in_(["pending", "reviewed"]),
        )
        .order_by(EquipmentCalibrationImpactAssessment.id)
        .with_for_update()
    )).all())
    _validate_ic_equipment_calibration_impact(
        equipment_id=equipment_id, assessments=assessments,
    )


async def _check_equipment(db: AsyncSession, equipment_id: int | None) -> Equipment | None:
    if equipment_id is None:
        return None
    equipment = await db.scalar(select(Equipment).where(Equipment.id == equipment_id).with_for_update())
    now = datetime.now(timezone.utc)
    due = equipment.calibration_due_at if equipment else None
    maintenance = equipment.maintenance_due_at if equipment else None
    if due is not None and due.tzinfo is None:
        due = due.replace(tzinfo=timezone.utc)
    if maintenance is not None and maintenance.tzinfo is None:
        maintenance = maintenance.replace(tzinfo=timezone.utc)
    if equipment is None or equipment.status != "available" or due is None or due < now or (maintenance and maintenance < now):
        raise HTTPException(409, "Equipment is unavailable, uncalibrated or overdue")
    assessments = list((await db.scalars(
        select(EquipmentCalibrationImpactAssessment)
        .where(
            EquipmentCalibrationImpactAssessment.equipment_id == equipment.id,
            EquipmentCalibrationImpactAssessment.status.in_(["pending", "reviewed"]),
        )
        .order_by(EquipmentCalibrationImpactAssessment.id)
        .with_for_update()
    )).all())
    _validate_ic_equipment_calibration_impact(
        equipment_id=equipment.id, assessments=assessments,
    )
    return equipment


@router.post("/reliability-studies", status_code=201)
async def create_reliability_study(payload: ReliabilityStudyCreate, actor: Annotated[User, Depends(require_permission("ic.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    product = await db.get(ICProduct, payload.product_id)
    lot = await db.scalar(select(ICLot).where(ICLot.id == payload.lot_id).with_for_update())
    if product is None or lot is None or lot.product_id != product.id:
        raise HTTPException(422, "Reliability study product and lot must match")
    if payload.sample_quantity > lot.quantity:
        raise HTTPException(422, "Reliability sample quantity cannot exceed the lot quantity")
    method = await _active_method(db, payload.method_document_id, payload.method_version)
    await _check_equipment(db, payload.equipment_id)
    item = ICReliabilityStudy(**payload.model_dump(), status="planned", created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="ic.reliability.create", entity_type="ic_reliability_study", entity_id=str(item.id), details={"method": method.document_code})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/reliability-studies")
async def list_reliability_studies(_: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    query = select(ICReliabilityStudy).order_by(ICReliabilityStudy.id.desc())
    return await _load_complete_ic_quality_rows(db, query)


@router.get("/reliability-studies/paged")
async def list_reliability_studies_paged(
    _: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100, offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
    query = select(ICReliabilityStudy).order_by(ICReliabilityStudy.id.desc())
    return await _load_ic_quality_page(db, query, limit=limit, offset=offset)


@router.post("/reliability-studies/{study_id}/start")
async def start_reliability_study(study_id: int, actor: Annotated[User, Depends(require_permission("ic.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    study_snapshot = await db.get(ICReliabilityStudy, study_id)
    if study_snapshot is None:
        raise HTTPException(404, "Reliability study not found")
    lot = await db.scalar(select(ICLot).where(ICLot.id == study_snapshot.lot_id).with_for_update())
    if lot is None or lot.status in {"hold", "released", "scrapped"}:
        raise HTTPException(409, "Reliability study cannot start for a missing, held, released or scrapped lot")
    item = await db.scalar(_locked_reliability_study_for_lot_query(lot_id=lot.id, study_id=study_id))
    if item is None:
        raise HTTPException(404, "Reliability study not found for the locked lot")
    if item.status != "planned":
        raise HTTPException(409, "Only planned studies can be started")
    method = await _active_method(db, item.method_document_id, item.method_version)
    await require_current_authorization(db, user_id=actor.id, test_type="reliability", method_code=method.document_code)
    await _check_equipment(db, item.equipment_id)
    item.status, item.started_at = "in_progress", datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="ic.reliability.start", entity_type="ic_reliability_study", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/reliability-studies/{study_id}/observations", status_code=201)
async def add_reliability_observation(study_id: int, payload: ReliabilityObservationCreate, actor: Annotated[User, Depends(require_permission("ic.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    study_snapshot = await db.get(ICReliabilityStudy, study_id)
    if study_snapshot is None:
        raise HTTPException(404, "Reliability study not found")
    lot = await db.scalar(select(ICLot).where(ICLot.id == study_snapshot.lot_id).with_for_update())
    if lot is None or lot.status in {"hold", "released", "scrapped"}:
        raise HTTPException(409, "Cannot record reliability observations for a missing, held, released or scrapped lot")
    study = await db.scalar(_locked_reliability_study_for_lot_query(lot_id=lot.id, study_id=study_id))
    if study is None or study.status != "in_progress":
        raise HTTPException(409, "An in-progress reliability study is required for the locked lot")
    method = await _active_method(db, study.method_document_id, study.method_version)
    await require_current_authorization(db, user_id=actor.id, test_type="reliability", method_code=method.document_code)
    await _check_equipment(db, study.equipment_id)
    if payload.observation_time_hours > study.planned_duration_hours:
        raise HTTPException(422, "Observation time cannot exceed the planned study duration")
    _validate_reliability_observation_checkpoint(
        observation_time_hours=payload.observation_time_hours,
        planned_observation_hours=study.planned_observation_hours,
    )
    _validate_reliability_checkpoint_due(
        started_at=study.started_at,
        observation_time_hours=payload.observation_time_hours,
        now=datetime.now(timezone.utc),
    )
    existing_units = set((await db.scalars(
        select(ICReliabilityObservation.unit_identifier)
        .where(ICReliabilityObservation.study_id == study.id)
        .distinct()
    )).all())
    _validate_reliability_unit_capacity(
        existing_unit_identifiers=existing_units,
        new_unit_identifier=payload.unit_identifier,
        sample_quantity=study.sample_quantity,
    )
    existing = await db.scalar(select(ICReliabilityObservation).where(ICReliabilityObservation.study_id == study.id, ICReliabilityObservation.unit_identifier == payload.unit_identifier, ICReliabilityObservation.observation_time_hours == payload.observation_time_hours))
    if existing is not None:
        raise HTTPException(409, "An observation for this unit at this time already exists; append a new time point instead")
    if not payload.unit_identifier.strip():
        raise HTTPException(422, "Unit identifier is required")
    item = ICReliabilityObservation(study_id=study.id, recorded_by=actor.id, **payload.model_dump())
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="ic.reliability.observation", entity_type="ic_reliability_observation", entity_id=str(item.id), details={"study_id": study.id, "unit": item.unit_identifier, "result": item.result})
    if item.result == "fail":
        nc = Nonconformity(
            nc_code=f"REL-NC-{item.id:08d}",
            title=f"可靠性试验不合格：{study.study_number} / {item.unit_identifier}",
            description=(
                f"可靠性观察记录 #{item.id} 触发 FAIL。试验编号={study.study_number}，"
                f"标准={study.test_standard}，试验类型={study.test_type}，"
                f"样品={item.unit_identifier}，观察时间={item.observation_time_hours} h，"
                f"测量数据={item.measurements}。请执行风险评估、遏制和原因分析。"
            ),
            source="ic_reliability_observation",
            reliability_observation_id=item.id,
            risk_level="medium",
            created_by=actor.id,
        )
        db.add(nc)
        await db.flush()
        db.add(NonconformityEvent(nonconformity_id=nc.id, event_type="created", actor_id=actor.id, details={"nc_code": nc.nc_code}))
        await db.flush()
        hold_created = _apply_reliability_failure_hold(
            lot=lot, nonconformity=nc, actor_id=actor.id, held_at=datetime.now(timezone.utc),
        )
        await write_audit(
            db, actor_user_id=actor.id, action="ic.reliability.nonconformity.auto_create",
            entity_type="nonconformity", entity_id=str(nc.id),
            details={"nc_code": nc.nc_code, "observation_id": item.id, "study_id": study.id},
        )
        if hold_created:
            await write_audit(
                db, actor_user_id=actor.id, action="ic.lot.reliability_quality_hold",
                entity_type="ic_lot", entity_id=str(lot.id),
                details={"nonconformity_id": nc.id, "study_id": study.id, "observation_id": item.id, "previous_status": lot.hold_previous_status},
            )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/reliability-studies/{study_id}/schedule")
async def get_reliability_observation_schedule(
    study_id: int,
    _: Annotated[User, Depends(require_permission("ic.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    study = await db.get(ICReliabilityStudy, study_id)
    if study is None:
        raise HTTPException(404, "Reliability study not found")
    observations = list((await db.scalars(
        select(ICReliabilityObservation)
        .where(ICReliabilityObservation.study_id == study.id)
        .order_by(ICReliabilityObservation.unit_identifier, ICReliabilityObservation.observation_time_hours)
    )).all())
    units = sorted({row.unit_identifier for row in observations})
    recorded = {(row.unit_identifier, row.observation_time_hours): row for row in observations}
    now = datetime.now(timezone.utc)
    started = study.started_at
    if started is not None and started.tzinfo is None:
        started = started.replace(tzinfo=timezone.utc)
    elapsed = max(0.0, (now - started).total_seconds() / 3600) if started else 0.0
    checkpoints = []
    for unit in units:
        for point in study.planned_observation_hours:
            row = recorded.get((unit, point))
            state = "recorded" if row else ("due" if elapsed >= point else "upcoming")
            checkpoints.append({
                "unit_identifier": unit, "observation_time_hours": point, "status": state,
                "result": row.result if row else None, "observation_id": row.id if row else None,
                "observed_at": row.observed_at if row else None,
            })
    return {
        "study_id": study.id, "status": study.status,
        "planned_observation_hours": study.planned_observation_hours,
        "elapsed_hours": round(elapsed, 3),
        "sample_quantity": study.sample_quantity,
        "observed_unit_count": len(units),
        "unassigned_sample_count": max(0, study.sample_quantity - len(units)),
        "checkpoints": checkpoints,
        "missing_due_count": sum(1 for row in checkpoints if row["status"] == "due"),
    }


@router.post("/reliability-studies/{study_id}/reports", status_code=201)
async def create_reliability_report(
    study_id: int,
    payload: ReliabilityReportCreate,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    study_snapshot = await db.get(ICReliabilityStudy, study_id)
    if study_snapshot is None:
        raise HTTPException(404, "Reliability study not found")
    # Serialize report snapshots with observation writes and study completion:
    # every reliability mutation locks the parent lot before the study row.
    lot = await db.scalar(
        select(ICLot).where(ICLot.id == study_snapshot.lot_id).with_for_update()
    )
    if lot is None:
        raise HTTPException(404, "Reliability study lot not found")
    study = await db.scalar(_locked_reliability_study_for_lot_query(
        lot_id=lot.id, study_id=study_id
    ))
    if study is None:
        raise HTTPException(409, "Reliability study no longer matches its lot")
    if study.status != "completed":
        raise HTTPException(409, "Only completed reliability studies can be reported")
    existing = await db.scalar(select(ICReliabilityReport.id).where(ICReliabilityReport.report_code == payload.report_code))
    if existing is not None:
        raise HTTPException(409, "Reliability report code already exists")
    # Match study completion/observation lock order so source metadata cannot
    # change while the immutable report snapshot is assembled.
    method = await db.scalar(
        select(ControlledDocument)
        .where(ControlledDocument.id == study.method_document_id)
        .with_for_update()
    )
    equipment = await db.scalar(
        select(Equipment)
        .where(Equipment.id == study.equipment_id)
        .with_for_update()
    ) if study.equipment_id else None
    if equipment is not None:
        await _lock_ic_report_calibration_impact_context(db, equipment.id)
    observations = list((await db.scalars(
        select(ICReliabilityObservation)
        .where(ICReliabilityObservation.study_id == study.id)
        .order_by(ICReliabilityObservation.unit_identifier, ICReliabilityObservation.observation_time_hours, ICReliabilityObservation.id)
    )).all())
    units = sorted({row.unit_identifier for row in observations})
    if len(units) < study.sample_quantity:
        raise HTTPException(409, "Reliability study does not contain the required number of observed samples")
    recorded = {(row.unit_identifier, row.observation_time_hours) for row in observations}
    missing = [(unit, point) for unit in units for point in study.planned_observation_hours if (unit, point) not in recorded]
    if missing:
        raise HTTPException(409, f"Reliability report cannot be created: {len(missing)} scheduled observations are missing")
    product = await db.get(ICProduct, study.product_id)
    # Reuse the already locked parent lot and source records for a consistent snapshot.
    snapshot = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "study": {
            "id": study.id, "study_number": study.study_number,
            "product_id": study.product_id, "product_code": getattr(product, "product_code", None),
            "lot_id": study.lot_id, "lot_number": getattr(lot, "lot_number", None),
            "test_standard": study.test_standard, "test_type": study.test_type,
            "sample_quantity": study.sample_quantity,
            "stress_conditions": study.stress_conditions,
            "planned_duration_hours": study.planned_duration_hours,
            "planned_observation_hours": study.planned_observation_hours,
            "started_at": study.started_at.isoformat() if study.started_at else None,
            "completed_at": study.completed_at.isoformat() if study.completed_at else None,
            "method_document_id": study.method_document_id,
            "method_code": getattr(method, "document_code", None),
            "method_version": study.method_version,
            "equipment_id": study.equipment_id,
            "equipment_name": getattr(equipment, "name", None),
        },
        "summary": {
            "sample_count": len(units),
            "observation_count": len(observations),
            "pass_count": sum(1 for row in observations if row.result == "pass"),
            "fail_count": sum(1 for row in observations if row.result == "fail"),
            "invalid_count": sum(1 for row in observations if row.result == "invalid"),
        },
        "observations": [{
            "id": row.id, "unit_identifier": row.unit_identifier,
            "observation_time_hours": row.observation_time_hours,
            "result": row.result, "measurements": row.measurements,
            "observed_at": row.observed_at.isoformat(),
            "recorded_by": row.recorded_by, "notes": row.notes,
        } for row in observations],
    }
    _seal_ic_report_snapshot(snapshot)
    item = ICReliabilityReport(
        report_code=payload.report_code, version=1, study_id=study.id,
        content=snapshot, created_by=actor.id,
    )
    db.add(item)
    await _flush_initial_ic_report(
        db, item, table_name="ic_reliability_reports",
        constraint_name="uq_ic_reliability_report_code_version",
        conflict_message="Reliability report code already exists",
    )
    await write_audit(
        db, actor_user_id=actor.id, action="ic.reliability.report.create",
        entity_type="ic_reliability_report", entity_id=str(item.id),
        details={"report_code": item.report_code, "study_id": study.id, "observation_count": len(observations)},
    )
    await db.commit()
    await db.refresh(item)
    return _reliability_report_view(item)


@router.get("/reliability-reports")
async def list_reliability_reports(
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    rows = await _load_complete_ic_quality_rows(
        db, select(ICReliabilityReport).order_by(ICReliabilityReport.created_at.desc(), ICReliabilityReport.id.desc())
    )
    return [_reliability_report_view(row) for row in rows]


@router.post("/reliability-reports/{report_id}/technical-review")
async def technical_review_reliability_report(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.review"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(ICReliabilityReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Reliability report not found")
    study = await db.get(ICReliabilityStudy, candidate.study_id)
    if study is None:
        raise HTTPException(409, "Reliability report study no longer exists")
    await _lock_ic_report_calibration_impact_context(db, study.equipment_id)
    item = await db.scalar(_locked_quality_report_query(ICReliabilityReport, report_id))
    if item is None:
        raise HTTPException(404, "Reliability report not found")
    _verify_ic_report_snapshot(item.content)
    _validate_reliability_report_technical_review(status=item.status, created_by=item.created_by, actor_id=actor.id)
    item.status = "technical_reviewed"
    item.technical_reviewed_by = actor.id
    item.technical_reviewed_at = datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="ic.reliability.report.technical_review", entity_type="ic_reliability_report", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return _reliability_report_view(item)


@router.post("/reliability-reports/{report_id}/approve")
async def approve_reliability_report(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(ICReliabilityReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Reliability report not found")
    study = await db.get(ICReliabilityStudy, candidate.study_id)
    if study is None:
        raise HTTPException(409, "Reliability report study no longer exists")
    await _lock_ic_report_calibration_impact_context(db, study.equipment_id)
    item = await db.scalar(_locked_quality_report_query(ICReliabilityReport, report_id))
    if item is None:
        raise HTTPException(404, "Reliability report not found")
    _verify_ic_report_snapshot(item.content)
    _validate_reliability_report_approval(
        status=item.status, created_by=item.created_by,
        technical_reviewed_by=item.technical_reviewed_by, actor_id=actor.id,
    )
    item.status = "approved"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="ic.reliability.report.approve", entity_type="ic_reliability_report", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return _reliability_report_view(item)


@router.post("/reliability-studies/{study_id}/complete")
async def complete_reliability_study(study_id: int, actor: Annotated[User, Depends(require_permission("ic.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    study_snapshot = await db.get(ICReliabilityStudy, study_id)
    if study_snapshot is None:
        raise HTTPException(404, "Reliability study not found")
    lot = await db.scalar(select(ICLot).where(ICLot.id == study_snapshot.lot_id).with_for_update())
    if lot is None or lot.status in {"hold", "released", "scrapped"}:
        raise HTTPException(409, "Cannot complete a reliability study for a missing, held, released or scrapped lot")
    item = await db.scalar(_locked_reliability_study_for_lot_query(lot_id=lot.id, study_id=study_id))
    if item is None or item.status != "in_progress":
        raise HTTPException(409, "An in-progress reliability study is required for the locked lot")
    method = await _active_method(db, item.method_document_id, item.method_version)
    await require_current_authorization(db, user_id=actor.id, test_type="reliability", method_code=method.document_code)
    await _check_equipment(db, item.equipment_id)
    observations = list((await db.scalars(select(ICReliabilityObservation).where(ICReliabilityObservation.study_id == item.id))).all())
    covered_units = {o.unit_identifier for o in observations}
    if len(covered_units) < item.sample_quantity:
        raise HTTPException(409, f"Cannot complete: {len(covered_units)} distinct units observed, {item.sample_quantity} required")
    recorded_points = {(o.unit_identifier, o.observation_time_hours) for o in observations}
    missing_points = [
        (unit, point)
        for unit in covered_units
        for point in item.planned_observation_hours
        if (unit, point) not in recorded_points
    ]
    if missing_points:
        preview = ", ".join(f"{unit}@{point:g}h" for unit, point in missing_points[:10])
        suffix = " ..." if len(missing_points) > 10 else ""
        raise HTTPException(409, f"Cannot complete: {len(missing_points)} scheduled observations are missing ({preview}{suffix})")
    if len(covered_units) < item.sample_quantity:
        raise HTTPException(409, "The study does not cover the required sample quantity")
    item.status, item.completed_at = "completed", datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="ic.reliability.complete", entity_type="ic_reliability_study", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/electrical-measurements", status_code=201)
async def add_electrical_measurement(payload: ElectricalMeasurementCreate, actor: Annotated[User, Depends(require_permission("ic.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    product = await db.get(ICProduct, payload.product_id)
    lot = await db.scalar(select(ICLot).where(ICLot.id == payload.lot_id).with_for_update()) if payload.lot_id else None
    if product is None or (payload.lot_id and (lot is None or lot.product_id != product.id)):
        raise HTTPException(422, "Product and lot do not match")
    if lot is not None and lot.status in {"hold", "released", "scrapped"}:
        raise HTTPException(409, "Electrical measurements cannot be recorded for a held, released or scrapped lot")
    if not payload.method_document_id or not payload.method_version:
        raise HTTPException(422, "An active controlled method and exact version are required")
    # Keep the shared source lock order aligned with optocoupler records:
    # lot -> product specification -> controlled method -> equipment.
    spec = await db.scalar(select(ICOptocouplerSpecification).where(
        ICOptocouplerSpecification.product_id == product.id,
        ICOptocouplerSpecification.specification_revision == payload.specification_revision,
        ICOptocouplerSpecification.status == "approved",
    ).with_for_update())
    if spec is None:
        raise HTTPException(409, "An approved product specification revision is required")
    limit = spec.acceptance_limits.get(payload.parameter_code)
    if not isinstance(limit, dict) or limit.get("unit") != payload.unit:
        raise HTTPException(409, "The parameter or unit is not defined in the approved specification")
    lower, upper = limit.get("lower"), limit.get("upper")
    if lower is None and upper is None:
        raise HTTPException(409, "Approved specification has no numeric acceptance bound")
    method = await _active_method(db, payload.method_document_id, payload.method_version)
    await require_current_authorization(db, user_id=actor.id, test_type="electrical", method_code=method.document_code)
    if not math.isfinite(payload.measured_value):
        raise HTTPException(422, "Measured value must be finite")
    await _check_equipment(db, payload.equipment_id)
    verdict = "pass"
    if lower is not None and payload.measured_value < lower:
        verdict = "fail"
    if upper is not None and payload.measured_value > upper:
        verdict = "fail"
    item = ICElectricalMeasurement(
        **payload.model_dump(),
        lower_limit=lower,
        upper_limit=upper,
        verdict=verdict,
        recorded_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="ic.electrical.record", entity_type="ic_electrical_measurement", entity_id=str(item.id), details={"parameter": item.parameter_code, "verdict": verdict, "specification_revision": item.specification_revision})
    if verdict == "fail":
        nc = Nonconformity(
            nc_code=f"ELEC-NC-{item.id:08d}",
            title=f"电气检测不合格：{product.product_code} / {item.unit_identifier} / {item.parameter_code}",
            description=(
                f"电气测量记录 #{item.id} 超出批准规格。参数={item.parameter_code}，"
                f"测量值={item.measured_value} {item.unit}，下限={lower}，上限={upper}，"
                f"规格版本={item.specification_revision}，测试条件={item.test_conditions}。"
                "请执行风险评估、遏制和原因分析。"
            ),
            source="ic_electrical_measurement",
            electrical_measurement_id=item.id,
            risk_level="medium",
            created_by=actor.id,
        )
        db.add(nc)
        await db.flush()
        db.add(NonconformityEvent(nonconformity_id=nc.id, event_type="created", actor_id=actor.id, details={"nc_code": nc.nc_code}))
        await db.flush()
        await write_audit(
            db, actor_user_id=actor.id, action="ic.electrical.nonconformity.auto_create",
            entity_type="nonconformity", entity_id=str(nc.id),
            details={"nc_code": nc.nc_code, "measurement_id": item.id, "lot_id": lot.id if lot else None},
        )
        if lot is not None:
            hold_created = _apply_electrical_failure_hold(
                lot=lot, nonconformity=nc, actor_id=actor.id, held_at=datetime.now(timezone.utc),
            )
            if hold_created:
                await write_audit(
                    db, actor_user_id=actor.id, action="ic.lot.electrical_quality_hold",
                    entity_type="ic_lot", entity_id=str(lot.id),
                    details={"nonconformity_id": nc.id, "measurement_id": item.id, "previous_status": lot.hold_previous_status},
                )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/electrical-measurements")
async def list_electrical_measurements(_: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)], lot_id: int | None = None):
    query = select(ICElectricalMeasurement).order_by(ICElectricalMeasurement.id.desc())
    if lot_id is not None:
        query = query.where(ICElectricalMeasurement.lot_id == lot_id)
    return await _load_complete_ic_quality_rows(db, query)


@router.get("/electrical-measurements/paged")
async def list_electrical_measurements_paged(
    _: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)],
    lot_id: int | None = None, limit: int = 100, offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
    query = select(ICElectricalMeasurement).order_by(ICElectricalMeasurement.id.desc())
    if lot_id is not None:
        query = query.where(ICElectricalMeasurement.lot_id == lot_id)
    return await _load_ic_quality_page(db, query, limit=limit, offset=offset)


class PackageInspectionProfileItem(BaseModel):
    @field_validator("criteria_document_id", mode="before")
    @classmethod
    def reject_boolean_criteria_document_id(cls, value):
        return _reject_boolean_integer(value)

    code: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    unit: str = Field(min_length=1, max_length=40)
    acceptance_criteria: dict[str, Any]
    criteria_document_id: int
    criteria_document_version: str = Field(min_length=1, max_length=40)
    required: bool = True

    @field_validator("criteria_document_version")
    @classmethod
    def trim_criteria_document_version(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Criteria source document version is required")
        return value

    @field_validator("code", "name", "unit")
    @classmethod
    def trim_profile_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Package inspection profile item fields cannot be blank")
        return value

    @field_validator("acceptance_criteria")
    @classmethod
    def require_profile_criteria(cls, value: dict[str, Any]) -> dict[str, Any]:
        if not value:
            raise ValueError("Acceptance criteria must be defined for every inspection item")
        return value


class PackageInspectionProfileCreate(BaseModel):
    profile_code: str = Field(min_length=1, max_length=80)
    revision: str = Field(min_length=1, max_length=40)
    package_type: str = Field(min_length=1, max_length=100)
    change_reason: str = Field(min_length=5, max_length=1000)
    inspection_items: list[PackageInspectionProfileItem] = Field(min_length=1, max_length=100)

    @field_validator("profile_code", "revision", "package_type", "change_reason")
    @classmethod
    def trim_profile_header(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Profile fields cannot be blank")
        return value

    @model_validator(mode="after")
    def unique_item_codes(self):
        codes = [item.code.casefold() for item in self.inspection_items]
        if len(codes) != len(set(codes)):
            raise ValueError("Inspection item codes must be unique within a profile")
        return self


@router.get("/package-inspection-profiles")
async def list_package_inspection_profiles(_: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)], package_type: str | None = None, status_filter: str | None = None):
    query = select(ICPackageInspectionProfile).order_by(ICPackageInspectionProfile.profile_code, ICPackageInspectionProfile.revision.desc())
    if package_type:
        query = query.where(ICPackageInspectionProfile.package_type == package_type)
    if status_filter:
        query = query.where(ICPackageInspectionProfile.status == status_filter)
    return list((await db.scalars(query)).all())


@router.post("/package-inspection-profiles", status_code=201)
async def create_package_inspection_profile(payload: PackageInspectionProfileCreate, actor: Annotated[User, Depends(require_permission("ic.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    duplicate = await db.scalar(select(ICPackageInspectionProfile).where(ICPackageInspectionProfile.profile_code == payload.profile_code, ICPackageInspectionProfile.revision == payload.revision))
    if duplicate:
        raise HTTPException(409, "This package inspection profile revision already exists; create a new revision")
    for entry in payload.inspection_items:
        await _active_method(db, entry.criteria_document_id, entry.criteria_document_version)
    item = ICPackageInspectionProfile(profile_code=payload.profile_code, revision=payload.revision, package_type=payload.package_type, change_reason=payload.change_reason, inspection_items=[entry.model_dump() for entry in payload.inspection_items], status="draft", created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="ic.package.profile.create", entity_type="ic_package_inspection_profile", entity_id=str(item.id), details={"profile_code": item.profile_code, "revision": item.revision, "package_type": item.package_type, "item_count": len(item.inspection_items)})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/package-inspection-profiles/{profile_id}/approve")
async def approve_package_inspection_profile(profile_id: int, actor: Annotated[User, Depends(require_permission("ic.specifications.approve"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.get(ICPackageInspectionProfile, profile_id)
    if item is None:
        raise HTTPException(404, "Package inspection profile not found")
    locked_revisions = list((await db.scalars(
        _locked_package_profile_query(item.profile_code, item.package_type)
    )).all())
    item = next((row for row in locked_revisions if row.id == profile_id), None)
    if item is None:
        raise HTTPException(404, "Package inspection profile not found")
    if item.status != "draft":
        raise HTTPException(409, "Only draft package inspection profiles can be approved")
    if item.created_by == actor.id:
        raise HTTPException(403, "The profile author cannot approve their own profile")
    if not item.inspection_items or any(not row.get("acceptance_criteria") for row in item.inspection_items):
        raise HTTPException(409, "Every profile inspection item must have acceptance criteria")
    await _validate_package_profile_criteria_sources(db, item)
    previous = [row for row in locked_revisions if row.status == "active"]
    for old in previous:
        old.status = "superseded"
    item.status = "active"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="ic.package.profile.approve", entity_type="ic_package_inspection_profile", entity_id=str(item.id), details={"profile_code": item.profile_code, "revision": item.revision, "superseded_ids": [old.id for old in previous]})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/package-inspections", status_code=201)
async def add_package_inspection(payload: PackageInspectionCreate, actor: Annotated[User, Depends(require_permission("ic.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    product = await db.get(ICProduct, payload.product_id)
    lot = await db.scalar(select(ICLot).where(ICLot.id == payload.lot_id).with_for_update())
    if product is None or lot is None or lot.product_id != product.id:
        raise HTTPException(422, "Inspection product and lot must match")
    if lot.status in {"hold", "released", "scrapped"}:
        raise HTTPException(409, "Package inspection cannot be recorded for a held, released or scrapped lot")
    profile = await db.scalar(
        select(ICPackageInspectionProfile)
        .where(ICPackageInspectionProfile.id == payload.profile_id)
        .with_for_update()
    )
    if profile is None or profile.status != "active" or profile.package_type != payload.package_type:
        raise HTTPException(409, "An active approved inspection profile for this package type is required")
    profile_item = next((row for row in profile.inspection_items if row.get("name") == payload.inspection_item or row.get("code") == payload.inspection_item), None)
    if profile_item is None:
        raise HTTPException(422, "Inspection item must belong to the selected approved package profile")
    # Reports lock all source methods in ascending ID order. Lock both
    # criteria and execution methods in that same order to avoid cross-profile
    # deadlocks when two inspection requests reference overlapping documents.
    required_methods = {
        profile_item["criteria_document_id"]: profile_item["criteria_document_version"],
    }
    execution_version = required_methods.setdefault(payload.method_document_id, payload.method_version)
    if execution_version != payload.method_version:
        raise HTTPException(409, "The execution method version must match the profile's controlled criteria version when they share a document")
    locked_methods = {}
    for document_id in sorted(required_methods):
        locked_methods[document_id] = await db.scalar(
            select(ControlledDocument)
            .where(ControlledDocument.id == document_id)
            .with_for_update()
        )
    for document_id, version in required_methods.items():
        source_method = locked_methods[document_id]
        if source_method is None or source_method.status != "active" or source_method.current_version != version:
            raise HTTPException(409, "An active controlled method with the exact current version is required")
    method = locked_methods[payload.method_document_id]
    await require_current_authorization(db, user_id=actor.id, test_type="package", method_code=method.document_code)
    equipment = await _check_equipment(db, payload.equipment_id)
    item = ICPackageInspection(**payload.model_dump(), inspected_by=actor.id)
    db.add(item)
    await db.flush()
    details = {"unit": item.unit_identifier, "result": item.result, "method_code": method.document_code,
               "method_version": payload.method_version, "equipment_id": equipment.id if equipment else None}
    await write_audit(db, actor_user_id=actor.id, action="ic.package.inspect", entity_type="ic_package_inspection", entity_id=str(item.id), details=details)
    if item.result == "fail":
        nc = Nonconformity(
            nc_code=f"PKG-NC-{item.id:08d}",
            title=f"封装检查不合格：{product.product_code} / {lot.lot_number} / {item.unit_identifier}",
            description=(f"封装检查记录 #{item.id} 触发 FAIL。检查项目={item.inspection_item}，"
                         f"封装={item.package_type}，缺陷代码={item.defect_code or '未填写'}，"
                         f"检查数据={item.inspection_data}。请进行风险评估、遏制和原因分析。"),
            source="ic_package_inspection",
            risk_level="medium",
            created_by=actor.id,
        )
        db.add(nc)
        await db.flush()
        item.nonconformity_id = nc.id
        db.add(NonconformityEvent(nonconformity_id=nc.id, event_type="created", actor_id=actor.id, details={"nc_code": nc.nc_code}))
        await db.flush()
        hold_created = False
        if lot.status != "hold":
            if lot.status not in {"received", "in_testing", "tested"}:
                raise HTTPException(409, f"Lot status {lot.status} cannot enter package quality hold")
            lot.hold_previous_status = lot.status
            lot.hold_reason = f"封装检查 FAIL 自动隔离：{nc.nc_code}"
            lot.hold_nc_id = nc.id
            lot.held_by = actor.id
            lot.held_at = datetime.now(timezone.utc)
            lot.status = "hold"
            hold_created = True
        await write_audit(db, actor_user_id=actor.id, action="ic.package.nonconformity.auto_create",
                          entity_type="nonconformity", entity_id=str(nc.id),
                          details={"nc_code": nc.nc_code, "inspection_id": item.id, "lot_id": lot.id})
        if hold_created:
            await write_audit(db, actor_user_id=actor.id, action="ic.lot.package_quality_hold",
                              entity_type="ic_lot", entity_id=str(lot.id),
                              details={"nonconformity_id": nc.id, "inspection_id": item.id,
                                       "previous_status": lot.hold_previous_status})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/package-inspections")
async def list_package_inspections(_: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)], lot_id: int | None = None):
    query = select(ICPackageInspection).order_by(ICPackageInspection.id.desc())
    if lot_id is not None:
        query = query.where(ICPackageInspection.lot_id == lot_id)
    return await _load_complete_ic_quality_rows(db, query)


@router.get("/package-inspections/paged")
async def list_package_inspections_paged(
    _: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)],
    lot_id: int | None = None, limit: int = 100, offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
    query = select(ICPackageInspection).order_by(ICPackageInspection.id.desc())
    if lot_id is not None:
        query = query.where(ICPackageInspection.lot_id == lot_id)
    return await _load_ic_quality_page(db, query, limit=limit, offset=offset)


@router.post("/failure-cases", status_code=201)
async def create_failure_case(payload: FailureCaseCreate, actor: Annotated[User, Depends(require_permission("ic.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    product = await db.get(ICProduct, payload.product_id)
    if product is None:
        raise HTTPException(404, "IC product not found")
    # Match test-run workflows: lock the source run before its parent lot.
    # Reversing this order can deadlock against start/result/complete operations.
    if payload.source_test_run_id is not None:
        run = await db.scalar(_locked_failure_test_run_query(payload.source_test_run_id))
        if run is None or (payload.lot_id is not None and run.lot_id != payload.lot_id):
            raise HTTPException(422, "Source test run does not match failure case lot")
        program = await db.get(ICTestProgram, run.program_id)
        if program is None or program.product_id != product.id:
            raise HTTPException(422, "Source test run does not match failure case product")
    if payload.lot_id is not None:
        lot = await db.scalar(_locked_failure_lot_query(payload.lot_id))
        if lot is None or lot.product_id != product.id:
            raise HTTPException(422, "Failure case lot does not belong to product")
    item = ICFailureAnalysisCase(**payload.model_dump(), created_by=actor.id, status="open")
    db.add(item)
    await db.flush()
    db.add(ICFailureAnalysisEvent(case_id=item.id, event_type="created", event_data={"symptom": item.failure_symptom}, actor_user_id=actor.id))
    await write_audit(db, actor_user_id=actor.id, action="ic.fa.create", entity_type="ic_failure_analysis_case", entity_id=payload.case_number)
    await db.commit()
    await db.refresh(item)
    return item


@router.patch("/failure-cases/{case_id}")
async def update_failure_case(case_id: int, payload: FailureCaseUpdate, actor: Annotated[User, Depends(require_permission("ic.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.scalar(_locked_failure_case_query(case_id))
    if item is None:
        raise HTTPException(404, "Failure case not found")
    if item.status == "closed":
        raise HTTPException(409, "Closed FA cases are immutable")
    changes = payload.model_dump(exclude_unset=True)
    for key, value in changes.items():
        setattr(item, key, value)
    if changes:
        db.add(ICFailureAnalysisEvent(case_id=item.id, event_type="investigation_updated", event_data=changes, actor_user_id=actor.id))
    await write_audit(db, actor_user_id=actor.id, action="ic.fa.update", entity_type="ic_failure_analysis_case", entity_id=item.case_number)
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/failure-cases/{case_id}/close")
async def close_failure_case(case_id: int, actor: Annotated[User, Depends(require_permission("ic.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.scalar(_locked_failure_case_query(case_id))
    if item is None:
        raise HTTPException(404, "Failure case not found")
    linked_count = await db.scalar(select(func.count(ICFailureAnalysisEvidence.id)).where(ICFailureAnalysisEvidence.case_id == item.id))
    attachments = list((await db.scalars(
        select(ICFailureAnalysisAttachment)
        .where(ICFailureAnalysisAttachment.case_id == item.id)
        .order_by(ICFailureAnalysisAttachment.id)
    )).all())
    invalid_attachments = [
        attachment.id for attachment in attachments
        if not _failure_case_attachment_is_intact(attachment)
    ]
    if invalid_attachments:
        raise HTTPException(
            409,
            "FA closure is blocked because retained attachment content is missing or failed size/SHA-256 verification: "
            + ", ".join(str(value) for value in invalid_attachments),
        )
    _validate_failure_case_closure(item, actor.id, (linked_count or 0) + len(attachments))
    item.status, item.closed_at = "closed", datetime.now(timezone.utc)
    db.add(ICFailureAnalysisEvent(case_id=item.id, event_type="closed", event_data={"root_cause": item.root_cause, "corrective_action": item.corrective_action, "effectiveness_verification": item.effectiveness_verification}, actor_user_id=actor.id))
    await write_audit(db, actor_user_id=actor.id, action="ic.fa.close", entity_type="ic_failure_analysis_case", entity_id=item.case_number)
    await db.commit()
    await db.refresh(item)
    return item




class FailureCaseEvidenceCreate(BaseModel):
    @field_validator("document_version_id", "raw_data_record_id", "reliability_observation_id", "electrical_measurement_id", "package_inspection_id", mode="before")
    @classmethod
    def reject_boolean_evidence_ids(cls, value):
        return _reject_boolean_integer(value)

    document_version_id: int | None = None
    raw_data_record_id: int | None = None
    reliability_observation_id: int | None = None
    electrical_measurement_id: int | None = None
    package_inspection_id: int | None = None
    description: str = Field(min_length=3, max_length=500)

    @model_validator(mode="after")
    def require_exactly_one_source(self):
        source_ids = (
            self.document_version_id, self.raw_data_record_id,
            self.reliability_observation_id, self.electrical_measurement_id,
            self.package_inspection_id,
        )
        if sum(value is not None for value in source_ids) != 1:
            raise ValueError("Exactly one controlled source record must be linked")
        return self

    @field_validator("description")
    @classmethod
    def trim_evidence_description(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Evidence description cannot be blank")
        return value

    @field_validator("document_version_id", "raw_data_record_id", "reliability_observation_id", "electrical_measurement_id", "package_inspection_id")
    @classmethod
    def positive_reference_id(cls, value: int | None) -> int | None:
        if value is not None and value <= 0:
            raise ValueError("Evidence reference IDs must be positive")
        return value


def _validate_failure_case_evidence_not_duplicated(existing: list[Any], source_key: str, source_id: int) -> None:
    """Prevent duplicate links from inflating the evidence count required for FA closure."""
    if source_key not in {
        "document_version_id", "raw_data_record_id", "reliability_observation_id",
        "electrical_measurement_id", "package_inspection_id",
    }:
        raise ValueError("Unsupported FA evidence source type")
    if any(getattr(item, source_key, None) == source_id for item in existing):
        raise HTTPException(409, "This source record is already linked to the FA case")


@router.post("/failure-cases/{case_id}/evidence", status_code=201)
async def link_failure_case_evidence(case_id: int, payload: FailureCaseEvidenceCreate, actor: Annotated[User, Depends(require_permission("ic.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    case = await db.scalar(_locked_failure_case_query(case_id))
    if case is None:
        raise HTTPException(404, "Failure case not found")
    if case.status == "closed":
        raise HTTPException(409, "Closed FA cases are immutable")
    refs = {
        "document_version_id": payload.document_version_id,
        "raw_data_record_id": payload.raw_data_record_id,
        "reliability_observation_id": payload.reliability_observation_id,
        "electrical_measurement_id": payload.electrical_measurement_id,
        "package_inspection_id": payload.package_inspection_id,
    }
    selected = [(key, value) for key, value in refs.items() if value is not None]
    if len(selected) != 1:
        raise HTTPException(422, "Exactly one controlled source record must be linked")
    key, value = selected[0]
    existing_evidence = list((await db.scalars(
        select(ICFailureAnalysisEvidence).where(
            ICFailureAnalysisEvidence.case_id == case.id
        ).order_by(ICFailureAnalysisEvidence.id)
    )).all())
    _validate_failure_case_evidence_not_duplicated(existing_evidence, key, value)
    source_models = {
        "document_version_id": DocumentVersion,
        "raw_data_record_id": RawDataRecord,
        "reliability_observation_id": ICReliabilityObservation,
        "electrical_measurement_id": ICElectricalMeasurement,
        "package_inspection_id": ICPackageInspection,
    }
    source = await db.get(source_models[key], value)
    if source is None:
        raise HTTPException(404, "Evidence source record not found")
    if key == "document_version_id":
        if source.status != "approved":
            raise HTTPException(409, "Only an approved controlled document version can be linked as evidence")
    elif key == "raw_data_record_id":
        _validate_fa_raw_data_evidence_integrity(source)
        sample = await db.get(Sample, source.sample_id)
        product = await db.get(ICProduct, case.product_id)
        if sample is None or product is None or sample.model != product.product_name:
            raise HTTPException(422, "Raw data sample does not match the FA product")
    else:
        source_lot_id = getattr(source, "lot_id", None)
        source_unit = getattr(source, "unit_identifier", None)
        if source_lot_id is not None and case.lot_id is not None and source_lot_id != case.lot_id:
            raise HTTPException(422, "Evidence lot does not match the FA case")
        if source_unit is not None and source_unit != case.unit_identifier:
            raise HTTPException(422, "Evidence unit does not match the FA case")
        if key == "reliability_observation_id":
            study = await db.get(ICReliabilityStudy, source.study_id)
            if study is None or study.product_id != case.product_id or (case.lot_id is not None and study.lot_id != case.lot_id):
                raise HTTPException(422, "Reliability evidence does not match the FA product and lot")
        elif getattr(source, "product_id", case.product_id) != case.product_id:
            raise HTTPException(422, "Evidence product does not match the FA case")
    evidence = ICFailureAnalysisEvidence(case_id=case.id, linked_by=actor.id, description=payload.description, **refs)
    db.add(evidence)
    await db.flush()
    db.add(ICFailureAnalysisEvent(case_id=case.id, event_type="evidence_linked", event_data={"evidence_id": evidence.id, "source_type": key, "source_id": value, "description": payload.description}, actor_user_id=actor.id))
    await write_audit(db, actor_user_id=actor.id, action="ic.fa.evidence.link", entity_type="ic_failure_analysis_evidence", entity_id=str(evidence.id), details={"case_id": case.id, "source_type": key, "source_id": value})
    await db.commit()
    await db.refresh(evidence)
    return evidence


@router.get("/failure-cases/{case_id}/evidence")
async def list_failure_case_evidence(case_id: int, _: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(ICFailureAnalysisCase, case_id) is None:
        raise HTTPException(404, "Failure case not found")
    return list((await db.scalars(select(ICFailureAnalysisEvidence).where(ICFailureAnalysisEvidence.case_id == case_id).order_by(ICFailureAnalysisEvidence.linked_at, ICFailureAnalysisEvidence.id))).all())


@router.get("/failure-cases/{case_id}/events/paged")
async def list_failure_case_events_paged(
    case_id: int,
    _: Annotated[User, Depends(require_permission("ic.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
    case = await db.get(ICFailureAnalysisCase, case_id)
    if case is None:
        raise HTTPException(404, "Failure case not found")
    filtered = select(ICFailureAnalysisEvent).where(ICFailureAnalysisEvent.case_id == case_id)
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    query = filtered.order_by(ICFailureAnalysisEvent.id.asc()).offset(offset).limit(limit)
    items = list((await db.scalars(query)).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


@router.get("/failure-cases/{case_id}/events")
async def list_failure_case_events(case_id: int, _: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    case = await db.get(ICFailureAnalysisCase, case_id)
    if case is None:
        raise HTTPException(404, "Failure case not found")
    return list((await db.scalars(select(ICFailureAnalysisEvent).where(ICFailureAnalysisEvent.case_id == case_id).order_by(ICFailureAnalysisEvent.id.asc()))).all())


@router.get("/failure-cases")
async def list_failure_cases(_: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    query = select(ICFailureAnalysisCase).order_by(ICFailureAnalysisCase.id.desc())
    return await _load_complete_ic_quality_rows(db, query)


@router.get("/failure-cases/paged")
async def list_failure_cases_paged(
    _: Annotated[User, Depends(require_permission("ic.read"))], db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100, offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
    query = select(ICFailureAnalysisCase).order_by(ICFailureAnalysisCase.id.desc())
    return await _load_ic_quality_page(db, query, limit=limit, offset=offset)


_ALLOWED_FA_UPLOADS = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".png": ("image/png", bytes.fromhex("89504e470d0a1a0a")),
    ".jpg": ("image/jpeg", bytes.fromhex("ffd8ff")),
    ".jpeg": ("image/jpeg", bytes.fromhex("ffd8ff")),
}


def _safe_attachment_name(filename: str | None) -> str:
    raw_name = (filename or "attachment").replace("\\", "/")
    name = Path(raw_name).name.replace(chr(13), "").replace(chr(10), "").strip()
    if (
        not name or len(name) > 255 or name in {".", ".."}
        or chr(0) in name
        or any(ord(character) < 32 or ord(character) == 127 for character in name)
    ):
        raise HTTPException(422, "Invalid attachment filename")
    return name


@router.post("/failure-cases/{case_id}/attachments", status_code=201)
async def upload_failure_case_attachment(
    case_id: int,
    upload: UploadFile = File(...),
    actor: User = Depends(require_permission("ic.manage")),
    db: AsyncSession = Depends(get_db),
):
    case = await db.scalar(_locked_failure_case_query(case_id))
    if case is None:
        raise HTTPException(404, "Failure case not found")
    if case.status == "closed":
        raise HTTPException(409, "Closed FA cases are immutable")
    filename = _safe_attachment_name(upload.filename)
    extension = Path(filename).suffix.lower()
    expected = _ALLOWED_FA_UPLOADS.get(extension)
    if expected is None:
        raise HTTPException(415, "Only PDF, PNG and JPEG evidence files are accepted")
    declared_type, signature = expected
    if upload.content_type and upload.content_type.lower() != declared_type:
        raise HTTPException(415, "File extension and declared media type do not match")
    root = Path(settings.attachment_storage_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    storage_key = uuid.uuid4().hex
    temporary = root / (storage_key + ".part")
    destination = root / storage_key
    digest = hashlib.sha256()
    size = 0
    prefix = b""
    committed = False
    try:
        with temporary.open("xb") as output:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > settings.attachment_max_bytes:
                    raise HTTPException(413, "Attachment exceeds the configured size limit")
                if len(prefix) < len(signature):
                    prefix += chunk[:len(signature) - len(prefix)]
                digest.update(chunk)
                output.write(chunk)
        if size == 0 or not prefix.startswith(signature):
            raise HTTPException(415, "File content does not match an accepted file signature")
        os.replace(temporary, destination)
        item = ICFailureAnalysisAttachment(
            case_id=case.id,
            original_filename=filename,
            media_type=declared_type,
            size_bytes=size,
            sha256=digest.hexdigest(),
            storage_key=storage_key,
            uploaded_by=actor.id,
        )
        db.add(item)
        await db.flush()
        db.add(ICFailureAnalysisEvent(
            case_id=case.id,
            event_type="attachment_uploaded",
            event_data={"attachment_id": item.id, "filename": filename, "sha256": item.sha256, "size_bytes": size},
            actor_user_id=actor.id,
        ))
        await write_audit(
            db, actor_user_id=actor.id, action="ic.fa.attachment.upload",
            entity_type="ic_failure_analysis_attachment", entity_id=str(item.id),
            details={"case_id": case.id, "sha256": item.sha256, "size_bytes": size},
        )
        await db.commit()
        committed = True
        await db.refresh(item)
        return item
    except Exception:
        await db.rollback()
        if not committed and destination.exists():
            destination.unlink()
        raise
    finally:
        if temporary.exists():
            temporary.unlink()
        await upload.close()


@router.get("/failure-cases/{case_id}/attachments")
async def list_failure_case_attachments(
    case_id: int,
    _: User = Depends(require_permission("ic.read")),
    db: AsyncSession = Depends(get_db),
):
    if await db.get(ICFailureAnalysisCase, case_id) is None:
        raise HTTPException(404, "Failure case not found")
    return list((await db.scalars(
        select(ICFailureAnalysisAttachment)
        .where(ICFailureAnalysisAttachment.case_id == case_id)
        .order_by(ICFailureAnalysisAttachment.uploaded_at, ICFailureAnalysisAttachment.id)
    )).all())


@router.get("/failure-cases/{case_id}/attachments/{attachment_id}/download")
async def download_failure_case_attachment(
    case_id: int,
    attachment_id: int,
    actor: User = Depends(require_permission("ic.read")),
    db: AsyncSession = Depends(get_db),
):
    item = await db.get(ICFailureAnalysisAttachment, attachment_id)
    if item is None or item.case_id != case_id:
        raise HTTPException(404, "FA attachment not found")
    root = Path(settings.attachment_storage_root).expanduser().resolve()
    path = (root / item.storage_key).resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(404, "FA attachment content is unavailable")
    if not _failure_case_attachment_is_intact(item, root):
        raise HTTPException(409, "FA attachment size or SHA-256 integrity check failed")
    await write_audit(
        db, actor_user_id=actor.id, action="ic.fa.attachment.download",
        entity_type="ic_failure_analysis_attachment", entity_id=str(item.id),
        details={"case_id": case_id, "filename": item.original_filename,
                 "media_type": item.media_type, "size_bytes": item.size_bytes,
                 "sha256": item.sha256},
    )
    await db.commit()
    return FileResponse(
        path,
        media_type=item.media_type,
        filename=item.original_filename,
        content_disposition_type="attachment",
        headers={"X-Content-SHA256": item.sha256, "X-Content-Type-Options": "nosniff"},
    )


class ReliabilityReportRevisionCreate(BaseModel):
    revision_reason: str = Field(min_length=5, max_length=2000)

    @field_validator("revision_reason")
    @classmethod
    def clean_revision_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 5:
            raise ValueError("A meaningful revision reason is required")
        return value


def _validate_reliability_report_revision(*, status: str, is_latest: bool) -> None:
    if status != "approved":
        raise HTTPException(409, "Only an approved reliability report can be revised")
    if not is_latest:
        raise HTTPException(409, "A revision must be based on the latest report version")


@router.post("/reliability-reports/{report_id}/revisions", status_code=201)
async def create_reliability_report_revision(
    report_id: int,
    payload: ReliabilityReportRevisionCreate,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    snapshot = await db.get(ICReliabilityReport, report_id)
    if snapshot is None:
        raise HTTPException(404, "Reliability report not found")
    # Preserve the global hierarchy: parent lot -> study -> report.
    study_snapshot = await db.get(ICReliabilityStudy, snapshot.study_id)
    if study_snapshot is None:
        raise HTTPException(404, "Reliability report study not found")
    lot = await db.scalar(
        select(ICLot).where(ICLot.id == study_snapshot.lot_id).with_for_update()
    )
    if lot is None:
        raise HTTPException(404, "Reliability report lot not found")
    study = await db.scalar(
        select(ICReliabilityStudy)
        .where(ICReliabilityStudy.id == study_snapshot.id, ICReliabilityStudy.lot_id == lot.id)
        .with_for_update()
    )
    if study is None:
        raise HTTPException(409, "Reliability report study no longer matches its lot")
    source = await db.scalar(_locked_reliability_report_for_study_query(
        study_id=study.id, report_id=report_id
    ))
    if source is None:
        raise HTTPException(404, "Reliability report not found")
    latest = await db.scalar(
        select(ICReliabilityReport)
        .where(ICReliabilityReport.report_code == source.report_code)
        .order_by(ICReliabilityReport.version.desc())
        .limit(1)
    )
    _validate_reliability_report_revision(status=source.status, is_latest=latest is not None and latest.id == source.id)
    _verify_ic_report_snapshot(source.content)
    revision = ICReliabilityReport(
        report_code=source.report_code,
        version=source.version + 1,
        study_id=source.study_id,
        status="draft",
        content=source.content,
        created_by=actor.id,
        revision_reason=payload.revision_reason,
        supersedes_report_id=source.id,
    )
    db.add(revision)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="ic.reliability.report.create_revision",
        entity_type="ic_reliability_report", entity_id=str(revision.id),
        details={"report_code": revision.report_code, "version": revision.version,
                 "supersedes_report_id": source.id, "revision_reason": payload.revision_reason},
    )
    await db.commit()
    await db.refresh(revision)
    return _reliability_report_view(revision)


@router.get("/reliability-reports/{report_id}/pdf")
async def download_reliability_report_pdf(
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
    candidate = await db.get(ICReliabilityReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Reliability report not found")
    study = await db.get(ICReliabilityStudy, candidate.study_id)
    if study is None:
        raise HTTPException(409, "Reliability report study no longer exists")
    # Recheck calibration impact before every issued-report export. A report
    # approved before an adverse calibration finding must not remain distributable.
    await _lock_ic_report_calibration_impact_context(db, study.equipment_id)
    item = await db.scalar(_locked_quality_report_query(ICReliabilityReport, report_id))
    if item is None:
        raise HTTPException(404, "Reliability report not found")
    if item.study_id != study.id:
        raise HTTPException(409, "Reliability report study changed during export")
    if item.status != "approved":
        raise HTTPException(409, "Only finally approved reliability reports may be exported")
    _verify_ic_report_snapshot(item.content)
    report_template = await load_report_template(db)
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ReliabilityTitle", parent=styles["Title"], fontName="STSong-Light", fontSize=17, leading=22)
    body_style = ParagraphStyle("ReliabilityBody", parent=styles["BodyText"], fontName="STSong-Light", fontSize=8, leading=11)
    heading_style = ParagraphStyle("ReliabilityHeading", parent=styles["Heading2"], fontName="STSong-Light", fontSize=11, leading=15)
    data = item.content or {}
    study = data.get("study", {})
    summary = data.get("summary", {})
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=12*mm, leftMargin=12*mm, topMargin=12*mm, bottomMargin=12*mm)
    story = report_identity_flowables(report_template, body_style) + [
        Paragraph("半导体产品可靠性试验报告", title_style),
        Paragraph(f"报告编号：{escape(item.report_code)}　版本：v{item.version}　状态：已批准", body_style),
        Paragraph(f"快照 SHA-256：{escape(item.content['snapshot_sha256'])}", body_style),
        Paragraph(f"快照采集时间：{escape(str(item.content.get('captured_at', '')))}", body_style),
        Paragraph(f"修订原因：{escape(item.revision_reason or '初始版本')}", body_style),
        Spacer(1, 4*mm), Paragraph("一、试验信息", heading_style),
    ]
    info = [
        ["试验编号", study.get("study_number", ""), "产品型号", study.get("product_code", "")],
        ["批次号", study.get("lot_number", ""), "试验类型", study.get("test_type", "")],
        ["受控标准", study.get("test_standard", ""), "样品数量", str(study.get("sample_quantity", ""))],
        ["计划时长(h)", str(study.get("planned_duration_hours", "")), "观察时点(h)", ", ".join(map(str, study.get("planned_observation_hours", [])))],
        ["方法", f"{study.get('method_code') or study.get('method_document_id') or ''} / {study.get('method_version') or ''}", "设备", study.get("equipment_name") or str(study.get("equipment_id") or "未关联")],
        ["应力条件", str(study.get("stress_conditions", {})), "完成时间", study.get("completed_at") or ""],
    ]
    table = Table([[Paragraph(escape(str(cell)), body_style) for cell in row] for row in info], colWidths=[25*mm, 85*mm, 25*mm, 125*mm])
    table.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.35,colors.grey),("BACKGROUND",(0,0),(0,-1),colors.whitesmoke),("BACKGROUND",(2,0),(2,-1),colors.whitesmoke),("VALIGN",(0,0),(-1,-1),"TOP")]))
    story += [table, Spacer(1,4*mm), Paragraph("二、观察结果汇总", heading_style)]
    story.append(Paragraph(
        f"样品数：{summary.get('sample_count',0)}　观察记录：{summary.get('observation_count',0)}　"
        f"PASS：{summary.get('pass_count',0)}　FAIL：{summary.get('fail_count',0)}　无效：{summary.get('invalid_count',0)}",
        body_style))
    story += [Spacer(1,3*mm), Paragraph("三、逐项观察记录", heading_style)]
    rows = [["单颗编号","观察时点(h)","结果","测量数据","记录时间","记录人","备注"]]
    for row in data.get("observations", []):
        rows.append([Paragraph(escape(str(value)), body_style) for value in [
            row.get("unit_identifier",""), row.get("observation_time_hours",""), row.get("result",""),
            row.get("measurements",{}), row.get("observed_at",""), row.get("recorded_by",""), row.get("notes") or ""
        ]])
    result_table = Table(rows, repeatRows=1, colWidths=[28*mm,23*mm,18*mm,80*mm,43*mm,18*mm,50*mm])
    result_table.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.25,colors.grey),("BACKGROUND",(0,0),(-1,0),colors.lightgrey),("VALIGN",(0,0),(-1,-1),"TOP"),("FONTSIZE",(0,0),(-1,-1),7)]))
    story += [result_table, Spacer(1,4*mm), Paragraph("四、审批记录", heading_style)]
    story.append(Paragraph(
        f"编制人 ID：{item.created_by}　技术审核人 ID：{item.technical_reviewed_by}　最终批准人 ID：{item.approved_by}",
        body_style))
    page_callback = report_page_callback(report_template)
    doc.build(story, onFirstPage=page_callback, onLaterPages=page_callback)
    filename = f"{item.report_code}-v{item.version}.pdf"
    await write_audit(db, actor_user_id=actor.id, action="ic.reliability.report.export_pdf",
                      entity_type="ic_reliability_report", entity_id=str(item.id),
                      details={"filename": filename, "snapshot_sha256": item.content["snapshot_sha256"]})
    await db.commit()
    return Response(
        content=buffer.getvalue(), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


class PackageInspectionReportCreate(BaseModel):
    report_code: str = Field(min_length=3, max_length=80)
    lot_id: int = Field(gt=0)

    @field_validator("report_code")
    @classmethod
    def clean_package_report_code(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Report code is required")
        return value


class PackageInspectionReportRevisionCreate(BaseModel):
    revision_reason: str = Field(min_length=10, max_length=2000)

    @field_validator("revision_reason")
    @classmethod
    def clean_revision_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 10:
            raise ValueError("A meaningful revision reason is required")
        return value


def _validate_package_report_sources(*, product: Any, profiles: dict[int, Any], methods: dict[int, Any], equipment: dict[int, Any], inspections: list[Any]) -> None:
    """Reject incomplete source links before freezing a package report snapshot."""
    if product is None:
        raise HTTPException(409, "The lot product no longer exists; package report snapshot cannot be created")
    for row in inspections:
        profile = profiles.get(row.profile_id)
        if profile is None or profile.approved_by is None or profile.approved_at is None:
            raise HTTPException(409, f"Inspection {row.id} has no retained approved package profile")
        if profile.package_type != row.package_type:
            raise HTTPException(409, f"Inspection {row.id} package type does not match its approved profile")
        if not any(
            entry.get("name") == row.inspection_item or entry.get("code") == row.inspection_item
            for entry in (profile.inspection_items or [])
        ):
            raise HTTPException(409, f"Inspection {row.id} item is absent from its approved profile")
        method = methods.get(row.method_document_id)
        if method is None or not method.document_code or not row.method_version:
            raise HTTPException(409, f"Inspection {row.id} has an incomplete controlled method reference")
        if row.equipment_id is not None and equipment.get(row.equipment_id) is None:
            raise HTTPException(409, f"Inspection {row.id} references missing equipment")


def _package_report_equipment_ids(content: dict[str, Any]) -> list[int]:
    """Extract and validate the equipment identity retained by a package report."""
    inspections = content.get("inspections")
    if not isinstance(inspections, list):
        raise HTTPException(409, "Package report snapshot has no valid inspection equipment scope")
    equipment_ids: set[int] = set()
    for inspection in inspections:
        if not isinstance(inspection, dict):
            raise HTTPException(409, "Package report snapshot contains an invalid inspection row")
        equipment_id = inspection.get("equipment_id")
        if equipment_id is None:
            continue
        if type(equipment_id) is not int or equipment_id <= 0:
            raise HTTPException(409, "Package report snapshot contains an invalid equipment identifier")
        equipment_ids.add(equipment_id)
    return sorted(equipment_ids)


def _validate_package_report_calibration_impact_scope(
    *, equipment_ids: list[int], assessments: list[Any],
) -> None:
    """Fail closed while calibration impact for equipment in the report is unresolved.

    Package inspection records do not yet have a dedicated calibration-assessment
    candidate-ID column. Until that linkage exists, any unresolved assessment for
    equipment used by the report blocks technical review, approval and PDF delivery.
    """
    equipment_scope = set(equipment_ids)
    blocked = [
        assessment.id for assessment in assessments
        if assessment.equipment_id in equipment_scope
        and (
            assessment.status == "pending"
            or (
                assessment.status == "reviewed"
                and assessment.disposition != "no_impact"
            )
        )
    ]
    if blocked:
        raise HTTPException(
            409,
            "Package report is blocked by unresolved calibration impact assessment(s): "
            + ", ".join(str(item_id) for item_id in sorted(set(blocked))),
        )


async def _lock_package_report_calibration_context(
    db: AsyncSession, report: ICPackageInspectionReport,
) -> list[int]:
    """Lock equipment and calibration assessments before locking the report row."""
    equipment_ids = _package_report_equipment_ids(report.content)
    if not equipment_ids:
        return equipment_ids
    equipment_rows = list((await db.scalars(
        select(Equipment)
        .where(Equipment.id.in_(equipment_ids))
        .order_by(Equipment.id)
        .with_for_update()
    )).all())
    found_ids = {item.id for item in equipment_rows}
    if found_ids != set(equipment_ids):
        raise HTTPException(409, "Package report references missing equipment; calibration impact cannot be verified")
    assessments = list((await db.scalars(
        select(EquipmentCalibrationImpactAssessment)
        .where(
            EquipmentCalibrationImpactAssessment.equipment_id.in_(equipment_ids),
            EquipmentCalibrationImpactAssessment.status.in_(["pending", "reviewed"]),
        )
        .order_by(EquipmentCalibrationImpactAssessment.id)
        .with_for_update()
    )).all())
    _validate_package_report_calibration_impact_scope(
        equipment_ids=equipment_ids, assessments=assessments,
    )
    return equipment_ids


def _validate_package_report_revision(*, status: str, source_version: int, latest_version: int) -> None:
    if status != "approved":
        raise HTTPException(409, "Only an approved package report can be revised")
    if source_version != latest_version:
        raise HTTPException(409, "Only the latest approved package report version can be revised")


def _validate_package_report_technical_review(*, status: str, created_by: int, actor_id: int) -> None:
    if status != "draft":
        raise HTTPException(409, "Only draft package reports can enter technical review")
    if created_by == actor_id:
        raise HTTPException(403, "Package report author cannot review their own report")


def _validate_package_report_approval(*, status: str, created_by: int, technical_reviewed_by: int | None, actor_id: int) -> None:
    if status != "technical_reviewed" or technical_reviewed_by is None:
        raise HTTPException(409, "Technical review is required before package report approval")
    if actor_id in {created_by, technical_reviewed_by}:
        raise HTTPException(403, "Final approver must be independent of report author and technical reviewer")


def _package_report_view(item: ICPackageInspectionReport) -> dict[str, Any]:
    return {
        "id": item.id, "report_code": item.report_code, "version": item.version,
        "lot_id": item.lot_id, "status": item.status, "content": item.content,
        "created_by": item.created_by, "technical_reviewed_by": item.technical_reviewed_by,
        "technical_reviewed_at": item.technical_reviewed_at, "approved_by": item.approved_by,
        "approved_at": item.approved_at, "revision_reason": item.revision_reason,
        "supersedes_report_id": item.supersedes_report_id, "created_at": item.created_at,
    }


@router.post("/package-inspection-reports", status_code=201)
async def create_package_inspection_report(
    payload: PackageInspectionReportCreate,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    duplicate = await db.scalar(select(ICPackageInspectionReport.id).where(ICPackageInspectionReport.report_code == payload.report_code))
    if duplicate is not None:
        raise HTTPException(409, "Package inspection report code already exists")
    lot = await db.scalar(_locked_package_report_lot_query(payload.lot_id))
    if lot is None:
        raise HTTPException(404, "Lot not found")
    inspections = list((await db.scalars(
        _locked_package_report_inspections_query(lot.id)
    )).all())
    if not inspections:
        raise HTTPException(409, "No package inspection records exist for this lot")
    product = await db.get(ICProduct, lot.product_id)
    profile_ids = {row.profile_id for row in inspections}
    method_ids = {row.method_document_id for row in inspections}
    equipment_ids = {row.equipment_id for row in inspections if row.equipment_id is not None}
    # Stable ordering avoids cross-lot deadlocks when reports share source records.
    profiles = {
        key: await db.scalar(
            select(ICPackageInspectionProfile)
            .where(ICPackageInspectionProfile.id == key)
            .with_for_update()
        )
        for key in sorted(profile_ids)
    }
    methods = {
        key: await db.scalar(
            select(ControlledDocument)
            .where(ControlledDocument.id == key)
            .with_for_update()
        )
        for key in sorted(method_ids)
    }
    equipment = {
        key: await db.scalar(
            select(Equipment).where(Equipment.id == key).with_for_update()
        )
        for key in sorted(equipment_ids)
    }
    # Match the review/approval/export quality gate at report creation too:
    # a draft must not be frozen while calibration impact is unresolved.
    calibration_assessments = list((await db.scalars(
        select(EquipmentCalibrationImpactAssessment)
        .where(
            EquipmentCalibrationImpactAssessment.equipment_id.in_(sorted(equipment_ids)),
            EquipmentCalibrationImpactAssessment.status.in_(["pending", "reviewed"]),
        )
        .order_by(EquipmentCalibrationImpactAssessment.id)
        .with_for_update()
    )).all()) if equipment_ids else []
    _validate_package_report_calibration_impact_scope(
        equipment_ids=sorted(equipment_ids), assessments=calibration_assessments,
    )
    _validate_package_report_sources(
        product=product, profiles=profiles, methods=methods,
        equipment=equipment, inspections=inspections,
    )
    snapshot = {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "product": {
            "id": product.id, "product_code": product.product_code,
            "product_name": product.product_name, "device_family": product.device_family,
            "package_type": product.package_type,
        },
        "lot": {"id": lot.id, "lot_number": lot.lot_number, "quantity": lot.quantity, "status_at_report": lot.status},
        "summary": {
            "total": len(inspections),
            "pass": sum(row.result == "pass" for row in inspections),
            "fail": sum(row.result == "fail" for row in inspections),
            "conditional": sum(row.result == "conditional" for row in inspections),
            "not_applicable": sum(row.result == "not_applicable" for row in inspections),
        },
        "profiles": [{
            "id": profile.id, "profile_code": profile.profile_code, "revision": profile.revision,
            "package_type": profile.package_type, "inspection_items": profile.inspection_items,
            "change_reason": profile.change_reason, "approved_by": profile.approved_by,
            "approved_at": profile.approved_at.isoformat() if profile.approved_at else None,
        } for profile in profiles.values() if profile is not None],
        "inspections": [{
            "id": row.id, "unit_identifier": row.unit_identifier, "package_type": row.package_type,
            "inspection_item": row.inspection_item, "result": row.result, "disposition": row.disposition,
            "defect_code": row.defect_code, "evidence_reference": row.evidence_reference,
            "inspection_data": row.inspection_data, "profile_id": row.profile_id,
            "method_document_id": row.method_document_id,
            "method_code": getattr(methods.get(row.method_document_id), "document_code", None),
            "method_version": row.method_version, "equipment_id": row.equipment_id,
            "equipment_code": getattr(equipment.get(row.equipment_id), "equipment_code", None),
            "inspected_by": row.inspected_by, "inspected_at": row.inspected_at.isoformat(),
        } for row in inspections],
    }
    _seal_ic_report_snapshot(snapshot)
    item = ICPackageInspectionReport(
        report_code=payload.report_code, version=1, lot_id=lot.id,
        status="draft", content=snapshot, created_by=actor.id,
    )
    db.add(item)
    await _flush_initial_ic_report(
        db, item, table_name="ic_package_inspection_reports",
        constraint_name="uq_ic_package_inspection_report_code_version",
        conflict_message="Package inspection report code already exists",
    )
    await write_audit(db, actor_user_id=actor.id, action="ic.package.report.create",
        entity_type="ic_package_inspection_report", entity_id=str(item.id),
        details={"report_code": item.report_code, "lot_id": lot.id, "inspection_count": len(inspections)})
    await db.commit()
    await db.refresh(item)
    return _package_report_view(item)


@router.get("/package-inspection-reports")
async def list_package_inspection_reports(
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    rows = await _load_complete_ic_quality_rows(
        db, select(ICPackageInspectionReport).order_by(ICPackageInspectionReport.created_at.desc(), ICPackageInspectionReport.id.desc())
    )
    return [_package_report_view(row) for row in rows]


@router.post("/package-inspection-reports/{report_id}/revision", status_code=201)
async def create_package_inspection_report_revision(
    report_id: int,
    payload: PackageInspectionReportRevisionCreate,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    snapshot = await db.get(ICPackageInspectionReport, report_id)
    if snapshot is None:
        raise HTTPException(404, "Package inspection report not found")
    # Match package inspection/report creation: parent lot -> equipment and
    # calibration assessments -> child report. Do not create a new report
    # revision while the source equipment has unresolved calibration impact.
    lot = await db.scalar(select(ICLot).where(ICLot.id == snapshot.lot_id).with_for_update())
    if lot is None:
        raise HTTPException(404, "Package inspection report lot not found")
    equipment_ids = await _lock_package_report_calibration_context(db, snapshot)
    source = await db.scalar(_locked_package_report_for_lot_query(
        lot_id=lot.id, report_id=report_id
    ))
    if source is None:
        raise HTTPException(404, "Package inspection report not found")
    if _package_report_equipment_ids(source.content) != equipment_ids:
        raise HTTPException(409, "Package report equipment scope changed during calibration quality review")
    latest_version = await db.scalar(select(func.max(ICPackageInspectionReport.version)).where(
        ICPackageInspectionReport.report_code == source.report_code
    ))
    _validate_package_report_revision(
        status=source.status, source_version=source.version,
        latest_version=latest_version or source.version,
    )
    _verify_ic_report_snapshot(source.content)
    captured_at = datetime.now(timezone.utc).isoformat()
    revised_content = dict(source.content)
    revised_content["revision"] = {
        "reason": payload.revision_reason,
        "supersedes_report_id": source.id,
        "supersedes_version": source.version,
        "created_at": captured_at,
    }
    _seal_ic_report_snapshot(revised_content)
    item = ICPackageInspectionReport(
        report_code=source.report_code, version=source.version + 1,
        lot_id=source.lot_id, status="draft", content=revised_content,
        created_by=actor.id, revision_reason=payload.revision_reason,
        supersedes_report_id=source.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="ic.package.report.revision_create",
        entity_type="ic_package_inspection_report", entity_id=str(item.id),
        details={"report_code": item.report_code, "version": item.version,
            "supersedes_report_id": source.id, "reason": payload.revision_reason})
    await db.commit()
    await db.refresh(item)
    return _package_report_view(item)


@router.post("/package-inspection-reports/{report_id}/technical-review")
async def technical_review_package_inspection_report(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.review"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(ICPackageInspectionReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Package inspection report not found")
    equipment_ids = await _lock_package_report_calibration_context(db, candidate)
    item = await db.scalar(_locked_quality_report_query(ICPackageInspectionReport, report_id))
    if item is None:
        raise HTTPException(404, "Package inspection report not found")
    if _package_report_equipment_ids(item.content) != equipment_ids:
        raise HTTPException(409, "Package report equipment scope changed during calibration quality review")
    _verify_ic_report_snapshot(item.content)
    _validate_package_report_technical_review(status=item.status, created_by=item.created_by, actor_id=actor.id)
    item.status, item.technical_reviewed_by, item.technical_reviewed_at = "technical_reviewed", actor.id, datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="ic.package.report.technical_review",
        entity_type="ic_package_inspection_report", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return _package_report_view(item)


@router.post("/package-inspection-reports/{report_id}/approve")
async def approve_package_inspection_report(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(ICPackageInspectionReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Package inspection report not found")
    equipment_ids = await _lock_package_report_calibration_context(db, candidate)
    item = await db.scalar(_locked_quality_report_query(ICPackageInspectionReport, report_id))
    if item is None:
        raise HTTPException(404, "Package inspection report not found")
    if _package_report_equipment_ids(item.content) != equipment_ids:
        raise HTTPException(409, "Package report equipment scope changed during calibration quality review")
    _verify_ic_report_snapshot(item.content)
    _validate_package_report_approval(status=item.status, created_by=item.created_by,
        technical_reviewed_by=item.technical_reviewed_by, actor_id=actor.id)
    item.status, item.approved_by, item.approved_at = "approved", actor.id, datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="ic.package.report.approve",
        entity_type="ic_package_inspection_report", entity_id=str(item.id))
    await db.commit()
    await db.refresh(item)
    return _package_report_view(item)


@router.get("/package-inspection-reports/{report_id}/pdf")
async def download_package_inspection_report_pdf(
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

    candidate = await db.get(ICPackageInspectionReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Package inspection report not found")
    equipment_ids = await _lock_package_report_calibration_context(db, candidate)
    item = await db.scalar(_locked_quality_report_query(ICPackageInspectionReport, report_id))
    if item is None:
        raise HTTPException(404, "Package inspection report not found")
    if _package_report_equipment_ids(item.content) != equipment_ids:
        raise HTTPException(409, "Package report equipment scope changed during calibration quality review")
    if item.status != "approved":
        raise HTTPException(409, "Only finally approved package reports may be exported")
    _verify_ic_report_snapshot(item.content)
    report_template = await load_report_template(db)
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    styles = getSampleStyleSheet()
    title = ParagraphStyle("PackageTitle", parent=styles["Title"], fontName="STSong-Light", fontSize=16, leading=21)
    body = ParagraphStyle("PackageBody", parent=styles["BodyText"], fontName="STSong-Light", fontSize=7, leading=9)
    heading = ParagraphStyle("PackageHeading", parent=styles["Heading2"], fontName="STSong-Light", fontSize=10, leading=13)
    data = item.content
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=10*mm, leftMargin=10*mm, topMargin=10*mm, bottomMargin=10*mm)
    story = report_identity_flowables(report_template, body) + [Paragraph("集成电路封装检查报告", title),
        Paragraph(f"报告编号：{escape(item.report_code)}　版本：v{item.version}　批次：{escape(str(data.get('lot', {}).get('lot_number', '')))}", body),
        Paragraph(f"快照 SHA-256：{escape(item.content['snapshot_sha256'])}", body),
        Paragraph(f"快照采集时间：{escape(str(data.get('captured_at', '')))}", body),
        Spacer(1, 4*mm), Paragraph("一、产品与批次信息", heading)]
    product, lot, summary = data.get("product", {}), data.get("lot", {}), data.get("summary", {})
    info = [["产品型号", product.get("product_code", ""), "产品名称", product.get("product_name", "")],
        ["封装类型", product.get("package_type", ""), "批次数量", str(lot.get("quantity", ""))],
        ["报告时批次状态", lot.get("status_at_report", ""), "检查记录数", str(summary.get("total", 0))],
        ["PASS / FAIL", f"{summary.get('pass', 0)} / {summary.get('fail', 0)}", "其他", f"{summary.get('conditional', 0)} / {summary.get('not_applicable', 0)}"]]
    table = Table([[Paragraph(escape(str(v)), body) for v in row] for row in info], colWidths=[25*mm, 70*mm, 25*mm, 130*mm])
    table.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.3,colors.grey),("VALIGN",(0,0),(-1,-1),"TOP")]))
    story += [table, Spacer(1, 3*mm), Paragraph("二、采用的封装检查标准", heading)]
    profile_rows = [["标准代码", "版本", "封装类型", "检查项目", "验收准则", "受控依据"]]
    for profile in data.get("profiles", []):
        for entry in profile.get("inspection_items", []):
            source = f"{entry.get('criteria_document_id')} / {entry.get('criteria_document_version')}"
            profile_rows.append([profile.get("profile_code", ""), profile.get("revision", ""),
                profile.get("package_type", ""), entry.get("name", entry.get("code", "")),
                str(entry.get("acceptance_criteria", {})), source])
    profile_table = Table([[Paragraph(escape(str(v)), body) for v in row] for row in profile_rows],
        repeatRows=1, colWidths=[30*mm, 15*mm, 25*mm, 35*mm, 115*mm, 35*mm])
    profile_table.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.25,colors.grey),
        ("BACKGROUND",(0,0),(-1,0),colors.lightgrey),("VALIGN",(0,0),(-1,-1),"TOP")]))
    story += [profile_table, Spacer(1, 3*mm), Paragraph("三、封装检查明细", heading)]
    rows = [["单颗编号", "封装类型", "检查项目", "结果", "处置", "缺陷代码", "检查数据", "方法/版本", "设备"]]
    for row in data.get("inspections", []):
        vals = [row.get("unit_identifier", ""), row.get("package_type", ""), row.get("inspection_item", ""),
            row.get("result", ""), row.get("disposition", ""), row.get("defect_code") or "",
            str(row.get("inspection_data", {})), f"{row.get('method_code') or row.get('method_document_id')} / {row.get('method_version')}",
            row.get("equipment_code") or "手工检查"]
        rows.append([Paragraph(escape(str(v)), body) for v in vals])
    detail = Table(rows, repeatRows=1, colWidths=[23*mm, 20*mm, 30*mm, 13*mm, 17*mm, 20*mm, 70*mm, 32*mm, 25*mm])
    detail.setStyle(TableStyle([("GRID",(0,0),(-1,-1),0.25,colors.grey),("BACKGROUND",(0,0),(-1,0),colors.lightgrey),("VALIGN",(0,0),(-1,-1),"TOP")]))
    story += [detail, Spacer(1, 3*mm), Paragraph("四、审批记录", heading),
        Paragraph(f"编制人 ID：{item.created_by}　技术审核人 ID：{item.technical_reviewed_by}　最终批准人 ID：{item.approved_by}", body)]
    page_callback = report_page_callback(report_template)
    doc.build(story, onFirstPage=page_callback, onLaterPages=page_callback)
    await write_audit(db, actor_user_id=actor.id, action="ic.package.report.pdf_export",
        entity_type="ic_package_inspection_report", entity_id=str(item.id),
        details={"report_code": item.report_code, "version": item.version,
            "snapshot_sha256": item.content["snapshot_sha256"]})
    await db.commit()
    return Response(content=buffer.getvalue(), media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{item.report_code}-v{item.version}.pdf"'})
