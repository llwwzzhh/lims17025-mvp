"""Raw data, review, report, nonconformity, audit and validation endpoints."""

from datetime import date, datetime, timezone, timedelta
import hashlib
import json
import os
import uuid
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from fastapi.responses import FileResponse

from app.core.audit import write_audit
from app.core.config import settings
from app.core.security import require_permission
from app.db import get_db
from app.models.core import Contract, ControlledDocument, Customer, DocumentVersion, Equipment, EquipmentCalibration, EquipmentCalibrationImpactAssessment, EquipmentCalibrationImpactNonconformity, EquipmentCalibrationImpactReportAction, EquipmentCalibrationReportRestriction, EquipmentCheck, EquipmentMaintenance, Sample, SampleCustodyTransfer, SampleEvent, SampleReceiptInspection, TestTask, TestTemplate
from app.api.personnel import require_current_authorization
from app.models.identity import AuditLog, Role, User
from app.models.quality import CAPAAction, DataCorrection, Nonconformity, NonconformityEvent, NonconformityEvidence, CAPADueDateExtension, CAPAEvidenceLink, CAPAReminder, RawDataRecord, Report, SystemValidationRecord, WorkflowReview
from app.models.laboratory_reliability import LaboratoryReliabilityObservation, LaboratoryReliabilityObservationCorrection, LaboratoryReliabilityStudy
from app.models.optocoupler import LaboratoryOptocouplerReport
from app.api.laboratory_reliability import _ensure_reliability_calibration_impact_clear
from app.models.laboratory_external_providers import LaboratoryExternalProvider, LaboratoryExternalProviderEvaluation
from app.models.external_test_results import ExternalTestResultSubmission, ExternalTestResultReview, ExternalTestResultFile
from app.api.external_test_results import verify_external_result_submission_file, _ensure_external_task_calibration_impact_clear
from app.schemas_quality import (
    AuditView, CAPAActionApproval, CAPAActionCreate, CAPAActionImplementation, CAPAActionVerification, CAPAActionView, CAPADueDateExtensionCreate, CAPADueDateExtensionReview, CAPADueDateExtensionView, CAPAEvidenceLinkCreate, CAPAEvidenceLinkView, CAPAReminderView, CAPAEscalationReviewCreate, FailureAnalysisRecordCreate, FailureAnalysisReviewCreate, FailureAnalysisCapaLinkCreate, DataCorrectionCreate, DataCorrectionReview, DataCorrectionView, NonconformityCreate,
    NonconformityEffectivenessVerification, NonconformityReopen, NonconformityUpdate, NonconformityView, RawDataCreate, RawDataView,
    ReportCreate, ReportRevisionCreate, ReportView, ReviewCreate, ReviewView, NonconformityEventView,
    ValidationCreate, ValidationView,
)

router = APIRouter(prefix="/api", tags=["records and quality"])


async def _load_complete_quality_rows(db: AsyncSession, query, batch_size: int = 500):
    """Load a complete legacy register in bounded batches instead of silently truncating it."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)


async def _load_quality_page(db: AsyncSession, query, *, limit: int, offset: int):
    total = int(await db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0)
    items = list((await db.scalars(query.limit(limit).offset(offset))).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset,
            "has_more": offset + len(items) < total}


def _validate_external_submission_task_provider(*, task_id: int, assigned_provider_id: int, submission_task_id: int, submission_provider_id: int) -> None:
    if submission_task_id != task_id or submission_provider_id != assigned_provider_id:
        raise HTTPException(409, "The outsourced report submission must belong to the task's currently assigned provider")


def _build_external_provider_evaluation_snapshot(evaluation):
    if evaluation is None:
        raise HTTPException(409, "An approved external-provider evaluation is required for report traceability")
    return {
        "evaluation_id": evaluation.id,
        "result": evaluation.result,
        "evaluation_date": evaluation.evaluation_date,
        "next_review_date": evaluation.next_review_date,
        "evaluated_by": evaluation.evaluated_by,
        "criteria_summary": evaluation.criteria_summary,
        "evidence_reference": evaluation.evidence_reference,
    }


def _locked_latest_external_submission_query(task_id: int):
    return select(ExternalTestResultSubmission).where(
        ExternalTestResultSubmission.task_id == task_id
    ).order_by(
        ExternalTestResultSubmission.received_at.desc(),
        ExternalTestResultSubmission.id.desc(),
    ).limit(1).with_for_update()


def _locked_latest_external_review_query(submission_id: int):
    return select(ExternalTestResultReview).where(
        ExternalTestResultReview.submission_id == submission_id
    ).order_by(
        ExternalTestResultReview.reviewed_at.desc(),
        ExternalTestResultReview.id.desc(),
    ).limit(1).with_for_update()


def _locked_external_file_query(submission_id: int):
    return select(ExternalTestResultFile).where(
        ExternalTestResultFile.submission_id == submission_id
    ).with_for_update()


def _validate_external_report_ready(*, provider_id: int | None, provider_status: str | None = None, evaluation_result: str | None = None, next_review_date=None, submission_exists: bool = False, review_decision: str | None = None, file_attached: bool = False, file_integrity_valid: bool = False, today=None) -> None:
    if provider_id is None:
        return
    if provider_status != "approved" or evaluation_result != "acceptable":
        raise HTTPException(409, "Outsourced report requires a currently approved provider with an acceptable evaluation")
    if next_review_date is None:
        raise HTTPException(409, "A documented next review date is required for the current provider evaluation")
    if next_review_date < (today or datetime.now(timezone.utc).date()):
        raise HTTPException(409, "External provider evaluation is overdue")
    if not submission_exists or review_decision != "accepted":
        raise HTTPException(409, "An externally submitted report must be independently accepted before laboratory report creation")
    if not file_attached:
        raise HTTPException(409, "The external report binary must be uploaded and its SHA-256 verified before laboratory report creation")
    if not file_integrity_valid:
        raise HTTPException(409, "The archived external report failed its integrity check; laboratory report creation is blocked")


def _locked_task_query(task_id: int):
    return select(TestTask).where(TestTask.id == task_id).with_for_update()


def _locked_raw_data_query(record_id: int):
    return select(RawDataRecord).where(RawDataRecord.id == record_id).with_for_update()


def _raw_values_sha256(values: dict[str, Any]) -> str:
    """Return a deterministic digest; reject non-JSON numeric values such as NaN/Infinity."""
    serialized = json.dumps(
        values, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def _raw_data_integrity_result(record: RawDataRecord) -> dict[str, Any]:
    """Classify one immutable raw-data record without modifying its evidence."""
    if not record.values_sha256:
        return {
            "record_id": record.id, "status": "legacy_unsealed",
            "stored_sha256": None, "calculated_sha256": None,
        }
    try:
        calculated = _raw_values_sha256(record.values or {})
    except (TypeError, ValueError):
        calculated = None
    return {
        "record_id": record.id,
        "status": "verified" if calculated == record.values_sha256 else "mismatch",
        "stored_sha256": record.values_sha256,
        "calculated_sha256": calculated,
    }


def _locked_report_query(report_id: int):
    return select(Report).where(Report.id == report_id).with_for_update()


def _locked_report_series_query(report_code: str):
    return select(Report).where(Report.report_code == report_code).order_by(
        Report.version, Report.id
    ).with_for_update()


def _validate_report_revision_approval(series: list[Report], item: Report) -> Report | None:
    """Require a revision to supersede its immediate, currently approved predecessor."""
    parent_report_id = (item.content or {}).get("source_snapshot_parent_report_id")
    if parent_report_id is None:
        if item.version != 1:
            raise HTTPException(409, "A non-initial report version must identify its approved predecessor before approval")
        return None
    predecessor = next((row for row in series if row.id == parent_report_id), None)
    if (
        predecessor is None
        or predecessor.report_code != item.report_code
        or predecessor.version != item.version - 1
        or predecessor.status != "approved"
        or not series
        or series[-1].id != item.id
    ):
        raise HTTPException(409, "A report revision can only be approved when its immediate predecessor is still the latest approved version")
    return predecessor


def _locked_quality_method_query(document_id: int):
    return select(ControlledDocument).where(
        ControlledDocument.id == document_id
    ).with_for_update()


def _locked_report_source_query(model: Any, source_id: int):
    return select(model).where(model.id == source_id).with_for_update()


def _latest_technical_review_query(task_id: int):
    return select(WorkflowReview).where(
        WorkflowReview.task_id == task_id,
        WorkflowReview.stage == "technical",
    ).order_by(
        WorkflowReview.reviewed_at.desc(), WorkflowReview.id.desc()
    ).limit(1).with_for_update()


def _locked_report_method_version_query(document_id: int, version: str):
    return select(DocumentVersion).where(
        DocumentVersion.document_id == document_id,
        DocumentVersion.version == version,
    ).with_for_update()


def _snapshot_time(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _data_correction_snapshot(row: Any) -> dict[str, Any]:
    return {
        "id": row.id, "raw_data_id": row.raw_data_id,
        "previous_values": dict(row.previous_values or {}),
        "corrected_values": dict(row.corrected_values or {}),
        "previous_values_sha256": row.previous_values_sha256,
        "corrected_values_sha256": row.corrected_values_sha256,
        "reason": row.reason, "corrected_by": row.corrected_by,
        "status": row.status, "reviewed_by": row.reviewed_by,
        "reviewed_at": _snapshot_time(row.reviewed_at), "review_notes": row.review_notes,
        "corrected_at": _snapshot_time(row.corrected_at),
    }


def _build_report_source_snapshot(
    *,
    generated_at: datetime,
    task: Any,
    sample: Any,
    contract: Any,
    customer: Any,
    sample_events: list[Any],
    receipt_inspections: list[Any],
    custody_transfers: list[Any],
    template: Any,
    method: Any,
    method_version_record: Any,
    equipment: Any,
    calibrations: list[Any],
    checks: list[Any],
    maintenances: list[Any],
    raw_records: list[Any],
    corrections: list[Any],
    reviews: list[Any],
) -> dict[str, Any]:
    def calibration_view(row: Any) -> dict[str, Any]:
        return {
            "certificate_number": row.certificate_number,
            "calibrated_at": _snapshot_time(row.calibrated_at),
            "valid_until": _snapshot_time(row.valid_until),
            "result": row.result,
            "certificate_reference": row.certificate_reference,
            "recorded_by": row.recorded_by,
        }

    def check_view(row: Any) -> dict[str, Any]:
        return {
            "check_type": row.check_type,
            "checked_at": _snapshot_time(row.checked_at),
            "result": row.result,
            "observations": row.observations,
            "performed_by": row.performed_by,
            "reviewed_by": row.reviewed_by,
        }

    def maintenance_view(row: Any) -> dict[str, Any]:
        return {
            "maintenance_type": row.maintenance_type,
            "description": row.description,
            "performed_at": _snapshot_time(row.performed_at),
            "next_due_at": _snapshot_time(row.next_due_at),
            "performed_by": row.performed_by,
        }

    return {
        "schema_version": 1,
        "generated_at": _snapshot_time(generated_at),
        "task": {
            "id": task.id, "task_code": task.task_code, "status": task.status,
            "method_version": task.method_version, "equipment_id": task.equipment_id,
            "assigned_to": task.assigned_to, "created_by": task.created_by,
            "completed_at": _snapshot_time(task.completed_at),
        },
        "customer": {"id": customer.id, "customer_code": customer.customer_code, "name": customer.name},
        "contract": {
            "id": contract.id, "contract_code": contract.contract_code, "scope": contract.scope,
            "review_status": contract.review_status, "review_notes": contract.review_notes,
            "review_checklist": dict(contract.review_checklist or {}),
            "reviewed_by": contract.reviewed_by, "reviewed_at": _snapshot_time(contract.reviewed_at),
        },
        "sample": {
            "id": sample.id, "sample_code": sample.sample_code, "model": sample.model,
            "manufacturer": sample.manufacturer, "lot_number": sample.lot_number,
            "serial_number": sample.serial_number, "quantity": sample.quantity,
            "receipt_status": sample.receipt_status, "condition_on_receipt": sample.condition_on_receipt,
            "current_location": sample.current_location, "status": sample.status,
            "received_at": _snapshot_time(sample.received_at),
        },
        "sample_custody": {
            "events": [{
                "id": row.id, "event_type": row.event_type, "location": row.location,
                "notes": row.notes, "actor_user_id": row.actor_user_id,
                "occurred_at": _snapshot_time(row.occurred_at),
            } for row in sample_events],
            "receipt_inspections": [{
                "id": row.id, "quantity_received": row.quantity_received,
                "packaging_condition": row.packaging_condition, "seal_condition": row.seal_condition,
                "identification_match": row.identification_match, "decision": row.decision,
                "condition_notes": row.condition_notes, "discrepancy_notes": row.discrepancy_notes,
                "reviewed_by": row.reviewed_by, "reviewed_at": _snapshot_time(row.reviewed_at),
            } for row in receipt_inspections],
            "transfers": [{
                "id": row.id, "from_location": row.from_location, "to_location": row.to_location,
                "sender_user_id": row.sender_user_id, "recipient_user_id": row.recipient_user_id,
                "status": row.status, "dispatch_condition": row.dispatch_condition,
                "received_condition": row.received_condition, "decision_notes": row.decision_notes,
                "confirmed_at": _snapshot_time(row.confirmed_at), "created_at": _snapshot_time(row.created_at),
            } for row in custody_transfers],
        },
        "template": {
            "id": template.id, "template_code": template.template_code, "name": template.name,
            "test_type": template.test_type, "method_document_id": template.method_document_id,
            "method_version": template.method_version, "parameters": dict(template.parameters or {}),
            "acceptance_criteria": dict(template.acceptance_criteria or {}),
        },
        "method": None if method is None else {
            "id": method.id, "document_code": method.document_code, "title": method.title,
            "status": method.status, "current_version": method.current_version,
        },
        "method_version_record": None if method_version_record is None else {
            "id": method_version_record.id, "version": method_version_record.version,
            "status": method_version_record.status, "change_summary": method_version_record.change_summary,
            "file_reference": method_version_record.file_reference,
            "approved_by": method_version_record.approved_by,
            "approved_at": _snapshot_time(method_version_record.approved_at),
            "created_at": _snapshot_time(method_version_record.created_at),
        },
        "equipment": None if equipment is None else {
            "id": equipment.id, "equipment_code": equipment.equipment_code, "name": equipment.name,
            "model": equipment.model, "serial_number": equipment.serial_number,
            "status": equipment.status, "location": equipment.location,
            "calibration_due_at": _snapshot_time(equipment.calibration_due_at),
            "maintenance_due_at": _snapshot_time(equipment.maintenance_due_at),
            "calibrations": [calibration_view(row) for row in calibrations],
            "checks": [check_view(row) for row in checks],
            "maintenance": [maintenance_view(row) for row in maintenances],
        },
        "raw_data": [{
            "id": row.id, "record_type": row.record_type, "values": dict(row.values or {}),
            "source_filename": row.source_filename, "source_sha256": row.source_sha256,
            "values_sha256": row.values_sha256,
            "recorded_by": row.recorded_by, "recorded_at": _snapshot_time(row.recorded_at),
        } for row in raw_records],
        "data_corrections": [_data_correction_snapshot(row) for row in corrections],
        "technical_reviews": [{
            "id": row.id, "stage": row.stage, "decision": row.decision,
            "comments": row.comments, "reviewer_id": row.reviewer_id,
            "reviewed_at": _snapshot_time(row.reviewed_at),
        } for row in reviews],
    }




async def _ensure_no_pending_data_corrections(
    db: AsyncSession,
    raw_data_ids: list[int],
    expected_approved_ids: set[int] | None = None,
) -> None:
    if not raw_data_ids:
        if expected_approved_ids:
            raise HTTPException(409, "Report snapshot references corrections without source raw data")
        return
    corrections = list((await db.scalars(
        select(DataCorrection).where(
            DataCorrection.raw_data_id.in_(raw_data_ids),
        ).order_by(DataCorrection.raw_data_id, DataCorrection.id).with_for_update()
    )).all())
    pending_ids = [row.id for row in corrections if row.status == "pending"]
    if pending_ids:
        raise HTTPException(
            409,
            f"Report creation, approval, or revision is blocked while data corrections await independent review: {pending_ids}",
        )
    if expected_approved_ids is not None:
        current_approved_ids = {row.id for row in corrections if row.status == "approved"}
        if current_approved_ids != expected_approved_ids:
            raise HTTPException(
                409,
                "Approved data corrections changed after the report snapshot was created; create a controlled report revision before approval",
            )


def _verify_report_source_snapshot(content: dict[str, Any]) -> bool:
    snapshot = content.get("source_snapshot")
    digest = content.get("source_snapshot_sha256")
    if snapshot is None and digest is None:
        return False
    if not isinstance(snapshot, dict) or not isinstance(digest, str):
        raise HTTPException(409, "Report source snapshot is incomplete")
    actual = hashlib.sha256(json.dumps(
        snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    ).encode("utf-8")).hexdigest()
    if actual != digest:
        raise HTTPException(409, "Report source snapshot integrity verification failed")
    return True


def _require_report_source_snapshot(content: dict[str, Any]) -> bool:
    verified = _verify_report_source_snapshot(content)
    if not verified:
        raise HTTPException(409, "A report without a verifiable source snapshot cannot be approved")
    return True


def _locked_nonconformity_query(nc_id: int):
    return select(Nonconformity).where(Nonconformity.id == nc_id).with_for_update()


def _locked_capa_action_query(action_id: int):
    return select(CAPAAction).where(CAPAAction.id == action_id).with_for_update()


def _locked_capa_actions_for_nonconformity_query(nonconformity_id: int):
    return select(
        CAPAAction.id, CAPAAction.status, CAPAAction.supersedes_action_id
    ).where(
        CAPAAction.nonconformity_id == nonconformity_id
    ).order_by(CAPAAction.id).with_for_update()


def _locked_nonconformity_evidence_query(evidence_id: int):
    return select(NonconformityEvidence).where(
        NonconformityEvidence.id == evidence_id
    ).with_for_update()


def _normalize_capa_datetime(value: datetime) -> datetime:
    """Normalize database and request timestamps to aware UTC for safe comparisons."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _validate_capa_action_due_at(due_at: datetime, *, now: datetime | None = None) -> datetime:
    """Require a future, timezone-aware deadline for a newly proposed CAPA action."""
    if due_at.tzinfo is None or due_at.utcoffset() is None:
        raise HTTPException(422, "CAPA action due date must include a valid timezone")
    normalized_due = _normalize_capa_datetime(due_at)
    current = _normalize_capa_datetime(now or datetime.now(timezone.utc))
    if normalized_due <= current:
        raise HTTPException(422, "CAPA action due date must be in the future")
    return normalized_due


async def _validate_capa_action_owner_active(db: AsyncSession, owner_id: int) -> None:
    """Revalidate the assigned CAPA owner at approval and implementation time."""
    owner = await db.get(User, owner_id, with_for_update=True)
    if owner is None or not owner.is_active:
        raise HTTPException(409, f"CAPA action owner {owner_id} is no longer active")


def _classify_capa_reminder(*, due_at: datetime, now: datetime) -> str | None:
    due = _normalize_capa_datetime(due_at)
    current = _normalize_capa_datetime(now)
    if due.date() < current.date():
        return "overdue_escalated" if current - due >= timedelta(days=3) else "overdue"
    if due.date() == current.date():
        return "due_today"
    if due <= current + timedelta(days=3):
        return "due_soon"
    return None



def _require_quality_manager(actor: User) -> None:
    if not any(role.key == "quality_manager" for role in actor.roles):
        raise HTTPException(403, "Only an active quality manager may review escalated CAPA actions")


def _validate_system_validation_approval(item: SystemValidationRecord, actor_id: int) -> None:
    """Enforce independent, evidence-backed approval of executed system validation."""
    if item.performed_by == actor_id:
        raise HTTPException(403, "Validation performer cannot approve their own record")
    if item.approved_by is not None or item.approved_at is not None:
        raise HTTPException(409, "Validation record has already been approved")
    if item.outcome not in {"passed", "conditionally_accepted"}:
        raise HTTPException(409, "Only passed or formally conditionally accepted validation can be approved")
    if not (item.evidence_reference or "").strip():
        raise HTTPException(409, "Validation approval requires a traceable evidence reference")
    if not (item.test_summary or "").strip() or not (item.scope or "").strip():
        raise HTTPException(409, "Validation scope and execution summary must be complete before approval")
    if item.outcome == "conditionally_accepted" and len(item.test_summary.strip()) < 30:
        raise HTTPException(409, "Conditional acceptance requires a detailed rationale, restrictions and follow-up plan in the execution summary")


async def _check_capa_escalation_reviews(db: AsyncSession, *, nonconformity_id: int) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(days=3)
    actions = list((await db.scalars(select(CAPAAction).where(
        CAPAAction.nonconformity_id == nonconformity_id,
        CAPAAction.status.in_(("approved", "implemented")),
        CAPAAction.due_at <= cutoff,
    ))).all())
    if not actions:
        return
    events = list((await db.scalars(select(NonconformityEvent).where(
        NonconformityEvent.nonconformity_id == nonconformity_id,
        NonconformityEvent.event_type == "capa_escalation_reviewed",
    ))).all())
    reviewed_ids = {event.details.get("action_id") for event in events if event.details.get("review_status") == "reviewed"}
    pending = sorted(action.id for action in actions if action.id not in reviewed_ids)
    if pending:
        raise HTTPException(409, f"逾期至少3天的 CAPA 尚未完成质量负责人升级评审：{pending}")


def _check_capa_extension_reviewer(*, requested_by: int, action_owner_id: int, action_proposed_by: int, actor_id: int) -> None:
    if actor_id in {requested_by, action_owner_id, action_proposed_by}:
        raise HTTPException(403, "Extension requester, CAPA owner, and CAPA proposer cannot review the extension")


def _validate_capa_escalation_target_resolution_at(target_resolution_at: datetime | None, *, now: datetime | None = None) -> None:
    """Require any escalation target date to be timezone-aware and in the future."""
    if target_resolution_at is None:
        return
    if target_resolution_at.tzinfo is None or target_resolution_at.utcoffset() is None:
        raise HTTPException(422, "CAPA escalation target resolution must include a valid timezone")
    if _normalize_capa_datetime(target_resolution_at) <= _normalize_capa_datetime(now or datetime.now(timezone.utc)):
        raise HTTPException(422, "CAPA escalation target resolution must be in the future")


def _validate_capa_due_date_extension(*, status_value: str, current_due_at: datetime, requested_due_at: datetime, now: datetime) -> tuple[datetime, datetime]:
    if status_value not in {"approved", "implemented"}:
        raise HTTPException(409, "Only active approved CAPA actions may request a due-date extension")
    if requested_due_at.tzinfo is None or requested_due_at.utcoffset() is None:
        raise HTTPException(422, "Requested due date must include a valid timezone")
    current_due = _normalize_capa_datetime(current_due_at)
    requested_due = _normalize_capa_datetime(requested_due_at)
    current_time = _normalize_capa_datetime(now)
    if requested_due <= current_due or requested_due <= current_time:
        raise HTTPException(422, "Extension must move the due date later and into the future")
    return current_due, requested_due


def _validate_capa_evidence_scope(*, action_nonconformity_id: int, evidence_nonconformity_id: int) -> None:
    if action_nonconformity_id != evidence_nonconformity_id:
        raise HTTPException(422, "Evidence must belong to the same nonconformity as the CAPA action")


def _validate_nonconformity_risk(*, risk_level: str, risk_assessment: str | None, due_at: datetime | None) -> None:
    """Require a documented assessment and controlled response deadline for high risks."""
    if risk_level not in {"low", "medium", "high", "critical"}:
        raise HTTPException(422, "Risk level must be low, medium, high, or critical")
    if risk_level in {"high", "critical"}:
        if due_at is None:
            raise HTTPException(422, "High and critical nonconformities require a due date")
        if risk_assessment is None or len(risk_assessment.strip()) < 10:
            raise HTTPException(422, "High and critical nonconformities require a risk assessment of at least 10 characters")
    elif risk_assessment is not None and not risk_assessment.strip():
        raise HTTPException(422, "Risk assessment cannot be blank")


def _require_failure_analysis_text(value: str | None, *, field_name: str) -> None:
    if value is None or len(value.strip()) < 10:
        raise HTTPException(422, f"{field_name} must contain at least 10 meaningful characters")


def _validate_optocoupler_nc_transition(
    *,
    target_status: str,
    immediate_action: str | None,
    root_cause: str | None,
    corrective_action: str | None,
    effectiveness_check: str | None,
    created_by: int,
    actor_id: int,
    optocoupler_test_record_id: int | None = None,
    laboratory_optocoupler_test_record_id: int | None = None,
    laboratory_reliability_observation_id: int | None = None,
    effectiveness_verified_by: int | None = None,
    effectiveness_outcome: str | None = None,
    effectiveness_evidence_reference: str | None = None,
) -> None:
    # Apply the stricter semiconductor controls to both internal production tests
    # and customer-sample measurements performed by the independent laboratory.
    if (
        optocoupler_test_record_id is None
        and laboratory_optocoupler_test_record_id is None
        and laboratory_reliability_observation_id is None
    ):
        return
    if target_status in {"investigating", "action_pending", "effectiveness_check", "closed"}:
        _require_failure_analysis_text(immediate_action, field_name="Containment / immediate action")
    if target_status in {"effectiveness_check", "closed"}:
        _require_failure_analysis_text(root_cause, field_name="Root cause analysis")
        _require_failure_analysis_text(corrective_action, field_name="Corrective action")
    if target_status == "closed":
        if not effectiveness_check or effectiveness_outcome != "passed" or not effectiveness_evidence_reference:
            raise HTTPException(422, "A passed effectiveness verification with evidence is required before closure")
        if effectiveness_verified_by is None or effectiveness_verified_by == created_by or effectiveness_verified_by == actor_id:
            raise HTTPException(403, "Effectiveness verification must be performed by an independent person")
        if created_by == actor_id:
            raise HTTPException(403, "The person who opened the optocoupler nonconformity cannot close it")


def _validate_nonconformity_closure_verification(
    *,
    actor_id: int,
    created_by: int,
    owner_id: int | None,
    verified_by: int | None,
    verified_at: datetime | None,
    outcome: str | None,
    evidence_reference: str | None,
) -> None:
    """Require passed, recorded, independent effectiveness verification before any NC closure."""
    if outcome != "passed" or verified_by is None or verified_at is None or not evidence_reference or not evidence_reference.strip():
        raise HTTPException(409, "A recorded, passed effectiveness verification with evidence is required before nonconformity closure")
    if verified_by in {created_by, owner_id}:
        raise HTTPException(409, "Effectiveness verification must be independent of the NC creator and owner")
    if actor_id in {created_by, owner_id, verified_by}:
        raise HTTPException(403, "NC closure must be performed by someone other than the creator, owner, and effectiveness verifier")


def _validate_failure_analysis_acceptance_gate(events: list[NonconformityEvent]) -> None:
    """Require independent acceptance of the latest structured FA before progression."""
    submissions = [event for event in events if event.event_type == "structured_failure_analysis_submitted"]
    if not submissions:
        return  # Preserve the established narrative-only workflow for legacy NCs.
    latest = max(submissions, key=lambda event: (event.created_at, event.id))
    accepted = any(
        review.event_type == "structured_failure_analysis_reviewed"
        and (review.details or {}).get("source_event_id") == latest.id
        and (review.details or {}).get("decision") == "accepted"
        for review in events
    )
    if not accepted:
        raise HTTPException(
            409,
            "最新结构化失效分析尚未获得独立审核接受；补充证据或重新提交并接受审核后，方可进入有效性验证或关闭",
        )



def _validate_failure_analysis_capa_link(*, action_nonconformity_id: int, analysis_nonconformity_id: int, action_status: str, latest_analysis: bool, review_decision: str | None) -> None:
    if action_nonconformity_id != analysis_nonconformity_id:
        raise HTTPException(422, "CAPA action and failure analysis must belong to the same nonconformity")
    if action_status not in {"proposed", "approved", "implemented"}:
        raise HTTPException(409, "Failure analysis can only be linked to an active CAPA action")
    if not latest_analysis:
        raise HTTPException(409, "Only the latest structured failure analysis may be linked to CAPA")
    if review_decision != "accepted":
        raise HTTPException(409, "Only an independently accepted failure analysis may support CAPA root-cause work")

def _validate_reliability_correction_nc_closure(impact_statuses: list[str]) -> None:
    """Do not close a reliability NC while an approved data correction awaits impact review."""
    blocking = {"awaiting_approval", "pending_assessment"}
    if any(value in blocking for value in impact_statuses):
        raise HTTPException(
            409,
            "该可靠性不符合项仍关联待完成的数据更正影响评估；完成独立评估后方可关闭",
        )



def _append_nonconformity_event(
    db: AsyncSession,
    *,
    nonconformity_id: int,
    event_type: str,
    actor_id: int,
    details: dict,
) -> None:
    """Append an immutable, attributable timeline entry."""
    db.add(NonconformityEvent(
        nonconformity_id=nonconformity_id,
        event_type=event_type,
        actor_id=actor_id,
        details=details,
    ))


@router.post("/raw-data", response_model=RawDataView, status_code=201)
async def record_raw_data(payload: RawDataCreate, actor: Annotated[User, Depends(require_permission("data.record"))], db: Annotated[AsyncSession, Depends(get_db)]):
    task = await db.scalar(_locked_task_query(payload.task_id))
    if task is None:
        raise HTTPException(404, "Task not found")
    if task.assigned_to is not None and task.assigned_to != actor.id:
        raise HTTPException(403, "Only the assigned technician may record raw data for this task")
    if task.status not in {"in_progress", "completed"}:
        raise HTTPException(409, "Raw data can only be recorded for an active or completed task")
    calibration_impact_evidence = await _ensure_external_task_calibration_impact_clear(db, task.id)
    template = await db.scalar(select(TestTemplate).where(TestTemplate.id == task.template_id).with_for_update())
    if template is None or not template.is_active or template.method_document_id is None:
        raise HTTPException(409, "An active test template linked to a controlled method is required")
    method_document = await db.scalar(_locked_quality_method_query(template.method_document_id))
    if method_document is None or method_document.status != "active":
        raise HTTPException(409, "The controlled test method is not active")
    await require_current_authorization(
        db,
        user_id=actor.id,
        test_type=template.test_type,
        method_code=method_document.document_code,
    )
    raw_values = payload.values
    try:
        values_digest = _raw_values_sha256(raw_values)
    except (TypeError, ValueError):
        raise HTTPException(422, "Raw measurement values must contain finite, JSON-compatible numbers")
    item = RawDataRecord(task_id=task.id, sample_id=task.sample_id, recorded_by=actor.id, values_sha256=values_digest, **payload.model_dump())
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="raw_data.create", entity_type="raw_data", entity_id=str(item.id), details={"task_id": task.id, "source_filename": item.source_filename, "source_sha256": item.source_sha256, "calibration_impact_assessments": calibration_impact_evidence})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/raw-data/{record_id}/integrity")
async def verify_raw_data_integrity(record_id: int, _: Annotated[User, Depends(require_permission("data.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    record = await db.get(RawDataRecord, record_id)
    if record is None:
        raise HTTPException(404, "Raw data record not found")
    return _raw_data_integrity_result(record)


@router.get("/raw-data/integrity-audit")
async def audit_raw_data_integrity(
    _: Annotated[User, Depends(require_permission("data.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    after_id: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
):
    """Page through raw records for a read-only integrity audit; use next_after_id until null."""
    # Read one look-ahead row so the cursor is only advertised when another page exists.
    page = list((await db.scalars(
        select(RawDataRecord)
        .where(RawDataRecord.id > after_id)
        .order_by(RawDataRecord.id)
        .limit(limit + 1)
    )).all())
    has_more = len(page) > limit
    records = page[:limit]
    results = [_raw_data_integrity_result(record) for record in records]
    counts = {
        status: sum(1 for result in results if result["status"] == status)
        for status in ("verified", "mismatch", "legacy_unsealed")
    }
    return {
        "scanned": len(results),
        "counts": counts,
        "results": results,
        "next_after_id": records[-1].id if has_more and records else None,
    }


@router.get("/raw-data", response_model=list[RawDataView])
async def list_raw_data(_: Annotated[User, Depends(require_permission("data.read"))], db: Annotated[AsyncSession, Depends(get_db)], task_id: int | None = None):
    query = select(RawDataRecord).order_by(RawDataRecord.recorded_at.desc(), RawDataRecord.id.desc())
    if task_id is not None:
        query = query.where(RawDataRecord.task_id == task_id)
    return await _load_complete_quality_rows(db, query)


@router.get("/raw-data/paged")
async def list_raw_data_paged(
    _: Annotated[User, Depends(require_permission("data.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    task_id: int | None = None, limit: int = 100, offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
    query = select(RawDataRecord).order_by(RawDataRecord.recorded_at.desc(), RawDataRecord.id.desc())
    if task_id is not None:
        query = query.where(RawDataRecord.task_id == task_id)
    return await _load_quality_page(db, query, limit=limit, offset=offset)


@router.post("/raw-data/{record_id}/corrections", response_model=DataCorrectionView, status_code=201)
async def correct_raw_data(record_id: int, payload: DataCorrectionCreate, actor: Annotated[User, Depends(require_permission("data.correct"))], db: Annotated[AsyncSession, Depends(get_db)]):
    candidate = await db.get(RawDataRecord, record_id)
    if candidate is None:
        raise HTTPException(404, "Raw data record not found")
    task = await db.scalar(_locked_task_query(candidate.task_id))
    if task is None:
        raise HTTPException(409, "Parent task no longer exists")
    record = await db.scalar(_locked_raw_data_query(record_id))
    if record is None:
        raise HTTPException(404, "Raw data record not found")
    template = await db.get(TestTemplate, task.template_id)
    if template is None or not template.is_active or template.method_document_id is None:
        raise HTTPException(409, "An active test template linked to a controlled method is required")
    method_document = await db.get(ControlledDocument, template.method_document_id)
    if method_document is None or method_document.status != "active":
        raise HTTPException(409, "The controlled test method is not active")
    await require_current_authorization(
        db,
        user_id=actor.id,
        test_type=template.test_type,
        method_code=method_document.document_code,
    )
    # Measurement-result corrections must not be used to bypass an unresolved
    # calibration-impact assessment. Non-measurement metadata annotations belong
    # in the separate audit/NC timeline rather than this numeric raw-data workflow.
    calibration_impact_evidence = await _ensure_external_task_calibration_impact_clear(
        db, task.id
    )
    previous_values = dict(record.values or {})
    corrected_values = dict(payload.corrected_values)
    if previous_values == corrected_values:
        raise HTTPException(422, "A data correction must change at least one recorded value")
    def _canonical_values_digest(values: dict[str, Any]) -> str:
        return hashlib.sha256(json.dumps(
            values, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")).hexdigest()
    correction = DataCorrection(
        raw_data_id=record.id,
        previous_values=previous_values,
        corrected_values=corrected_values,
        previous_values_sha256=_canonical_values_digest(previous_values),
        corrected_values_sha256=_canonical_values_digest(corrected_values),
        reason=payload.reason,
        corrected_by=actor.id,
        status="pending",
    )
    # Keep the original raw record immutable. The correction is a separate, attributable event.
    db.add(correction)
    await db.flush()
    correction_snapshot = _data_correction_snapshot(correction)
    await write_audit(
        db, actor_user_id=actor.id, action="raw_data.correct",
        entity_type="raw_data", entity_id=str(record.id),
        details={
            "task_id": task.id,
            "correction": correction_snapshot,
            "calibration_impact_assessments": calibration_impact_evidence,
        },
    )
    await db.commit()
    await db.refresh(correction)
    return correction



def _check_data_correction_review(*, status_value: str, corrected_by: int, actor_id: int) -> None:
    if status_value != "pending":
        raise HTTPException(409, "Only pending data corrections can be reviewed")
    if corrected_by == actor_id:
        raise HTTPException(403, "Data correction reviewer must be independent of the person who submitted the correction")


@router.post("/data-corrections/{correction_id}/review", response_model=DataCorrectionView)
async def review_data_correction(correction_id: int, payload: DataCorrectionReview, actor: Annotated[User, Depends(require_permission("data.correct.review"))], db: Annotated[AsyncSession, Depends(get_db)]):
    candidate = await db.get(DataCorrection, correction_id)
    if candidate is None:
        raise HTTPException(404, "Data correction not found")
    record = await db.scalar(_locked_raw_data_query(candidate.raw_data_id))
    if record is None:
        raise HTTPException(409, "Original raw data record is no longer available")
    correction = await db.scalar(select(DataCorrection).where(DataCorrection.id == correction_id).with_for_update())
    if correction is None or correction.raw_data_id != record.id:
        raise HTTPException(409, "Data correction relationship changed during review")
    _check_data_correction_review(status_value=correction.status, corrected_by=correction.corrected_by, actor_id=actor.id)
    task = await db.get(TestTask, record.task_id)
    if task is None:
        raise HTTPException(409, "The correction's parent task no longer exists")
    calibration_impact_evidence = []
    if payload.decision == "approved":
        calibration_impact_evidence = await _ensure_external_task_calibration_impact_clear(
            db, task.id
        )
    correction.status = payload.decision
    correction.reviewed_by = actor.id
    correction.reviewed_at = datetime.now(timezone.utc)
    correction.review_notes = payload.notes
    await write_audit(
        db, actor_user_id=actor.id, action="raw_data.correction_review",
        entity_type="data_correction", entity_id=str(correction.id),
        details={
            "raw_data_id": record.id, "task_id": task.id,
            "decision": payload.decision, "notes": payload.notes,
            "correction": _data_correction_snapshot(correction),
            "calibration_impact_assessments": calibration_impact_evidence,
        },
    )
    await db.commit()
    await db.refresh(correction)
    return correction


@router.get("/raw-data/{record_id}/corrections", response_model=list[DataCorrectionView])
async def list_data_corrections(record_id: int, _: Annotated[User, Depends(require_permission("data.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(RawDataRecord, record_id) is None:
        raise HTTPException(404, "Raw data record not found")
    return list((await db.scalars(select(DataCorrection).where(DataCorrection.raw_data_id == record_id).order_by(DataCorrection.corrected_at))).all())


@router.post("/tasks/{task_id}/complete", response_model=ReviewView, status_code=201)
async def complete_task(task_id: int, _: Annotated[User, Depends(require_permission("tasks.execute"))], db: Annotated[AsyncSession, Depends(get_db)]):
    task = await db.scalar(_locked_task_query(task_id))
    if task is None:
        raise HTTPException(404, "Task not found")
    if task.status != "in_progress":
        raise HTTPException(409, "Only in-progress tasks can be completed")
    task.status = "completed"
    task.completed_at = datetime.now(timezone.utc)
    await db.commit()
    return ReviewView.model_construct(task_id=task.id, stage="execution", decision="accepted", reviewer_id=task.assigned_to or task.created_by, comments="Execution completed", reviewed_at=task.completed_at, id=0)


@router.post("/tasks/{task_id}/reviews", response_model=ReviewView, status_code=201)
async def review_task(task_id: int, payload: ReviewCreate, actor: Annotated[User, Depends(require_permission("tasks.review"))], db: Annotated[AsyncSession, Depends(get_db)]):
    task = await db.scalar(_locked_task_query(task_id))
    if task is None:
        raise HTTPException(404, "Task not found")
    if task.status not in {"completed", "under_review"}:
        raise HTTPException(409, "Task must be completed before review")
    if actor.id in {task.created_by, task.assigned_to}:
        raise HTTPException(403, "Technical reviewer must be independent of task creator and assigned technician")
    item = WorkflowReview(task_id=task.id, stage="technical", decision=payload.decision, comments=payload.comments, reviewer_id=actor.id)
    task.status = "reviewed" if payload.decision == "accepted" else "in_progress" if payload.decision == "needs_correction" else "rejected"
    db.add(item)
    await write_audit(db, actor_user_id=actor.id, action="task.review", entity_type="test_task", entity_id=str(task.id), details={"decision": payload.decision})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/tasks/{task_id}/reviews", response_model=list[ReviewView])
async def list_task_reviews(task_id: int, _: Annotated[User, Depends(require_permission("tasks.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(TestTask, task_id) is None:
        raise HTTPException(404, "Task not found")
    return list((await db.scalars(select(WorkflowReview).where(WorkflowReview.task_id == task_id).order_by(WorkflowReview.reviewed_at))).all())


@router.post("/reports", response_model=ReportView, status_code=201)
async def create_report(payload: ReportCreate, actor: Annotated[User, Depends(require_permission("reports.create"))], db: Annotated[AsyncSession, Depends(get_db)]):
    task = await db.scalar(_locked_task_query(payload.task_id))
    if task is None or task.status != "reviewed":
        raise HTTPException(409, "Task must pass technical review before report creation")
    calibration_impact_evidence = await _ensure_external_task_calibration_impact_clear(db, task.id)
    if "source_snapshot" in payload.content or "source_snapshot_sha256" in payload.content:
        raise HTTPException(422, "Report source snapshots are generated by the server and cannot be supplied by clients")

    sample = await db.scalar(_locked_report_source_query(Sample, task.sample_id))
    if sample is None:
        raise HTTPException(409, "Report task sample is no longer available")
    contract = await db.scalar(_locked_report_source_query(Contract, sample.contract_id))
    customer = await db.scalar(_locked_report_source_query(Customer, sample.customer_id))
    template = await db.scalar(_locked_report_source_query(TestTemplate, task.template_id))
    if contract is None or customer is None or template is None:
        raise HTTPException(409, "Report source master data is incomplete")
    sample_events = list((await db.scalars(
        select(SampleEvent).where(SampleEvent.sample_id == sample.id)
        .order_by(SampleEvent.occurred_at, SampleEvent.id).with_for_update()
    )).all())
    receipt_inspections = list((await db.scalars(
        select(SampleReceiptInspection).where(SampleReceiptInspection.sample_id == sample.id)
        .order_by(SampleReceiptInspection.reviewed_at, SampleReceiptInspection.id).with_for_update()
    )).all())
    custody_transfers = list((await db.scalars(
        select(SampleCustodyTransfer).where(SampleCustodyTransfer.sample_id == sample.id)
        .order_by(SampleCustodyTransfer.created_at, SampleCustodyTransfer.id).with_for_update()
    )).all())

    if contract.customer_id != sample.customer_id:
        raise HTTPException(409, "Report sample and contract customer references do not match")
    method = await db.scalar(_locked_report_source_query(ControlledDocument, template.method_document_id)) if template.method_document_id else None
    method_version = task.method_version or template.method_version
    if method is None or not method_version:
        raise HTTPException(409, "Report creation requires a controlled method and exact method version")
    method_version_record = await db.scalar(
        _locked_report_method_version_query(method.id, method_version)
    )
    if method_version_record is None or method_version_record.status not in {"approved", "superseded"}:
        raise HTTPException(409, "The exact approved controlled method version used by the task is missing")
    equipment = await db.scalar(_locked_report_source_query(Equipment, task.equipment_id)) if task.equipment_id else None
    if task.equipment_id is not None and equipment is None:
        raise HTTPException(409, "The task's referenced equipment record is missing")
    calibrations: list[Any] = []
    checks: list[Any] = []
    maintenances: list[Any] = []
    if equipment is not None:
        calibrations = list((await db.scalars(
            select(EquipmentCalibration).where(EquipmentCalibration.equipment_id == equipment.id)
            .order_by(EquipmentCalibration.calibrated_at, EquipmentCalibration.id).with_for_update()
        )).all())
        checks = list((await db.scalars(
            select(EquipmentCheck).where(EquipmentCheck.equipment_id == equipment.id)
            .order_by(EquipmentCheck.checked_at, EquipmentCheck.id).with_for_update()
        )).all())
        maintenances = list((await db.scalars(
            select(EquipmentMaintenance).where(EquipmentMaintenance.equipment_id == equipment.id)
            .order_by(EquipmentMaintenance.performed_at, EquipmentMaintenance.id).with_for_update()
        )).all())

    raw_records = list((await db.scalars(
        select(RawDataRecord).where(RawDataRecord.task_id == task.id)
        .order_by(RawDataRecord.recorded_at, RawDataRecord.id).with_for_update()
    )).all())
    raw_record_ids = [row.id for row in raw_records]
    await _ensure_no_pending_data_corrections(db, raw_record_ids)
    corrections = list((await db.scalars(
        select(DataCorrection).where(DataCorrection.raw_data_id.in_(raw_record_ids), DataCorrection.status == "approved")
        .order_by(DataCorrection.corrected_at, DataCorrection.id).with_for_update()
    )).all()) if raw_record_ids else []
    reviews = list((await db.scalars(
        select(WorkflowReview).where(WorkflowReview.task_id == task.id)
        .order_by(WorkflowReview.reviewed_at, WorkflowReview.id).with_for_update()
    )).all())
    external_result_snapshot = None
    if task.external_provider_id is not None:
        provider = await db.scalar(select(LaboratoryExternalProvider).where(
            LaboratoryExternalProvider.id == task.external_provider_id
        ).with_for_update())
        latest_evaluation = await db.scalar(select(LaboratoryExternalProviderEvaluation).where(
            LaboratoryExternalProviderEvaluation.provider_id == task.external_provider_id
        ).order_by(LaboratoryExternalProviderEvaluation.evaluation_date.desc(), LaboratoryExternalProviderEvaluation.id.desc()).limit(1).with_for_update())
        # Serialize report snapshot creation with receipt, upload and review operations,
        # all of which lock the immutable submission parent before writing child records.
        latest_submission = await db.scalar(_locked_latest_external_submission_query(task.id))
        latest_external_review = await db.scalar(
            _locked_latest_external_review_query(latest_submission.id)
        ) if latest_submission else None
        external_file = await db.scalar(
            _locked_external_file_query(latest_submission.id)
        ) if latest_submission else None
        if latest_submission is not None:
            _validate_external_submission_task_provider(
                task_id=task.id,
                assigned_provider_id=task.external_provider_id,
                submission_task_id=latest_submission.task_id,
                submission_provider_id=latest_submission.provider_id,
            )
        external_file_integrity_valid = False
        if latest_submission is not None and external_file is not None:
            external_storage_root = Path(settings.attachment_storage_root).expanduser().resolve() / "external-results"
            external_file_integrity_valid = verify_external_result_submission_file(
                submission=latest_submission,
                file_item=external_file,
                storage_root=external_storage_root,
            )
        _validate_external_report_ready(
            provider_id=task.external_provider_id,
            provider_status=provider.status if provider else None,
            evaluation_result=latest_evaluation.result if latest_evaluation else None,
            next_review_date=latest_evaluation.next_review_date if latest_evaluation else None,
            submission_exists=latest_submission is not None,
            review_decision=latest_external_review.decision if latest_external_review else None,
            file_attached=external_file is not None,
            file_integrity_valid=external_file_integrity_valid,
        )
        external_result_snapshot = {
            "provider_id": provider.id,
            "provider_code": provider.provider_code,
            "provider_name": provider.provider_name,
            "service_category": provider.service_category,
            "provider_status": provider.status,
            "provider_approved_by": provider.approved_by,
            "provider_approved_at": provider.approved_at,
            "provider_evaluation": _build_external_provider_evaluation_snapshot(latest_evaluation),
            "submission_id": latest_submission.id,
            "report_number": latest_submission.report_number,
            "report_date": latest_submission.report_date,
            "archive_reference": latest_submission.archive_reference,
            "file_name": latest_submission.file_name,
            "file_sha256": latest_submission.file_sha256,
            "file_storage": {"file_id": external_file.id, "file_name": external_file.file_name, "size_bytes": external_file.size_bytes, "sha256": external_file.sha256, "uploaded_at": external_file.uploaded_at},
            "result_summary": latest_submission.result_summary,
            "received_by": latest_submission.received_by,
            "received_at": latest_submission.received_at,
            "review_id": latest_external_review.id,
            "review_decision": latest_external_review.decision,
            "review_notes": latest_external_review.review_notes,
            "reviewed_by": latest_external_review.reviewed_by,
            "reviewed_at": latest_external_review.reviewed_at,
        }
    latest_technical_review = await db.scalar(_latest_technical_review_query(task.id))
    if latest_technical_review is None or latest_technical_review.decision != "accepted":
        raise HTTPException(409, "The latest recorded technical review must be accepted before report creation")
    if latest_technical_review.reviewer_id == actor.id:
        raise HTTPException(403, "The technical reviewer cannot create the same task's report")
    if any(row.sample_id != sample.id for row in raw_records):
        raise HTTPException(409, "Task raw-data records contain a sample reference that does not match the report sample")
    generated_at = datetime.now(timezone.utc)
    snapshot = _build_report_source_snapshot(
        generated_at=generated_at, task=task, sample=sample, contract=contract,
        customer=customer, sample_events=sample_events, receipt_inspections=receipt_inspections,
        custody_transfers=custody_transfers, template=template, method=method,
        method_version_record=method_version_record, equipment=equipment,
        calibrations=calibrations, checks=checks, maintenances=maintenances,
        raw_records=raw_records, corrections=corrections, reviews=reviews,
    )
    snapshot["calibration_impact_assessments"] = calibration_impact_evidence
    snapshot_digest = hashlib.sha256(json.dumps(
        snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    ).encode("utf-8")).hexdigest()
    content = dict(payload.content)
    if external_result_snapshot is not None:
        snapshot["external_test_result"] = external_result_snapshot
        snapshot_digest = hashlib.sha256(json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")).hexdigest()
    content["source_snapshot"] = snapshot
    content["source_snapshot_sha256"] = snapshot_digest
    item = Report(report_code=payload.report_code, task_id=task.id, content=content, created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="report.create", entity_type="report", entity_id=str(item.id), details={"source_snapshot_sha256": snapshot_digest, "raw_data_count": len(raw_records), "correction_count": len(corrections)})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/reports", response_model=list[ReportView])
async def list_reports(_: Annotated[User, Depends(require_permission("reports.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return await _load_complete_quality_rows(db, select(Report).order_by(Report.created_at.desc(), Report.id.desc()))


@router.get("/reports/paged")
async def list_reports_paged(
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)], limit: int = 100, offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
    query = select(Report).order_by(Report.created_at.desc(), Report.id.desc())
    return await _load_quality_page(db, query, limit=limit, offset=offset)


@router.post("/reports/{report_id}/approve", response_model=ReportView)
async def approve_report(report_id: int, actor: Annotated[User, Depends(require_permission("reports.approve"))], db: Annotated[AsyncSession, Depends(get_db)]):
    candidate = await db.get(Report, report_id)
    if candidate is None:
        raise HTTPException(404, "Report not found")
    series = list((await db.scalars(_locked_report_series_query(candidate.report_code))).all())
    item = next((row for row in series if row.id == report_id), None)
    if item is None:
        raise HTTPException(404, "Report not found")
    if item.status != "draft":
        raise HTTPException(409, "Only draft reports can be approved")
    if item.created_by == actor.id:
        raise HTTPException(403, "Report author cannot approve their own report")
    task = await db.scalar(_locked_task_query(item.task_id))
    if task is None or task.status != "reviewed":
        raise HTTPException(409, "The source task must remain in reviewed status until report approval")
    calibration_impact_evidence = await _ensure_external_task_calibration_impact_clear(db, task.id)
    technical_review = await db.scalar(_latest_technical_review_query(item.task_id))
    if technical_review is None or technical_review.decision != "accepted":
        raise HTTPException(409, "The latest technical review must be accepted for report approval")
    if technical_review.reviewer_id == actor.id:
        raise HTTPException(403, "The technical reviewer cannot approve the report they reviewed")
    predecessor = _validate_report_revision_approval(series, item)
    snapshot_verified = _require_report_source_snapshot(item.content or {})
    snapshot = item.content.get("source_snapshot") or {}
    raw_data_ids = [row.get("id") for row in snapshot.get("raw_data", []) if isinstance(row, dict) and row.get("id") is not None]
    expected_correction_ids = {
        row.get("id") for row in snapshot.get("data_corrections", [])
        if isinstance(row, dict) and row.get("id") is not None
    }
    if raw_data_ids:
        locked_raw_records = list((await db.scalars(
            select(RawDataRecord).where(RawDataRecord.id.in_(raw_data_ids))
            .order_by(RawDataRecord.id).with_for_update()
        )).all())
        if {row.id for row in locked_raw_records} != set(raw_data_ids):
            raise HTTPException(409, "One or more report source raw data records are no longer available")
    await _ensure_no_pending_data_corrections(db, raw_data_ids, expected_correction_ids)
    item.status = "approved"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    if predecessor is not None:
        predecessor.status = "superseded"
        predecessor.superseded_by_report_id = item.id
        await write_audit(
            db, actor_user_id=actor.id, action="report.supersede",
            entity_type="report", entity_id=str(predecessor.id),
            details={"superseded_by_report_id": item.id, "new_version": item.version},
        )
    await write_audit(db, actor_user_id=actor.id, action="report.approve", entity_type="report", entity_id=str(item.id), details={"version": item.version, "source_snapshot_verified": snapshot_verified, "supersedes_report_id": predecessor.id if predecessor else None, "calibration_impact_assessments": calibration_impact_evidence})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/reports/{report_id}/revisions", response_model=ReportView, status_code=201)
async def revise_report(report_id: int, payload: ReportRevisionCreate, actor: Annotated[User, Depends(require_permission("reports.create"))], db: Annotated[AsyncSession, Depends(get_db)]):
    candidate = await db.get(Report, report_id)
    if candidate is None:
        raise HTTPException(404, "Report not found")
    series = list((await db.scalars(_locked_report_series_query(candidate.report_code))).all())
    original = next((row for row in series if row.id == report_id), None)
    if original is None:
        raise HTTPException(404, "Report not found")
    if original.status != "approved":
        raise HTTPException(409, "Only approved reports can be revised")
    latest = series[-1] if series else original
    if original.status != "approved" or latest.id != original.id:
        raise HTTPException(409, "Only the latest approved report revision can be revised")
    if "source_snapshot" in payload.content or "source_snapshot_sha256" in payload.content:
        raise HTTPException(422, "Report source snapshots are inherited from the approved source report")
    revision_task = await db.scalar(_locked_task_query(original.task_id))
    if revision_task is None:
        raise HTTPException(409, "The original report task is no longer available")
    calibration_impact_evidence = await _ensure_external_task_calibration_impact_clear(db, revision_task.id)
    snapshot_verified = _verify_report_source_snapshot(original.content or {})
    if not snapshot_verified:
        raise HTTPException(409, "Legacy report has no verifiable source snapshot and cannot be revised through the controlled workflow")
    revision_content = dict(payload.content)
    snapshot = json.loads(json.dumps(original.content["source_snapshot"], ensure_ascii=False, default=str))
    raw_data_ids = [row.get("id") for row in snapshot.get("raw_data", []) if isinstance(row, dict) and row.get("id") is not None]
    if raw_data_ids:
        locked_raw_records = list((await db.scalars(
            select(RawDataRecord).where(RawDataRecord.id.in_(raw_data_ids))
            .order_by(RawDataRecord.id).with_for_update()
        )).all())
        if {row.id for row in locked_raw_records} != set(raw_data_ids):
            raise HTTPException(409, "One or more original raw data records are no longer available")
        await _ensure_no_pending_data_corrections(db, raw_data_ids)
        corrections = list((await db.scalars(
            select(DataCorrection).where(DataCorrection.raw_data_id.in_(raw_data_ids), DataCorrection.status == "approved")
            .order_by(DataCorrection.corrected_at, DataCorrection.id).with_for_update()
        )).all())
    else:
        corrections = []
    snapshot["data_corrections"] = [_data_correction_snapshot(row) for row in corrections]
    snapshot["calibration_impact_assessments"] = calibration_impact_evidence
    snapshot["snapshot_updated_at"] = datetime.now(timezone.utc).isoformat()
    snapshot_digest = hashlib.sha256(json.dumps(
        snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str
    ).encode("utf-8")).hexdigest()
    revision_content["source_snapshot"] = snapshot
    revision_content["source_snapshot_sha256"] = snapshot_digest
    revision_content["source_snapshot_parent_report_id"] = original.id
    item = Report(report_code=original.report_code, task_id=original.task_id, version=latest.version + 1, status="draft", content=revision_content, revision_reason=payload.revision_reason, created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="report.revision.create", entity_type="report", entity_id=str(item.id), details={"previous_report_id": original.id, "version": item.version, "reason": payload.revision_reason, "source_snapshot_sha256": snapshot_digest, "correction_count": len(corrections)})
    await db.commit()
    await db.refresh(item)
    return item


def _validate_nonconformity_source_relationships(*, task: Any | None, report: Any | None, sample_id: int | None) -> None:
    """Reject dangling or cross-linked task, report and sample references."""
    if report is not None:
        if task is None or report.task_id != task.id:
            raise HTTPException(422, "The referenced report must belong to the referenced test task")
    if task is not None and sample_id is not None and task.sample_id != sample_id:
        raise HTTPException(422, "The referenced sample must match the test task sample")


async def _build_nonconformity_source_snapshot(db: AsyncSession, payload: NonconformityCreate) -> dict[str, Any]:
    task = await db.get(TestTask, payload.task_id) if payload.task_id is not None else None
    if payload.task_id is not None and task is None:
        raise HTTPException(404, "Nonconformity source task not found")
    report = await db.get(Report, payload.report_id) if payload.report_id is not None else None
    if payload.report_id is not None and report is None:
        raise HTTPException(404, "Nonconformity source report not found")
    if report is not None and task is None:
        task = await db.get(TestTask, report.task_id)
        if task is None:
            raise HTTPException(409, "The report's source task is no longer available")
    sample_id = payload.sample_id if payload.sample_id is not None else (task.sample_id if task is not None else None)
    sample = await db.get(Sample, sample_id) if sample_id is not None else None
    if sample_id is not None and sample is None:
        raise HTTPException(404, "Nonconformity source sample not found")
    _validate_nonconformity_source_relationships(task=task, report=report, sample_id=sample_id)
    raw_records = []
    report_versions = []
    if task is not None:
        records = list((await db.scalars(
            select(RawDataRecord).where(RawDataRecord.task_id == task.id).order_by(RawDataRecord.id)
        )).all())
        raw_records = [{
            "raw_data_id": row.id, "record_type": row.record_type,
            "values_sha256": row.values_sha256, "source_sha256": row.source_sha256,
            "recorded_by": row.recorded_by, "recorded_at": _snapshot_time(row.recorded_at),
        } for row in records]
    if report is not None:
        versions = list((await db.scalars(
            _locked_report_series_query(report.report_code)
        )).all())
        report_versions = [{
            "report_id": row.id, "report_code": row.report_code, "version": row.version,
            "status": row.status, "revision_reason": row.revision_reason,
            "source_snapshot_sha256": (row.content or {}).get("source_snapshot_sha256"),
            "superseded_by_report_id": row.superseded_by_report_id,
        } for row in versions]
    return {
        "task_id": task.id if task is not None else None,
        "sample_id": sample_id,
        "report_id": report.id if report is not None else None,
        "report_code": report.report_code if report is not None else None,
        "report_version": report.version if report is not None else None,
        "raw_data": raw_records,
        "report_versions": report_versions,
        "captured_at": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/nonconformities", response_model=NonconformityView, status_code=201)
async def create_nonconformity(payload: NonconformityCreate, actor: Annotated[User, Depends(require_permission("nonconformities.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    _validate_nonconformity_risk(risk_level=payload.risk_level, risk_assessment=payload.risk_assessment, due_at=payload.due_at)
    source_snapshot = await _build_nonconformity_source_snapshot(db, payload)
    item = Nonconformity(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    await db.flush()
    event_details = {
        "nc_code": item.nc_code, "source": item.source, "risk_level": item.risk_level,
        "owner_id": item.owner_id, "due_at": item.due_at.isoformat() if item.due_at else None,
        "source_snapshot": source_snapshot,
    }
    _append_nonconformity_event(db, nonconformity_id=item.id, event_type="created", actor_id=actor.id, details=event_details)
    await write_audit(
        db, actor_user_id=actor.id, action="nonconformity.create",
        entity_type="nonconformity", entity_id=str(item.id),
        details={"source_snapshot": source_snapshot},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/nonconformities/{nc_id}/effectiveness-verification", response_model=NonconformityView)
async def verify_nonconformity_effectiveness(nc_id: int, payload: NonconformityEffectivenessVerification, actor: Annotated[User, Depends(require_permission("nonconformities.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.get(Nonconformity, nc_id, with_for_update=True)
    if item is None:
        raise HTTPException(404, "Nonconformity not found")
    if item.status not in {"action_pending", "effectiveness_check"}:
        raise HTTPException(409, "Corrective action must be pending effectiveness verification")
    if actor.id in {item.created_by, item.owner_id}:
        raise HTTPException(403, "The NC creator and corrective-action owner cannot verify effectiveness")
    evidence_rows = list((await db.scalars(
        select(NonconformityEvidence).where(
            NonconformityEvidence.nonconformity_id == item.id,
            NonconformityEvidence.evidence_type == "effectiveness",
        ).order_by(NonconformityEvidence.id)
    )).all())
    reopened_at = await _latest_nonconformity_reopened_at(db, item.id)
    effectiveness_evidence = _validate_nonconformity_effectiveness_evidence(evidence_rows, after=reopened_at)
    calibration_task_id, calibration_study_id, calibration_impact_evidence = await _ensure_nonconformity_calibration_impact_clear(db, item)
    item.effectiveness_check = payload.notes
    item.effectiveness_verified_by = actor.id
    item.effectiveness_verified_at = datetime.now(timezone.utc)
    item.effectiveness_outcome = payload.outcome
    item.effectiveness_evidence_reference = payload.evidence_reference
    item.status = "effectiveness_check" if payload.outcome == "passed" else "action_pending"
    verification_details = {
        "outcome": payload.outcome,
        "evidence_reference": payload.evidence_reference,
        "notes": payload.notes,
        "effectiveness_evidence": effectiveness_evidence,
        "calibration_task_id": calibration_task_id,
        "calibration_study_id": calibration_study_id,
        "calibration_impact_assessments": calibration_impact_evidence,
    }
    _append_nonconformity_event(
        db, nonconformity_id=item.id, event_type="effectiveness_verified",
        actor_id=actor.id, details=verification_details,
    )
    await write_audit(
        db, actor_user_id=actor.id, action="nonconformity.effectiveness_verify",
        entity_type="nonconformity", entity_id=str(item.id), details=verification_details,
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/nonconformities/{nc_id}/reopen", response_model=NonconformityView)
async def reopen_nonconformity(nc_id: int, payload: NonconformityReopen, actor: Annotated[User, Depends(require_permission("nonconformities.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.get(Nonconformity, nc_id, with_for_update=True)
    if item is None:
        raise HTTPException(404, "Nonconformity not found")
    if item.status != "closed":
        raise HTTPException(409, "Only closed nonconformities can be reopened")
    if actor.id in {item.created_by, item.closed_by, item.owner_id}:
        raise HTTPException(403, "The NC creator, owner, and previous closer cannot reopen it")
    item.status = "action_pending"
    item.closed_by = None
    item.closed_at = None
    item.effectiveness_verified_by = None
    item.effectiveness_verified_at = None
    item.effectiveness_outcome = None
    item.effectiveness_evidence_reference = None
    item.effectiveness_check = None
    _append_nonconformity_event(db, nonconformity_id=item.id, event_type="reopened", actor_id=actor.id, details={"reason": payload.reason})
    await write_audit(db, actor_user_id=actor.id, action="nonconformity.reopen", entity_type="nonconformity", entity_id=str(item.id), details={"reason": payload.reason})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/nonconformities/{nc_id}/events", response_model=list[NonconformityEventView])
async def list_nonconformity_events(nc_id: int, _: Annotated[User, Depends(require_permission("nonconformities.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(Nonconformity, nc_id) is None:
        raise HTTPException(404, "Nonconformity not found")
    return list((await db.scalars(
        select(NonconformityEvent).where(NonconformityEvent.nonconformity_id == nc_id).order_by(NonconformityEvent.created_at, NonconformityEvent.id)
    )).all())



@router.get("/nonconformities/{nc_id}/events/paged")
async def list_nonconformity_events_paged(
    nc_id: int,
    _: Annotated[User, Depends(require_permission("nonconformities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    if await db.get(Nonconformity, nc_id) is None:
        raise HTTPException(404, "Nonconformity not found")
    filtered = select(NonconformityEvent).where(NonconformityEvent.nonconformity_id == nc_id)
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    items = list((await db.scalars(
        filtered.order_by(NonconformityEvent.created_at.asc(), NonconformityEvent.id.asc())
        .offset(offset).limit(limit)
    )).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


def _validate_failure_analysis_reviewer(*, actor_id: int, author_id: int, nc_creator_id: int, nc_owner_id: int | None) -> None:
    if actor_id in {author_id, nc_creator_id, nc_owner_id}:
        raise HTTPException(403, "Failure analysis review must be independent of the analysis author, NC creator, and NC owner")


@router.post("/nonconformities/{nc_id}/failure-analysis", status_code=201)
async def create_structured_failure_analysis(
    nc_id: int,
    payload: FailureAnalysisRecordCreate,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Append a structured, attributable FA record without overwriting prior investigation."""
    nc = await db.scalar(select(Nonconformity).where(Nonconformity.id == nc_id).with_for_update())
    if nc is None:
        raise HTTPException(404, "Nonconformity not found")
    if nc.status == "closed":
        raise HTTPException(409, "Closed nonconformities are immutable")
    if not (nc.optocoupler_test_record_id or nc.laboratory_optocoupler_test_record_id or nc.laboratory_reliability_observation_id):
        raise HTTPException(422, "Structured failure analysis is only enabled for optocoupler laboratory and reliability nonconformities")
    evidence_ids = sorted(set(payload.evidence_ids))
    if len(evidence_ids) != len(payload.evidence_ids):
        raise HTTPException(422, "Duplicate evidence IDs are not allowed")
    if evidence_ids:
        evidence = list((await db.scalars(select(NonconformityEvidence).where(
            NonconformityEvidence.id.in_(evidence_ids),
            NonconformityEvidence.nonconformity_id == nc.id,
        ))).all())
        if len(evidence) != len(evidence_ids):
            raise HTTPException(422, "Every FA evidence attachment must belong to this nonconformity")
    details = {
        "analysis_method": payload.analysis_method,
        "failure_mode": payload.failure_mode.strip(),
        "observed_evidence": payload.observed_evidence.strip(),
        "root_cause_hypothesis": payload.root_cause_hypothesis.strip(),
        "hypothesis_verification": payload.hypothesis_verification.strip(),
        "conclusion": payload.conclusion.strip(),
        "evidence_ids": evidence_ids,
    }
    _append_nonconformity_event(db, nonconformity_id=nc.id, event_type="structured_failure_analysis_submitted",
        actor_id=actor.id, details=details)
    await write_audit(db, actor_user_id=actor.id, action="nonconformity.failure_analysis.submit",
        entity_type="nonconformity", entity_id=str(nc.id), details={"analysis_method": payload.analysis_method, "evidence_ids": evidence_ids})
    await db.commit()
    return {"nonconformity_id": nc.id, "event_type": "structured_failure_analysis_submitted", "actor_id": actor.id, **details}


@router.post("/nonconformities/{nc_id}/failure-analysis/{event_id}/review", status_code=201)
async def review_structured_failure_analysis(
    nc_id: int,
    event_id: int,
    payload: FailureAnalysisReviewCreate,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    nc = await db.scalar(select(Nonconformity).where(Nonconformity.id == nc_id).with_for_update())
    if nc is None:
        raise HTTPException(404, "Nonconformity not found")
    if nc.status == "closed":
        raise HTTPException(409, "Closed nonconformities cannot receive new FA reviews")
    source = await db.scalar(select(NonconformityEvent).where(
        NonconformityEvent.id == event_id,
        NonconformityEvent.nonconformity_id == nc.id,
        NonconformityEvent.event_type == "structured_failure_analysis_submitted",
    ))
    if source is None:
        raise HTTPException(404, "Structured failure analysis record not found")
    _validate_failure_analysis_reviewer(
        actor_id=actor.id, author_id=source.actor_id, nc_creator_id=nc.created_by, nc_owner_id=nc.owner_id,
    )
    prior_reviews = list((await db.scalars(select(NonconformityEvent).where(
        NonconformityEvent.nonconformity_id == nc.id,
        NonconformityEvent.event_type == "structured_failure_analysis_reviewed",
    ))).all())
    if any((row.details or {}).get("source_event_id") == event_id for row in prior_reviews):
        raise HTTPException(409, "This failure analysis record has already been reviewed; submit a new analysis record")
    details = {"source_event_id": event_id, "decision": payload.decision, "notes": payload.notes.strip()}
    _append_nonconformity_event(db, nonconformity_id=nc.id, event_type="structured_failure_analysis_reviewed",
        actor_id=actor.id, details=details)
    await write_audit(db, actor_user_id=actor.id, action="nonconformity.failure_analysis.review",
        entity_type="nonconformity", entity_id=str(nc.id), details=details)
    await db.commit()
    return {"nonconformity_id": nc.id, "event_type": "structured_failure_analysis_reviewed", "actor_id": actor.id, **details}


@router.get("/nonconformities/overdue", response_model=list[NonconformityView])
async def list_overdue_nonconformities(_: Annotated[User, Depends(require_permission("nonconformities.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    now = datetime.now(timezone.utc)
    return list((await db.scalars(select(Nonconformity).where(Nonconformity.due_at.is_not(None), Nonconformity.due_at < now, Nonconformity.status != "closed").order_by(Nonconformity.due_at))).all())


@router.get("/nonconformities", response_model=list[NonconformityView])
async def list_nonconformities(_: Annotated[User, Depends(require_permission("nonconformities.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return await _load_complete_quality_rows(db, select(Nonconformity).order_by(Nonconformity.created_at.desc(), Nonconformity.id.desc()))


@router.get("/nonconformities/paged")
async def list_nonconformities_paged(
    _: Annotated[User, Depends(require_permission("nonconformities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)], limit: int = 100, offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
    query = select(Nonconformity).order_by(Nonconformity.created_at.desc(), Nonconformity.id.desc())
    return await _load_quality_page(db, query, limit=limit, offset=offset)


@router.patch("/nonconformities/{nc_id}", response_model=NonconformityView)
async def update_nonconformity(nc_id: int, payload: NonconformityUpdate, actor: Annotated[User, Depends(require_permission("nonconformities.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.scalar(select(Nonconformity).where(Nonconformity.id == nc_id).with_for_update())
    if item is None:
        raise HTTPException(404, "Nonconformity not found")
    if item.status == "closed":
        raise HTTPException(409, "Closed records cannot be edited")
    changes = payload.model_dump(exclude_unset=True)
    if (
        item.effectiveness_outcome == "passed"
        and item.effectiveness_verified_at is not None
        and set(changes).intersection({"immediate_action", "root_cause", "corrective_action"})
    ):
        raise HTTPException(
            409,
            "Containment, root cause and corrective action cannot change after passed effectiveness verification; reopen the NC first",
        )
    _validate_nonconformity_risk(
        risk_level=changes.get("risk_level", item.risk_level),
        risk_assessment=changes.get("risk_assessment", item.risk_assessment),
        due_at=changes.get("due_at", item.due_at),
    )
    if (
        item.optocoupler_test_record_id is not None
        or item.laboratory_optocoupler_test_record_id is not None
        or item.laboratory_reliability_observation_id is not None
    ):
        target_status = changes.get("status", item.status)
        if target_status in {"effectiveness_check", "closed"}:
            fa_events = list((await db.scalars(select(NonconformityEvent).where(
                NonconformityEvent.nonconformity_id == item.id,
                NonconformityEvent.event_type.in_((
                    "structured_failure_analysis_submitted",
                    "structured_failure_analysis_reviewed",
                )),
            ).order_by(NonconformityEvent.created_at, NonconformityEvent.id))).all())
            _validate_failure_analysis_acceptance_gate(fa_events)
        _validate_optocoupler_nc_transition(
            target_status=target_status,
            immediate_action=changes.get("immediate_action", item.immediate_action),
            root_cause=changes.get("root_cause", item.root_cause),
            corrective_action=changes.get("corrective_action", item.corrective_action),
            effectiveness_check=changes.get("effectiveness_check", item.effectiveness_check),
            created_by=item.created_by,
            actor_id=actor.id,
            optocoupler_test_record_id=item.optocoupler_test_record_id,
            laboratory_optocoupler_test_record_id=item.laboratory_optocoupler_test_record_id,
            laboratory_reliability_observation_id=item.laboratory_reliability_observation_id,
            effectiveness_verified_by=item.effectiveness_verified_by,
            effectiveness_outcome=item.effectiveness_outcome,
            effectiveness_evidence_reference=item.effectiveness_evidence_reference,
        )
    for key, value in changes.items():
        setattr(item, key, value)
    if item.status == "closed":
        # Set closure provenance before any subsequent query can autoflush the status transition.
        item.closed_by = actor.id
        item.closed_at = datetime.now(timezone.utc)
    closure_effectiveness_evidence = []
    closure_calibration_task_id = None
    closure_calibration_impact_evidence = []
    closure_calibration_study_id = None
    if item.status == "closed":
        _validate_nonconformity_closure_verification(
            actor_id=actor.id,
            created_by=item.created_by,
            owner_id=item.owner_id,
            verified_by=item.effectiveness_verified_by,
            verified_at=item.effectiveness_verified_at,
            outcome=item.effectiveness_outcome,
            evidence_reference=item.effectiveness_evidence_reference,
        )
        evidence_rows = list((await db.scalars(
            select(NonconformityEvidence).where(
                NonconformityEvidence.nonconformity_id == item.id,
                NonconformityEvidence.evidence_type == "effectiveness",
            ).order_by(NonconformityEvidence.id)
        )).all())
        reopened_at = await _latest_nonconformity_reopened_at(db, item.id)
        closure_effectiveness_evidence = _validate_nonconformity_effectiveness_evidence(evidence_rows, after=reopened_at)
        closure_calibration_task_id, closure_calibration_study_id, closure_calibration_impact_evidence = await _ensure_nonconformity_calibration_impact_clear(db, item)
        if item.laboratory_reliability_observation_id is not None:
            correction_impact_statuses = list((await db.scalars(
                select(LaboratoryReliabilityObservationCorrection.impact_assessment_status).where(
                    LaboratoryReliabilityObservationCorrection.nonconformity_id == item.id,
                    LaboratoryReliabilityObservationCorrection.status == "approved",
                )
            )).all())
            _validate_reliability_correction_nc_closure(correction_impact_statuses)
        capa_actions = list((await db.execute(
            _locked_capa_actions_for_nonconformity_query(item.id)
        )).all())
        _check_capa_closure(
            [(row.id, row.status, row.supersedes_action_id) for row in capa_actions],
            require_action=item.source == "calibration_retest",
        )
        calibration_report_restrictions = []
        if item.source == "calibration_retest":
            calibration_report_restrictions = await _ensure_calibration_retest_report_restrictions_released(
                db, nonconformity_id=item.id,
            )
        await _check_capa_escalation_reviews(db, nonconformity_id=item.id)
        if not item.effectiveness_check:
            raise HTTPException(422, "Effectiveness check is required before closure")
    _append_nonconformity_event(db, nonconformity_id=item.id, event_type="updated", actor_id=actor.id, details={"changes": {key: value.isoformat() if isinstance(value, datetime) else value for key, value in changes.items()}})
    update_audit_details = {
        key: value.isoformat() if isinstance(value, datetime) else value
        for key, value in payload.model_dump(exclude_unset=True).items()
    }
    if item.status == "closed":
        update_audit_details["effectiveness_evidence"] = closure_effectiveness_evidence
        update_audit_details["calibration_task_id"] = closure_calibration_task_id
        update_audit_details["calibration_study_id"] = closure_calibration_study_id
        update_audit_details["calibration_impact_assessments"] = closure_calibration_impact_evidence
        if item.source == "calibration_retest":
            update_audit_details["calibration_report_restrictions"] = calibration_report_restrictions
    await write_audit(
        db, actor_user_id=actor.id, action="nonconformity.update",
        entity_type="nonconformity", entity_id=str(item.id),
        details=update_audit_details,
    )
    await db.commit()
    await db.refresh(item)
    return item



def _capa_verification_audit_details(item: CAPAAction, nonconformity_id: int) -> dict[str, Any]:
    """Capture the complete CAPA decision, ownership, implementation and verification snapshot."""
    return {
        "action_id": item.id,
        "nonconformity_id": nonconformity_id,
        "supersedes_action_id": item.supersedes_action_id,
        "action_type": item.action_type,
        "description": item.description,
        "owner_id": item.owner_id,
        "due_at": item.due_at.isoformat() if item.due_at else None,
        "status": item.status,
        "proposed_by": item.proposed_by,
        "proposed_at": item.proposed_at.isoformat() if item.proposed_at else None,
        "approved_by": item.approved_by,
        "approved_at": item.approved_at.isoformat() if item.approved_at else None,
        "approval_notes": item.approval_notes,
        "implementation_summary": item.implementation_summary,
        "implementation_evidence": item.implementation_evidence,
        "implemented_by": item.implemented_by,
        "implemented_at": item.implemented_at.isoformat() if item.implemented_at else None,
        "verification_outcome": item.verification_outcome,
        "verification_evidence": item.verification_evidence,
        "verification_notes": item.verification_notes,
        "verified_by": item.verified_by,
        "verified_at": item.verified_at.isoformat() if item.verified_at else None,
    }

def _validate_calibration_retest_report_restrictions(restriction_statuses: list[str | None]) -> None:
    """A calibration-retest NC cannot close while any issued affected report lacks a released restriction."""
    if any(value != "released" for value in restriction_statuses):
        raise HTTPException(
            409,
            "Calibration retest nonconformities cannot close until every issued affected report restriction is independently released",
        )


def _validate_calibration_retest_report_action_coverage(
    affected_report_ids: list[int], action_report_ids: list[int],
) -> None:
    """Require a one-to-one disposition action for every frozen affected report."""
    if (
        not isinstance(affected_report_ids, list)
        or any(type(value) is not int or value <= 0 for value in affected_report_ids)
        or len(set(affected_report_ids)) != len(affected_report_ids)
        or any(type(value) is not int or value <= 0 for value in action_report_ids)
        or len(set(action_report_ids)) != len(action_report_ids)
        or set(affected_report_ids) != set(action_report_ids)
    ):
        raise HTTPException(
            409,
            "Calibration retest nonconformity report actions must cover every frozen affected report exactly once",
        )


async def _ensure_calibration_retest_report_restrictions_released(
    db: AsyncSession, *, nonconformity_id: int,
) -> list[dict[str, Any]]:
    assessments = list((await db.scalars(
        select(EquipmentCalibrationImpactAssessment).where(
            EquipmentCalibrationImpactAssessment.id.in_(
                select(EquipmentCalibrationImpactNonconformity.assessment_id).where(
                    EquipmentCalibrationImpactNonconformity.nonconformity_id == nonconformity_id
                )
            )
        ).order_by(EquipmentCalibrationImpactAssessment.id).with_for_update()
    )).all())
    if not assessments:
        raise HTTPException(409, "Calibration retest nonconformity is missing its calibration-impact assessment link")
    assessment_ids = [assessment.id for assessment in assessments]
    action_rows = (await db.execute(
        select(
            EquipmentCalibrationImpactReportAction.id,
            EquipmentCalibrationImpactReportAction.assessment_id,
            EquipmentCalibrationImpactReportAction.report_id,
            EquipmentCalibrationImpactReportAction.action_type,
            LaboratoryOptocouplerReport.status,
            EquipmentCalibrationReportRestriction.status,
        )
        .join(
            LaboratoryOptocouplerReport,
            LaboratoryOptocouplerReport.id == EquipmentCalibrationImpactReportAction.report_id,
        )
        .outerjoin(
            EquipmentCalibrationReportRestriction,
            EquipmentCalibrationReportRestriction.report_action_id == EquipmentCalibrationImpactReportAction.id,
        )
        .where(EquipmentCalibrationImpactReportAction.assessment_id.in_(assessment_ids))
        .order_by(EquipmentCalibrationImpactReportAction.assessment_id, EquipmentCalibrationImpactReportAction.id)
        .with_for_update(of=EquipmentCalibrationImpactReportAction)
    )).all()
    rows_by_assessment: dict[int, list[Any]] = {}
    for row in action_rows:
        rows_by_assessment.setdefault(row[1], []).append(row)
    for assessment in assessments:
        rows = rows_by_assessment.get(assessment.id, [])
        _validate_calibration_retest_report_action_coverage(
            assessment.affected_report_ids or [],
            [row[2] for row in rows],
        )
        if any(row[3] != "retest" for row in rows):
            raise HTTPException(409, "Calibration retest nonconformity requires a retest disposition for every affected report")
    statuses = [row[5] for row in action_rows if row[4] in {"approved", "superseded"}]
    _validate_calibration_retest_report_restrictions(statuses)
    return [
        {"action_id": row[0], "assessment_id": row[1], "report_id": row[2],
         "action_type": row[3], "report_status": row[4], "restriction_status": row[5]}
        for row in action_rows
    ]


def _check_capa_closure(
    actions: list[tuple[int, str, int | None]], *, require_action: bool = False,
) -> None:
    if require_action and not actions:
        raise HTTPException(
            409,
            "Calibration retest nonconformities require at least one CAPA action before closure",
        )
    # A replacement may itself prove ineffective and be replaced again. Resolve
    # the whole supersession chain back to an independently verified action.
    action_states = {action_id: state for action_id, state, _ in actions}
    for action_id, _, supersedes_id in actions:
        if supersedes_id is not None and action_states.get(supersedes_id) != "ineffective":
            raise HTTPException(409, "CAPA follow-up links must reference an ineffective action in the same nonconformity")
    resolved_ids = {action_id for action_id, state, _ in actions if state == "verified"}
    successors: dict[int, set[int]] = {}
    for action_id, _, supersedes_id in actions:
        if supersedes_id is not None:
            successors.setdefault(supersedes_id, set()).add(action_id)
    unresolved = {action_id for action_id, state, _ in actions if state == "ineffective"}
    changed = True
    while changed:
        changed = False
        for action_id in tuple(unresolved):
            if successors.get(action_id, set()) & resolved_ids:
                resolved_ids.add(action_id)
                unresolved.remove(action_id)
                changed = True
    if unresolved or any(state not in {"verified", "ineffective"} for _, state, _ in actions):
        raise HTTPException(409, "All CAPA actions must be independently verified; ineffective actions require a verified follow-up chain")


def _check_capa_approval(*, status_value: str, proposed_by: int, owner_id: int, actor_id: int) -> None:
    if status_value != "proposed":
        raise HTTPException(409, "Only proposed CAPA actions can be reviewed")
    if actor_id in {proposed_by, owner_id}:
        raise HTTPException(403, "CAPA proposer and action owner cannot approve their own action")


def _check_capa_implementation(*, status_value: str, owner_id: int, actor_id: int) -> None:
    if status_value != "approved":
        raise HTTPException(409, "CAPA action must be approved before implementation")
    if actor_id != owner_id:
        raise HTTPException(403, "Only the assigned CAPA action owner may submit implementation evidence")


def _check_capa_verification(*, status_value: str, proposed_by: int, owner_id: int, implemented_by: int, actor_id: int) -> None:
    if status_value != "implemented":
        raise HTTPException(409, "CAPA action must be implemented before verification")
    if actor_id in {proposed_by, owner_id, implemented_by}:
        raise HTTPException(403, "CAPA verification must be independent of proposal, ownership, and implementation")


async def _latest_nonconformity_reopened_at(db: AsyncSession, nonconformity_id: int) -> datetime | None:
    return await db.scalar(
        select(NonconformityEvent.created_at).where(
            NonconformityEvent.nonconformity_id == nonconformity_id,
            NonconformityEvent.event_type == "reopened",
        ).order_by(NonconformityEvent.created_at.desc(), NonconformityEvent.id.desc()).limit(1)
    )


def _validate_nonconformity_effectiveness_evidence(
    rows: list[NonconformityEvidence],
    *,
    after: datetime | None = None,
) -> list[dict[str, Any]]:
    """Require immutable effectiveness attachments created after the latest NC reopen, when applicable."""
    evidence = [
        row for row in rows
        if row.evidence_type == "effectiveness"
        and row.sha256
        and len(row.sha256) == 64
        and all(character in "0123456789abcdef" for character in row.sha256.lower())
        and (
            after is None
            or (
                row.uploaded_at is not None
                and _normalize_capa_datetime(row.uploaded_at) > _normalize_capa_datetime(after)
            )
        )
    ]
    if not evidence:
        raise HTTPException(
            409,
            "At least one uploaded immutable effectiveness evidence attachment with a valid SHA-256 digest is required",
        )
    return [
        {
            "evidence_id": row.id,
            "filename": row.original_filename,
            "sha256": row.sha256.lower(),
            "size_bytes": row.size_bytes,
            "uploaded_by": row.uploaded_by,
            "uploaded_at": row.uploaded_at.isoformat() if row.uploaded_at else None,
        }
        for row in sorted(evidence, key=lambda value: value.id)
    ]


async def _ensure_nonconformity_calibration_impact_clear(db: AsyncSession, item: Nonconformity) -> tuple[int | None, int | None, list[dict[str, Any]]]:
    task_id = item.task_id
    study_id = None
    if task_id is None and item.report_id is not None:
        report = await db.get(Report, item.report_id)
        if report is not None:
            task_id = report.task_id
    evidence = []
    if task_id is not None:
        evidence = await _ensure_external_task_calibration_impact_clear(db, task_id)
    elif item.laboratory_reliability_observation_id is not None:
        observation = await db.get(LaboratoryReliabilityObservation, item.laboratory_reliability_observation_id)
        if observation is None:
            raise HTTPException(409, "The linked laboratory reliability observation is no longer available")
        study = await db.get(LaboratoryReliabilityStudy, observation.study_id)
        if study is None:
            raise HTTPException(409, "The linked laboratory reliability study is no longer available")
        study_id = study.id
        evidence = await _ensure_reliability_calibration_impact_clear(
            db, study, block_pending_equipment_wide=True,
        )
    return task_id, study_id, evidence


def _validate_capa_evidence_type(*, link_type: str, evidence_type: str) -> None:
    """Prevent evidence with an unrelated purpose from satisfying a CAPA evidence gate."""
    expected_types = {
        "root_cause": {"root_cause"},
        "implementation": {"corrective_action"},
        "effectiveness": {"effectiveness"},
        "other": {"other"},
    }
    if evidence_type not in expected_types.get(link_type, set()):
        raise HTTPException(
            422,
            f"CAPA {link_type} links require evidence classified as {', '.join(sorted(expected_types.get(link_type, set())))}",
        )


def _validate_capa_implementation_evidence_links(links: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Require uploaded, immutable implementation evidence before independent CAPA verification."""
    implementation = [link for link in links if link.get("link_type") == "implementation"]
    if not implementation:
        raise HTTPException(
            409,
            "At least one immutable nonconformity evidence attachment must be linked as implementation evidence before CAPA verification",
        )
    invalid = [
        link for link in implementation
        if not link.get("evidence_id")
        or link.get("evidence_type") != "corrective_action"
        or not isinstance(link.get("sha256"), str)
        or len(link["sha256"]) != 64
        or any(character not in "0123456789abcdef" for character in link["sha256"].lower())
    ]
    if invalid:
        raise HTTPException(409, "CAPA implementation evidence is missing a valid immutable evidence identifier or SHA-256 digest")
    return implementation


def _validate_capa_effectiveness_evidence_links(links: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Require a real, immutable NC evidence attachment linked for effectiveness."""
    effectiveness = [link for link in links if link.get("link_type") == "effectiveness"]
    if not effectiveness:
        raise HTTPException(
            409,
            "At least one immutable nonconformity evidence attachment must be linked as effectiveness evidence before CAPA verification",
        )
    invalid = [
        link for link in effectiveness
        if not link.get("evidence_id")
        or link.get("evidence_type") != "effectiveness"
        or not isinstance(link.get("sha256"), str)
        or len(link["sha256"]) != 64
        or any(character not in "0123456789abcdef" for character in link["sha256"].lower())
    ]
    if invalid:
        raise HTTPException(409, "CAPA effectiveness evidence is missing its immutable evidence identifier or valid SHA-256 digest")
    return effectiveness


@router.post("/nonconformities/{nc_id}/capa-actions", response_model=CAPAActionView, status_code=201)
async def create_capa_action(nc_id: int, payload: CAPAActionCreate, actor: Annotated[User, Depends(require_permission("nonconformities.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    _validate_capa_action_due_at(payload.due_at)
    nc = await db.scalar(_locked_nonconformity_query(nc_id))
    if nc is None:
        raise HTTPException(404, "Nonconformity not found")
    if nc.status == "closed":
        raise HTTPException(409, "Closed nonconformities cannot receive new CAPA actions")
    if payload.owner_id == actor.id:
        raise HTTPException(422, "CAPA proposer cannot assign the action to themselves")
    if payload.supersedes_action_id is not None:
        previous = await db.scalar(_locked_capa_action_query(payload.supersedes_action_id))
        if previous is None or previous.nonconformity_id != nc.id or previous.status != "ineffective":
            raise HTTPException(422, "A follow-up action must reference an ineffective action from the same nonconformity")
    owner = await db.get(User, payload.owner_id, with_for_update=True)
    if owner is None or not owner.is_active:
        raise HTTPException(422, "CAPA action owner must be an active laboratory user")
    item = CAPAAction(nonconformity_id=nc.id, **payload.model_dump(), proposed_by=actor.id)
    db.add(item)
    await db.flush()
    _append_nonconformity_event(db, nonconformity_id=nc.id, event_type="capa_action_proposed", actor_id=actor.id, details={"action_id": item.id, "action_type": item.action_type, "description": item.description, "owner_id": item.owner_id, "due_at": item.due_at.isoformat(), "supersedes_action_id": item.supersedes_action_id})
    await write_audit(db, actor_user_id=actor.id, action="capa_action.create", entity_type="capa_action", entity_id=str(item.id), details={"nonconformity_id": nc.id, "action_type": item.action_type, "owner_id": item.owner_id, "supersedes_action_id": item.supersedes_action_id})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/nonconformities/{nc_id}/capa-actions", response_model=list[CAPAActionView])
async def list_capa_actions(nc_id: int, _: Annotated[User, Depends(require_permission("nonconformities.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if await db.get(Nonconformity, nc_id) is None:
        raise HTTPException(404, "Nonconformity not found")
    return list((await db.scalars(select(CAPAAction).where(CAPAAction.nonconformity_id == nc_id).order_by(CAPAAction.proposed_at, CAPAAction.id))).all())


@router.post("/capa-actions/{action_id}/review", response_model=CAPAActionView)
async def review_capa_action(action_id: int, payload: CAPAActionApproval, actor: Annotated[User, Depends(require_permission("nonconformities.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    candidate = await db.get(CAPAAction, action_id)
    if candidate is None:
        raise HTTPException(404, "CAPA action not found")
    nc = await db.scalar(_locked_nonconformity_query(candidate.nonconformity_id))
    if nc is None or nc.status == "closed":
        raise HTTPException(409, "CAPA actions cannot be reviewed after their nonconformity is closed")
    item = await db.scalar(_locked_capa_action_query(action_id))
    if item is None or item.nonconformity_id != nc.id:
        raise HTTPException(409, "CAPA action relationship changed during review")
    await _validate_capa_action_owner_active(db, item.owner_id)
    _check_capa_approval(status_value=item.status, proposed_by=item.proposed_by, owner_id=item.owner_id, actor_id=actor.id)
    item.status = payload.decision
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    item.approval_notes = payload.notes
    _append_nonconformity_event(db, nonconformity_id=item.nonconformity_id, event_type="capa_action_reviewed", actor_id=actor.id, details={"action_id": item.id, "decision": payload.decision, "notes": payload.notes})
    await write_audit(db, actor_user_id=actor.id, action="capa_action.review", entity_type="capa_action", entity_id=str(item.id), details={"decision": payload.decision, "notes": payload.notes})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/capa-actions/{action_id}/implementation", response_model=CAPAActionView)
async def implement_capa_action(action_id: int, payload: CAPAActionImplementation, actor: Annotated[User, Depends(require_permission("nonconformities.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    candidate = await db.get(CAPAAction, action_id)
    if candidate is None:
        raise HTTPException(404, "CAPA action not found")
    nc = await db.scalar(_locked_nonconformity_query(candidate.nonconformity_id))
    if nc is None or nc.status == "closed":
        raise HTTPException(409, "CAPA actions cannot be implemented after their nonconformity is closed")
    item = await db.scalar(_locked_capa_action_query(action_id))
    if item is None or item.nonconformity_id != nc.id:
        raise HTTPException(409, "CAPA action relationship changed during implementation")
    await _validate_capa_action_owner_active(db, item.owner_id)
    _check_capa_implementation(status_value=item.status, owner_id=item.owner_id, actor_id=actor.id)
    item.status = "implemented"
    item.implementation_summary = payload.summary
    item.implementation_evidence = payload.evidence_reference
    item.implemented_by = actor.id
    item.implemented_at = datetime.now(timezone.utc)
    _append_nonconformity_event(db, nonconformity_id=item.nonconformity_id, event_type="capa_action_implemented", actor_id=actor.id, details={"action_id": item.id, "summary": payload.summary, "evidence_reference": payload.evidence_reference})
    await write_audit(db, actor_user_id=actor.id, action="capa_action.implement", entity_type="capa_action", entity_id=str(item.id), details={"evidence_reference": payload.evidence_reference})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/capa-actions/{action_id}/verification", response_model=CAPAActionView)
async def verify_capa_action(action_id: int, payload: CAPAActionVerification, actor: Annotated[User, Depends(require_permission("nonconformities.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    candidate = await db.get(CAPAAction, action_id)
    if candidate is None:
        raise HTTPException(404, "CAPA action not found")
    nc = await db.scalar(_locked_nonconformity_query(candidate.nonconformity_id))
    if nc is None or nc.status == "closed":
        raise HTTPException(409, "CAPA actions cannot be verified after their nonconformity is closed")
    item = await db.scalar(_locked_capa_action_query(action_id))
    if item is None or item.nonconformity_id != nc.id:
        raise HTTPException(409, "CAPA action relationship changed during verification")
    _check_capa_verification(status_value=item.status, proposed_by=item.proposed_by, owner_id=item.owner_id, implemented_by=item.implemented_by or -1, actor_id=actor.id)
    evidence_rows = (await db.execute(
        select(CAPAEvidenceLink, NonconformityEvidence)
        .join(NonconformityEvidence, NonconformityEvidence.id == CAPAEvidenceLink.evidence_id)
        .where(CAPAEvidenceLink.action_id == item.id)
        .order_by(CAPAEvidenceLink.linked_at, CAPAEvidenceLink.id)
    )).all()
    linked_evidence = [
        {
            "link_id": link.id, "evidence_id": evidence.id,
            "link_type": link.link_type, "sha256": evidence.sha256,
            "filename": evidence.original_filename,
            "evidence_type": evidence.evidence_type,
        }
        for link, evidence in evidence_rows
    ]
    implementation_evidence = _validate_capa_implementation_evidence_links(linked_evidence)
    effectiveness_evidence = _validate_capa_effectiveness_evidence_links(linked_evidence)
    # A CAPA linked to a task/report affected by calibration cannot be verified
    # while the calibration-impact disposition remains pending or adverse.
    calibration_task_id, calibration_study_id, calibration_impact_evidence = await _ensure_nonconformity_calibration_impact_clear(
        db, nc
    )
    item.status = "verified" if payload.outcome == "effective" else "ineffective"
    item.verification_outcome = payload.outcome
    item.verification_evidence = payload.evidence_reference
    item.verification_notes = payload.notes
    item.verified_by = actor.id
    item.verified_at = datetime.now(timezone.utc)
    _append_nonconformity_event(
        db, nonconformity_id=item.nonconformity_id,
        event_type="capa_action_verified", actor_id=actor.id,
        details={
            "action_id": item.id, "outcome": payload.outcome,
            "evidence_reference": payload.evidence_reference, "notes": payload.notes,
            "calibration_task_id": calibration_task_id,
            "calibration_study_id": calibration_study_id,
            "calibration_impact_assessments": calibration_impact_evidence,
            "implementation_evidence": implementation_evidence,
            "effectiveness_evidence": effectiveness_evidence,
        },
    )
    verification_audit = _capa_verification_audit_details(item, nc.id)
    verification_audit["calibration_task_id"] = calibration_task_id
    verification_audit["calibration_study_id"] = calibration_study_id
    verification_audit["calibration_impact_assessments"] = calibration_impact_evidence
    verification_audit["implementation_evidence"] = implementation_evidence
    verification_audit["effectiveness_evidence"] = effectiveness_evidence
    await write_audit(
        db, actor_user_id=actor.id, action="capa_action.verify",
        entity_type="capa_action", entity_id=str(item.id),
        details=verification_audit,
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/system-validations", response_model=ValidationView, status_code=201)
async def create_validation(payload: ValidationCreate, actor: Annotated[User, Depends(require_permission("system_validation.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if payload.outcome != "planned" and not (payload.evidence_reference or "").strip():
        raise HTTPException(422, "Executed validation requires a traceable evidence reference")
    item = SystemValidationRecord(**payload.model_dump(), performed_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="system_validation.create",
        entity_type="system_validation", entity_id=str(item.id),
        details={
            "validation_code": item.validation_code,
            "system_version": item.system_version,
            "scope": item.scope,
            "outcome": item.outcome,
            "evidence_reference": item.evidence_reference,
        },
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/system-validations", response_model=list[ValidationView])
async def list_validations(_: Annotated[User, Depends(require_permission("system_validation.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return await _load_complete_quality_rows(db, select(SystemValidationRecord).order_by(SystemValidationRecord.performed_at.desc(), SystemValidationRecord.id.desc()))


@router.get("/system-validations/paged")
async def list_validations_paged(
    _: Annotated[User, Depends(require_permission("system_validation.read"))],
    db: Annotated[AsyncSession, Depends(get_db)], limit: int = 100, offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
    query = select(SystemValidationRecord).order_by(SystemValidationRecord.performed_at.desc(), SystemValidationRecord.id.desc())
    return await _load_quality_page(db, query, limit=limit, offset=offset)


@router.post("/system-validations/{record_id}/approve", response_model=ValidationView)
async def approve_validation(record_id: int, actor: Annotated[User, Depends(require_permission("system_validation.approve"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.get(SystemValidationRecord, record_id, with_for_update=True)
    if item is None:
        raise HTTPException(404, "Validation record not found")
    _validate_system_validation_approval(item, actor.id)
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    await write_audit(
        db, actor_user_id=actor.id, action="system_validation.approve",
        entity_type="system_validation", entity_id=str(item.id),
        details={
            "validation_code": item.validation_code,
            "system_version": item.system_version,
            "scope": item.scope,
            "outcome": item.outcome,
            "evidence_reference": item.evidence_reference,
            "performed_by": item.performed_by,
            "approved_by": actor.id,
            "approved_at": item.approved_at.isoformat(),
        },
    )
    await db.commit()
    await db.refresh(item)
    return item


def _audit_log_filtered_query(
    entity_type: str | None = None,
    entity_id: str | None = None,
    action: str | None = None,
    actor_user_id: int | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
):
    query = select(AuditLog)
    if entity_type:
        query = query.where(AuditLog.entity_type == entity_type)
    if entity_id:
        query = query.where(AuditLog.entity_id == entity_id)
    if action:
        query = query.where(AuditLog.action == action)
    if actor_user_id is not None:
        query = query.where(AuditLog.actor_user_id == actor_user_id)
    if since:
        query = query.where(AuditLog.created_at >= since)
    if until:
        query = query.where(AuditLog.created_at <= until)
    return query


@router.get("/audit-logs", response_model=list[AuditView])
async def list_audit_logs(
    _: Annotated[User, Depends(require_permission("audit.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    entity_type: str | None = None,
    entity_id: str | None = None,
    action: str | None = None,
    actor_user_id: int | None = Query(default=None, ge=1),
    since: datetime | None = None,
    until: datetime | None = None,
    before_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=100, ge=1, le=500),
):
    if since and until and since > until:
        raise HTTPException(422, "Audit log start time must not be later than end time")
    query = _audit_log_filtered_query(entity_type, entity_id, action, actor_user_id, since, until)
    if before_id is not None:
        query = query.where(AuditLog.id < before_id)
    query = query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit)
    return list((await db.scalars(query)).all())


@router.get("/audit-logs/paged")
async def list_audit_logs_paged(
    _: Annotated[User, Depends(require_permission("audit.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    entity_type: str | None = None,
    entity_id: str | None = None,
    action: str | None = None,
    actor_user_id: int | None = Query(default=None, ge=1),
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    if since and until and since > until:
        raise HTTPException(422, "Audit log start time must not be later than end time")
    filtered = _audit_log_filtered_query(entity_type, entity_id, action, actor_user_id, since, until)
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    query = filtered.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).offset(offset).limit(limit)
    items = list((await db.scalars(query)).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


_ALLOWED_NC_EVIDENCE = {
    ".pdf": ("application/pdf", b"%PDF-"),
    ".png": ("image/png", bytes.fromhex("89504e470d0a1a0a")),
    ".jpg": ("image/jpeg", bytes.fromhex("ffd8ff")),
    ".jpeg": ("image/jpeg", bytes.fromhex("ffd8ff")),
    ".xlsx": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", b"PK"),
    ".xls": ("application/vnd.ms-excel", bytes.fromhex("d0cf11e0a1b11ae1")),
    ".csv": ("text/csv", None),
    ".txt": ("text/plain", None),
}


def _safe_nc_evidence_name(filename: str | None) -> str:
    name = Path((filename or "evidence").replace("\\", "/")).name.replace(chr(13), "").replace(chr(10), "").strip()
    if not name or len(name) > 255 or name in {".", ".."}:
        raise HTTPException(422, "Invalid evidence filename")
    return name


@router.post("/nonconformities/{nc_id}/evidence", status_code=201)
async def upload_nonconformity_evidence(
    nc_id: int,
    upload: UploadFile = File(...),
    evidence_type: str = Form(default="investigation"),
    description: str | None = Form(default=None),
    actor: User = Depends(require_permission("nonconformities.manage")),
    db: AsyncSession = Depends(get_db),
):
    nc = await db.scalar(_locked_nonconformity_query(nc_id))
    if nc is None:
        raise HTTPException(404, "Nonconformity not found")
    if nc.status == "closed":
        raise HTTPException(409, "Closed nonconformities are immutable")
    if evidence_type not in {"investigation", "containment", "root_cause", "corrective_action", "effectiveness", "other"}:
        raise HTTPException(422, "Unsupported evidence type")
    filename = _safe_nc_evidence_name(upload.filename)
    expected = _ALLOWED_NC_EVIDENCE.get(Path(filename).suffix.lower())
    if expected is None:
        raise HTTPException(415, "Only PDF, PNG, JPEG, XLS, XLSX, CSV and TXT evidence files are accepted")
    media_type, signature = expected
    if upload.content_type and upload.content_type.lower() not in {media_type, "application/octet-stream"}:
        raise HTTPException(415, "File extension and declared media type do not match")
    root = Path(settings.attachment_storage_root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    storage_key = uuid.uuid4().hex
    temporary, destination = root / (storage_key + ".part"), root / storage_key
    digest, size, prefix = hashlib.sha256(), 0, b""
    try:
        with temporary.open("xb") as output:
            while True:
                chunk = await upload.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > settings.attachment_max_bytes:
                    raise HTTPException(413, "Evidence exceeds the configured size limit")
                if len(prefix) < 16:
                    prefix += chunk[:16 - len(prefix)]
                digest.update(chunk)
                output.write(chunk)
        suffix = Path(filename).suffix.lower()
        if size == 0:
            raise HTTPException(415, "Empty evidence files are not accepted")
        if signature is not None and not prefix.startswith(signature):
            raise HTTPException(415, "File content does not match its extension")
        if suffix in {".csv", ".txt"}:
            try:
                prefix.decode("utf-8-sig")
                content_sample = temporary.read_bytes()[:65536]
                if b"\x00" in content_sample:
                    raise ValueError("binary")
            except UnicodeDecodeError as exc:
                raise HTTPException(415, "CSV/TXT evidence must be UTF-8 text") from exc
            except ValueError as exc:
                raise HTTPException(415, "CSV/TXT evidence must be text, not binary") from exc
        os.replace(temporary, destination)
        item = NonconformityEvidence(
            nonconformity_id=nc.id, original_filename=filename, media_type=media_type,
            size_bytes=size, sha256=digest.hexdigest(), storage_key=storage_key,
            evidence_type=evidence_type, description=(description or "").strip() or None,
            uploaded_by=actor.id,
        )
        db.add(item)
        await db.flush()
        event = NonconformityEvent(
            nonconformity_id=nc.id, event_type="evidence_uploaded", actor_id=actor.id,
            details={"evidence_id": item.id, "filename": filename, "sha256": item.sha256, "size_bytes": size, "evidence_type": evidence_type},
        )
        db.add(event)
        await db.flush()
        linked = await db.execute(
            update(NonconformityEvidence)
            .where(
                NonconformityEvidence.id == item.id,
                NonconformityEvidence.event_id.is_(None),
            )
            .values(event_id=event.id)
        )
        if linked.rowcount != 1:
            raise HTTPException(409, "The uploaded evidence could not be linked to its immutable timeline event")
        await write_audit(db, actor_user_id=actor.id, action="nonconformity.evidence.upload",
            entity_type="nonconformity_evidence", entity_id=str(item.id),
            details={"nonconformity_id": nc.id, "sha256": item.sha256, "size_bytes": size})
        await db.commit()
        await db.refresh(item)
        return item
    except Exception:
        await db.rollback()
        if destination.exists():
            destination.unlink()
        raise
    finally:
        if temporary.exists():
            temporary.unlink()
        await upload.close()


@router.get("/nonconformities/{nc_id}/evidence")
async def list_nonconformity_evidence(
    nc_id: int,
    _: Annotated[User, Depends(require_permission("nonconformities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(Nonconformity, nc_id) is None:
        raise HTTPException(404, "Nonconformity not found")
    return list((await db.scalars(
        select(NonconformityEvidence).where(NonconformityEvidence.nonconformity_id == nc_id)
        .order_by(NonconformityEvidence.uploaded_at, NonconformityEvidence.id)
    )).all())


@router.get("/nonconformities/{nc_id}/evidence/paged")
async def list_nonconformity_evidence_paged(
    nc_id: int,
    _: Annotated[User, Depends(require_permission("nonconformities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    if await db.get(Nonconformity, nc_id) is None:
        raise HTTPException(404, "Nonconformity not found")
    filtered = select(NonconformityEvidence).where(NonconformityEvidence.nonconformity_id == nc_id)
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    items = list((await db.scalars(
        filtered.order_by(NonconformityEvidence.uploaded_at.asc(), NonconformityEvidence.id.asc())
        .offset(offset).limit(limit)
    )).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


@router.get("/nonconformities/{nc_id}/evidence/{evidence_id}/download")
async def download_nonconformity_evidence(
    nc_id: int,
    evidence_id: int,
    actor: Annotated[User, Depends(require_permission("nonconformities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(NonconformityEvidence, evidence_id)
    if item is None or item.nonconformity_id != nc_id:
        raise HTTPException(404, "Nonconformity evidence not found")
    root = Path(settings.attachment_storage_root).resolve()
    path = (root / item.storage_key).resolve()
    if path.parent != root or not path.is_file():
        raise HTTPException(404, "Evidence content is unavailable")
    if hashlib.sha256(path.read_bytes()).hexdigest() != item.sha256:
        raise HTTPException(409, "Evidence integrity check failed")
    await write_audit(
        db, actor_user_id=actor.id, action="nonconformity.evidence.download",
        entity_type="nonconformity_evidence", entity_id=str(item.id),
        details={"nonconformity_id": nc_id, "filename": item.original_filename,
                 "media_type": item.media_type, "size_bytes": item.size_bytes,
                 "sha256": item.sha256, "evidence_type": item.evidence_type},
    )
    await db.commit()
    return FileResponse(path, media_type=item.media_type, filename=item.original_filename,
        content_disposition_type="attachment",
        headers={"X-Content-SHA256": item.sha256, "X-Content-Type-Options": "nosniff"})


@router.post("/capa-actions/{action_id}/evidence", response_model=CAPAEvidenceLinkView, status_code=201)
async def link_capa_evidence(
    action_id: int,
    payload: CAPAEvidenceLinkCreate,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(CAPAAction, action_id)
    if candidate is None:
        raise HTTPException(404, "CAPA action not found")
    nc = await db.scalar(_locked_nonconformity_query(candidate.nonconformity_id))
    if nc is None or nc.status == "closed":
        raise HTTPException(409, "Closed nonconformities cannot receive additional CAPA evidence")
    action = await db.scalar(_locked_capa_action_query(action_id))
    if action is None or action.nonconformity_id != nc.id:
        raise HTTPException(409, "CAPA action relationship changed during evidence linking")
    if action.status not in {"approved", "implemented"}:
        raise HTTPException(409, "Evidence can only be linked to an approved or implemented CAPA action")
    evidence = await db.scalar(_locked_nonconformity_evidence_query(payload.evidence_id))
    if evidence is None:
        raise HTTPException(404, "Nonconformity evidence not found")
    _validate_capa_evidence_scope(action_nonconformity_id=action.nonconformity_id, evidence_nonconformity_id=evidence.nonconformity_id)
    _validate_capa_evidence_type(link_type=payload.link_type, evidence_type=evidence.evidence_type)
    duplicate = await db.scalar(select(CAPAEvidenceLink).where(
        CAPAEvidenceLink.action_id == action.id,
        CAPAEvidenceLink.evidence_id == evidence.id,
    ))
    if duplicate is not None:
        raise HTTPException(409, "This evidence is already linked to the CAPA action")
    link = CAPAEvidenceLink(
        action_id=action.id, evidence_id=evidence.id, link_type=payload.link_type,
        note=payload.note, linked_by=actor.id,
    )
    db.add(link)
    await db.flush()
    _append_nonconformity_event(db, nonconformity_id=action.nonconformity_id,
        event_type="capa_evidence_linked", actor_id=actor.id,
        details={"action_id": action.id, "evidence_id": evidence.id,
                 "filename": evidence.original_filename, "sha256": evidence.sha256,
                 "link_type": payload.link_type, "note": payload.note})
    await write_audit(db, actor_user_id=actor.id, action="capa_action.evidence_link",
        entity_type="capa_evidence_link", entity_id=str(link.id),
        details={"action_id": action.id, "evidence_id": evidence.id, "sha256": evidence.sha256})
    await db.commit()
    result = {**{key: getattr(link, key) for key in ("id", "action_id", "evidence_id", "link_type", "note", "linked_by", "linked_at")},
              "original_filename": evidence.original_filename, "media_type": evidence.media_type,
              "size_bytes": evidence.size_bytes, "sha256": evidence.sha256, "evidence_type": evidence.evidence_type}
    return result


@router.get("/capa-actions/{action_id}/evidence", response_model=list[CAPAEvidenceLinkView])
async def list_capa_evidence(
    action_id: int,
    _: Annotated[User, Depends(require_permission("nonconformities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(CAPAAction, action_id) is None:
        raise HTTPException(404, "CAPA action not found")
    rows = (await db.execute(
        select(CAPAEvidenceLink, NonconformityEvidence)
        .join(NonconformityEvidence, NonconformityEvidence.id == CAPAEvidenceLink.evidence_id)
        .where(CAPAEvidenceLink.action_id == action_id)
        .order_by(CAPAEvidenceLink.linked_at, CAPAEvidenceLink.id)
    )).all()
    return [
        {**{key: getattr(link, key) for key in ("id", "action_id", "evidence_id", "link_type", "note", "linked_by", "linked_at")},
         "original_filename": evidence.original_filename, "media_type": evidence.media_type,
         "size_bytes": evidence.size_bytes, "sha256": evidence.sha256, "evidence_type": evidence.evidence_type}
        for link, evidence in rows
    ]




@router.post("/capa-actions/{action_id}/failure-analysis-links", status_code=201)
async def link_accepted_failure_analysis_to_capa(
    action_id: int,
    payload: FailureAnalysisCapaLinkCreate,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(CAPAAction, action_id)
    if candidate is None:
        raise HTTPException(404, "CAPA action not found")
    nc = await db.scalar(_locked_nonconformity_query(candidate.nonconformity_id))
    if nc is None or nc.status == "closed":
        raise HTTPException(409, "Closed nonconformities cannot receive failure-analysis links")
    action = await db.scalar(_locked_capa_action_query(action_id))
    if action is None or action.nonconformity_id != nc.id:
        raise HTTPException(409, "CAPA action relationship changed during failure-analysis linking")
    analysis = await db.get(NonconformityEvent, payload.source_event_id)
    if analysis is None or analysis.nonconformity_id != action.nonconformity_id or analysis.event_type != "structured_failure_analysis_submitted":
        raise HTTPException(404, "Structured failure analysis record not found for this CAPA nonconformity")
    latest = await db.scalar(select(NonconformityEvent).where(
        NonconformityEvent.nonconformity_id == action.nonconformity_id,
        NonconformityEvent.event_type == "structured_failure_analysis_submitted",
    ).order_by(NonconformityEvent.created_at.desc(), NonconformityEvent.id.desc()).limit(1))
    reviews = list((await db.scalars(select(NonconformityEvent).where(
        NonconformityEvent.nonconformity_id == action.nonconformity_id,
        NonconformityEvent.event_type == "structured_failure_analysis_reviewed",
    ).order_by(NonconformityEvent.created_at, NonconformityEvent.id))).all())
    review_decision = next(((row.details or {}).get("decision") for row in reviews
        if (row.details or {}).get("source_event_id") == analysis.id), None)
    _validate_failure_analysis_capa_link(
        action_nonconformity_id=action.nonconformity_id,
        analysis_nonconformity_id=analysis.nonconformity_id,
        action_status=action.status,
        latest_analysis=latest is not None and latest.id == analysis.id,
        review_decision=review_decision,
    )
    duplicate = any((row.details or {}).get("action_id") == action.id
        and (row.details or {}).get("source_event_id") == analysis.id
        for row in (await db.scalars(select(NonconformityEvent).where(
            NonconformityEvent.nonconformity_id == action.nonconformity_id,
            NonconformityEvent.event_type == "capa_failure_analysis_linked",
        ))).all())
    if duplicate:
        raise HTTPException(409, "This failure analysis is already linked to the CAPA action")
    details = {"action_id": action.id, "source_event_id": analysis.id,
        "analysis_method": (analysis.details or {}).get("analysis_method"),
        "failure_mode": (analysis.details or {}).get("failure_mode"),
        "conclusion": (analysis.details or {}).get("conclusion"), "note": payload.note}
    _append_nonconformity_event(db, nonconformity_id=action.nonconformity_id,
        event_type="capa_failure_analysis_linked", actor_id=actor.id, details=details)
    await write_audit(db, actor_user_id=actor.id, action="capa_action.failure_analysis_link",
        entity_type="capa_action", entity_id=str(action.id), details=details)
    await db.commit()
    return {"nonconformity_id": action.nonconformity_id, "event_type": "capa_failure_analysis_linked", "actor_id": actor.id, **details}


@router.post("/capa-reminders/sweep", response_model=dict)
async def generate_capa_reminders(
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Generate deduplicated in-app reminders; invoke periodically from a scheduler."""
    now = datetime.now(timezone.utc)
    today = now.date()
    actions = list((await db.scalars(select(CAPAAction).where(
        CAPAAction.status.in_(("approved", "implemented"))
    ).order_by(CAPAAction.due_at, CAPAAction.id).with_for_update())).all())
    created = 0
    for action in actions:
        due = _normalize_capa_datetime(action.due_at)
        reminder_type = _classify_capa_reminder(due_at=due, now=now)
        if reminder_type == "overdue":
            message = f"CAPA #{action.id} 已逾期，请责任人尽快更新处理进展"
            recipients = {action.owner_id, action.proposed_by}
        elif reminder_type == "overdue_escalated":
            message = f"CAPA #{action.id} 已逾期至少3天，已升级通知质量负责人，请立即评估风险并处理"
            recipients = {action.owner_id, action.proposed_by}
            quality_managers = list((await db.scalars(
                select(User).join(User.roles).where(
                    User.is_active.is_(True), Role.key == "quality_manager"
                )
            )).all())
            recipients.update(user.id for user in quality_managers)
        elif reminder_type == "due_today":
            message = f"CAPA #{action.id} 今日到期，请按期完成并提交证据"
            recipients = {action.owner_id, action.proposed_by}
        elif reminder_type == "due_soon":
            message = f"CAPA #{action.id} 将于 {due.date().isoformat()} 到期，请提前安排"
            recipients = {action.owner_id, action.proposed_by}
        else:
            continue
        for recipient_id in recipients:
            exists = await db.scalar(select(CAPAReminder.id).where(
                CAPAReminder.action_id == action.id,
                CAPAReminder.recipient_id == recipient_id,
                CAPAReminder.reminder_type == reminder_type,
                CAPAReminder.due_at_snapshot == due,
            ).limit(1))
            if exists is not None:
                continue
            db.add(CAPAReminder(
                action_id=action.id, recipient_id=recipient_id,
                reminder_type=reminder_type, due_at_snapshot=due, message=message,
            ))
            created += 1
    if created:
        await db.flush()
        await write_audit(db, actor_user_id=actor.id, action="capa_reminder.sweep",
            entity_type="capa_reminder_batch", entity_id=None,
            details={"created": created, "evaluated_actions": len(actions), "run_at": now.isoformat()})
    await db.commit()
    return {"created": created, "evaluated_actions": len(actions), "run_at": now}


@router.get("/capa-reminders/mine", response_model=list[CAPAReminderView])
async def list_my_capa_reminders(
    actor: Annotated[User, Depends(require_permission("nonconformities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    unread_only: bool = False,
):
    query = select(CAPAReminder).where(CAPAReminder.recipient_id == actor.id)
    if unread_only:
        query = query.where(CAPAReminder.read_at.is_(None))
    return await _load_complete_quality_rows(db, query.order_by(CAPAReminder.created_at.desc(), CAPAReminder.id.desc()))


@router.get("/capa-reminders/mine/paged")
async def list_my_capa_reminders_paged(
    actor: Annotated[User, Depends(require_permission("nonconformities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)], unread_only: bool = False,
    limit: int = 100, offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
    query = select(CAPAReminder).where(CAPAReminder.recipient_id == actor.id)
    if unread_only:
        query = query.where(CAPAReminder.read_at.is_(None))
    query = query.order_by(CAPAReminder.created_at.desc(), CAPAReminder.id.desc())
    return await _load_quality_page(db, query, limit=limit, offset=offset)


@router.post("/capa-reminders/{reminder_id}/read", response_model=CAPAReminderView)
async def mark_capa_reminder_read(
    reminder_id: int,
    actor: Annotated[User, Depends(require_permission("nonconformities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    reminder = await db.scalar(select(CAPAReminder).where(
        CAPAReminder.id == reminder_id,
        CAPAReminder.recipient_id == actor.id,
    ).with_for_update())
    if reminder is None:
        raise HTTPException(404, "CAPA reminder not found")
    if reminder.read_at is None:
        reminder.read_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(reminder)
    return reminder


@router.get("/capa-actions/escalation-queue")
async def list_capa_escalation_queue(
    actor: Annotated[User, Depends(require_permission("nonconformities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    _require_quality_manager(actor)
    cutoff = datetime.now(timezone.utc) - timedelta(days=3)
    actions = list((await db.scalars(select(CAPAAction).where(
        CAPAAction.status.in_(("approved", "implemented")), CAPAAction.due_at <= cutoff
    ).order_by(CAPAAction.due_at, CAPAAction.id))).all())
    result = []
    events = list((await db.scalars(select(NonconformityEvent).where(
        NonconformityEvent.event_type == "capa_escalation_reviewed"
    ))).all())
    reviewed_ids = {event.details.get("action_id") for event in events if event.details.get("review_status") == "reviewed"}
    for action in actions:
        if action.id not in reviewed_ids:
            result.append({"action_id": action.id, "nonconformity_id": action.nonconformity_id,
                "description": action.description, "owner_id": action.owner_id,
                "due_at": action.due_at, "days_overdue": (datetime.now(timezone.utc) - _normalize_capa_datetime(action.due_at)).days,
                "status": action.status})
    return result


@router.post("/capa-actions/{action_id}/escalation-review", status_code=201)
async def review_capa_escalation(
    action_id: int,
    payload: CAPAEscalationReviewCreate,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    _require_quality_manager(actor)
    candidate = await db.get(CAPAAction, action_id)
    if candidate is None:
        raise HTTPException(404, "CAPA action not found")
    nc = await db.scalar(_locked_nonconformity_query(candidate.nonconformity_id))
    if nc is None or nc.status == "closed":
        raise HTTPException(409, "Closed nonconformities cannot receive CAPA escalation reviews")
    action = await db.scalar(_locked_capa_action_query(action_id))
    if action is None or action.nonconformity_id != nc.id:
        raise HTTPException(409, "CAPA action relationship changed during escalation review")
    if action.status not in {"approved", "implemented"}:
        raise HTTPException(409, "Only active CAPA actions can receive escalation review")
    _validate_capa_escalation_target_resolution_at(payload.target_resolution_at)
    cutoff = datetime.now(timezone.utc) - timedelta(days=3)
    if _normalize_capa_datetime(action.due_at) > cutoff:
        raise HTTPException(409, "CAPA has not yet reached the 3-day escalation threshold")
    existing_reviews = list((await db.scalars(select(NonconformityEvent).where(
        NonconformityEvent.nonconformity_id == action.nonconformity_id,
        NonconformityEvent.event_type == "capa_escalation_reviewed",
    ).order_by(NonconformityEvent.created_at, NonconformityEvent.id).with_for_update())).all())
    if any((row.details or {}).get("action_id") == action.id for row in existing_reviews):
        raise HTTPException(409, "This CAPA escalation has already been reviewed; submit a follow-up through the NC timeline")
    details = {"action_id": action.id, "review_status": "reviewed", "risk_level": payload.risk_level,
        "assessment": payload.assessment, "action_plan": payload.action_plan,
        "target_resolution_at": payload.target_resolution_at.isoformat() if payload.target_resolution_at else None}
    _append_nonconformity_event(db, nonconformity_id=action.nonconformity_id,
        event_type="capa_escalation_reviewed", actor_id=actor.id, details=details)
    await write_audit(db, actor_user_id=actor.id, action="capa.escalation_review",
        entity_type="capa_action", entity_id=str(action.id), details=details)
    await db.commit()
    return {"action_id": action.id, "nonconformity_id": action.nonconformity_id,
        "reviewed_by": actor.id, "reviewed_at": datetime.now(timezone.utc), **details}


@router.get("/capa-actions/overdue", response_model=list[CAPAActionView])
async def list_overdue_capa_actions(
    _: Annotated[User, Depends(require_permission("nonconformities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Return approved/implemented CAPA actions past their currently approved due date."""
    now = datetime.now(timezone.utc)
    return list((await db.scalars(
        select(CAPAAction).where(
            CAPAAction.due_at < now,
            CAPAAction.status.in_(("approved", "implemented")),
        ).order_by(CAPAAction.due_at, CAPAAction.id)
    )).all())


@router.get("/capa-due-date-extensions/pending", response_model=list[CAPADueDateExtensionView])
async def list_pending_capa_due_date_extensions(
    _: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    return list((await db.scalars(select(CAPADueDateExtension)
        .where(CAPADueDateExtension.status == "pending")
        .order_by(CAPADueDateExtension.requested_at, CAPADueDateExtension.id))).all())


@router.post("/capa-actions/{action_id}/due-date-extensions", response_model=CAPADueDateExtensionView, status_code=201)
async def request_capa_due_date_extension(
    action_id: int,
    payload: CAPADueDateExtensionCreate,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(CAPAAction, action_id)
    if candidate is None:
        raise HTTPException(404, "CAPA action not found")
    nc = await db.scalar(_locked_nonconformity_query(candidate.nonconformity_id))
    if nc is None or nc.status == "closed":
        raise HTTPException(409, "Closed nonconformities cannot receive CAPA due-date extensions")
    item = await db.scalar(_locked_capa_action_query(action_id))
    if item is None or item.nonconformity_id != nc.id:
        raise HTTPException(409, "CAPA action relationship changed during extension request")
    now = datetime.now(timezone.utc)
    current_due, requested_due = _validate_capa_due_date_extension(
        status_value=item.status, current_due_at=item.due_at,
        requested_due_at=payload.requested_due_at, now=now,
    )
    pending = await db.scalar(select(CAPADueDateExtension.id).where(
        CAPADueDateExtension.action_id == item.id, CAPADueDateExtension.status == "pending"
    ).limit(1))
    if pending:
        raise HTTPException(409, "A due-date extension is already awaiting review")
    extension = CAPADueDateExtension(
        action_id=item.id, previous_due_at=current_due, requested_due_at=requested_due,
        reason=payload.reason, evidence_reference=payload.evidence_reference,
        requested_by=actor.id,
    )
    db.add(extension)
    await db.flush()
    _append_nonconformity_event(db, nonconformity_id=item.nonconformity_id,
        event_type="capa_due_date_extension_requested", actor_id=actor.id,
        details={"action_id": item.id, "extension_id": extension.id,
                 "previous_due_at": current_due.isoformat(),
                 "requested_due_at": requested_due.isoformat(),
                 "reason": payload.reason, "evidence_reference": payload.evidence_reference})
    await write_audit(db, actor_user_id=actor.id, action="capa_due_date_extension.request",
        entity_type="capa_due_date_extension", entity_id=str(extension.id),
        details={"action_id": item.id, "requested_due_at": requested_due.isoformat()})
    await db.commit()
    await db.refresh(extension)
    return extension


@router.get("/capa-actions/{action_id}/due-date-extensions", response_model=list[CAPADueDateExtensionView])
async def list_capa_due_date_extensions(
    action_id: int,
    _: Annotated[User, Depends(require_permission("nonconformities.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(CAPAAction, action_id) is None:
        raise HTTPException(404, "CAPA action not found")
    return list((await db.scalars(select(CAPADueDateExtension)
        .where(CAPADueDateExtension.action_id == action_id)
        .order_by(CAPADueDateExtension.requested_at, CAPADueDateExtension.id))).all())


@router.post("/capa-due-date-extensions/{extension_id}/review", response_model=CAPADueDateExtensionView)
async def review_capa_due_date_extension(
    extension_id: int,
    payload: CAPADueDateExtensionReview,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(CAPADueDateExtension, extension_id)
    if candidate is None:
        raise HTTPException(404, "CAPA due-date extension not found")
    action_candidate = await db.get(CAPAAction, candidate.action_id)
    if action_candidate is None:
        raise HTTPException(409, "The extension's CAPA action no longer exists")
    nc = await db.scalar(_locked_nonconformity_query(action_candidate.nonconformity_id))
    if nc is None or nc.status == "closed":
        raise HTTPException(409, "Closed nonconformities cannot receive CAPA due-date extension reviews")
    extension = await db.scalar(select(CAPADueDateExtension)
        .where(CAPADueDateExtension.id == extension_id).with_for_update())
    if extension is None or extension.action_id != action_candidate.id:
        raise HTTPException(409, "CAPA extension relationship changed during review")
    if extension.status != "pending":
        raise HTTPException(409, "Only pending extension requests may be reviewed")
    action = await db.scalar(_locked_capa_action_query(extension.action_id))
    if action is None or action.nonconformity_id != nc.id or action.status not in {"approved", "implemented"}:
        raise HTTPException(409, "CAPA action is no longer active")
    _check_capa_extension_reviewer(
        requested_by=extension.requested_by, action_owner_id=action.owner_id,
        action_proposed_by=action.proposed_by, actor_id=actor.id,
    )
    current_due = _normalize_capa_datetime(action.due_at)
    previous_due = _normalize_capa_datetime(extension.previous_due_at)
    if current_due != previous_due:
        raise HTTPException(409, "CAPA due date changed after this request; submit a new request")
    extension.status = payload.decision
    extension.reviewed_by = actor.id
    extension.reviewed_at = datetime.now(timezone.utc)
    extension.review_notes = payload.notes
    if payload.decision == "approved":
        action.due_at = extension.requested_due_at
    _append_nonconformity_event(db, nonconformity_id=action.nonconformity_id,
        event_type="capa_due_date_extension_reviewed", actor_id=actor.id,
        details={"action_id": action.id, "extension_id": extension.id,
                 "decision": payload.decision, "previous_due_at": extension.previous_due_at.isoformat(),
                 "effective_due_at": extension.requested_due_at.isoformat() if payload.decision == "approved" else current_due.isoformat(),
                 "notes": payload.notes})
    await write_audit(db, actor_user_id=actor.id, action="capa_due_date_extension.review",
        entity_type="capa_due_date_extension", entity_id=str(extension.id),
        details={"action_id": action.id, "decision": payload.decision})
    await db.commit()
    await db.refresh(extension)
    return extension
