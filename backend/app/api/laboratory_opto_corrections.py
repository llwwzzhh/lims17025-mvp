"""Controlled correction workflow for published optocoupler laboratory results."""
from datetime import datetime, timezone
import hashlib
import hmac
import json
import math
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.laboratory_complaints import LaboratoryComplaint
from app.models.optocoupler import (
    LaboratoryOptocouplerDataCorrection, LaboratoryOptocouplerReport,
    LaboratoryOptocouplerReportDelivery, LaboratoryOptocouplerTestRecord,
)

router = APIRouter(prefix="/api/laboratory/optocoupler-tests/corrections", tags=["optocoupler result corrections"])

async def _load_complete_correction_rows(db: AsyncSession, query, batch_size: int = 500):
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)



class CorrectionCreate(BaseModel):
    @field_validator("report_id", "complaint_id", "test_record_id", mode="before")
    @classmethod
    def reject_boolean_linked_ids(cls, value):
        if isinstance(value, bool):
            raise ValueError("Correction linked identifiers must be integers, not booleans")
        return value

    report_id: int = Field(gt=0)
    complaint_id: int = Field(gt=0)
    test_record_id: int = Field(gt=0)
    corrected_measured_value: float
    reason: str = Field(min_length=5, max_length=2000)
    evidence_reference: str = Field(min_length=3, max_length=1000)

    @field_validator("corrected_measured_value", mode="before")
    @classmethod
    def reject_boolean_value(cls, value):
        if isinstance(value, bool):
            raise ValueError("Corrected measurement must be numeric, not a boolean")
        return value

    @field_validator("corrected_measured_value")
    @classmethod
    def finite_value(cls, value: float) -> float:
        if not math.isfinite(value):
            raise ValueError("Corrected measurement must be finite")
        return value

    @field_validator("evidence_reference")
    @classmethod
    def trim_evidence(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A traceable source evidence reference is required")
        return value

    @field_validator("reason")
    @classmethod
    def trim_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A correction reason is required")
        return value


class CorrectionReview(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    notes: str = Field(min_length=3, max_length=2000)

    @field_validator("notes")
    @classmethod
    def trim_notes(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Review notes are required")
        return value





def correction_audit_details(*, report_id: int, complaint_id: int, test_record_id: int,
                             previous_values: dict, corrected_values: dict,
                             reason: str, evidence_reference: str,
                             decision: str | None = None, review_notes: str | None = None) -> dict:
    """Keep the complete before/after values and decision rationale in the audit trail."""
    details = {
        "report_id": report_id,
        "complaint_id": complaint_id,
        "test_record_id": test_record_id,
        "previous_values": previous_values,
        "corrected_values": corrected_values,
        "reason": reason,
        "evidence_reference": evidence_reference,
    }
    if decision is not None:
        details["decision"] = decision
    if review_notes is not None:
        details["review_notes"] = review_notes
    return details


def check_correction_complaint_status(status: str) -> None:
    if status not in {"response_approved", "response_sent", "closed"}:
        raise HTTPException(409, "Complaint investigation and independent response review must remain completed")


def check_correction_review(*, status: str, requested_by: int, complaint_created_by: int,
                            assigned_to: int | None, response_reviewed_by: int | None,
                            report_created_by: int, report_technical_reviewer_id: int,
                            report_approver_id: int, actor_id: int) -> None:
    if status != "pending":
        raise HTTPException(409, "Only pending correction requests can be reviewed")
    involved_actors = {
        requested_by, complaint_created_by, assigned_to, response_reviewed_by,
        report_created_by, report_technical_reviewer_id, report_approver_id,
    }
    if actor_id in involved_actors:
        raise HTTPException(403, "Correction reviewer must be independent of the requester, complaint team and original report author, technical reviewer and approver")


def check_report_snapshot_integrity(content: dict) -> str:
    stored = content.get("snapshot_sha256")
    payload = {key: value for key, value in content.items() if key != "snapshot_sha256"}
    try:
        canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise HTTPException(409, "The report snapshot cannot be canonically verified") from exc
    actual = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    if not isinstance(stored, str) or not hmac.compare_digest(stored, actual):
        raise HTTPException(409, "The approved report snapshot failed integrity verification")
    return actual


def check_correction_snapshot_observation(content: dict, record_id: int) -> tuple[int | None, dict]:
    """Validate nested snapshot structures before traversing untrusted JSON fields."""
    if not isinstance(content, dict):
        raise HTTPException(409, "The report snapshot structure is invalid")
    customer = content.get("customer")
    if customer is not None and not isinstance(customer, dict):
        raise HTTPException(409, "The report customer snapshot structure is invalid")
    customer_id = customer.get("id") if isinstance(customer, dict) else None
    observations = content.get("observations")
    if not isinstance(observations, list):
        raise HTTPException(409, "The report observation snapshot structure is invalid")
    seen: set[int] = set()
    matched = None
    for row in observations:
        if not isinstance(row, dict):
            raise HTTPException(409, "The report observation snapshot contains an invalid row")
        row_id = row.get("record_id")
        if isinstance(row_id, bool) or not isinstance(row_id, int) or row_id <= 0 or row_id in seen:
            raise HTTPException(409, "The report observation snapshot contains an invalid or duplicate record identifier")
        seen.add(row_id)
        if row_id == record_id:
            matched = row
    return customer_id, matched


def check_correction_snapshot_values(*, previous_values: dict, corrected_values: dict, snapshot_row: dict) -> None:
    original = {"measured_value": snapshot_row.get("measured_value"), "verdict": snapshot_row.get("verdict")}
    if previous_values != original:
        raise HTTPException(409, "The correction request no longer matches the immutable original report observation")
    corrected_value = corrected_values.get("measured_value")
    if isinstance(corrected_value, bool) or not isinstance(corrected_value, (int, float)) or not math.isfinite(corrected_value):
        raise HTTPException(409, "The proposed corrected measurement is not a finite numeric value")
    original_value = original.get("measured_value")
    if isinstance(original_value, bool) or not isinstance(original_value, (int, float)) or not math.isfinite(original_value):
        raise HTTPException(409, "The original report measurement is not a valid finite numeric value")
    if corrected_value == original_value:
        raise HTTPException(422, "A correction must change the original measured value; no-op corrections are not permitted")


def check_correction_source_consistency(*, complaint_report_id: int | None, complaint_sample_id: int | None,
                                        complaint_customer_id: int, report_id: int, report_sample_id: int,
                                        report_customer_id: int | None, record_sample_id: int,
                                        record_in_snapshot: bool) -> None:
    if (
        complaint_report_id != report_id
        or complaint_sample_id != report_sample_id
        or (report_customer_id is not None and complaint_customer_id != report_customer_id)
    ):
        raise HTTPException(422, "Complaint must refer to this report, customer and sample")
    if record_sample_id != report_sample_id:
        raise HTTPException(422, "Correction record must belong to the report sample")
    if not record_in_snapshot:
        raise HTTPException(422, "The original test record is not part of this report snapshot")


def _locked_report_delivery_query(report_id: int):
    """Select a deterministic delivery row while serializing correction checks."""
    return (
        select(LaboratoryOptocouplerReportDelivery.id)
        .where(LaboratoryOptocouplerReportDelivery.report_id == report_id)
        .order_by(LaboratoryOptocouplerReportDelivery.id)
        .with_for_update()
        .limit(1)
    )

@router.post("", status_code=201)
async def request_result_correction(
    payload: CorrectionCreate,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    # Match complaint closure and correction review: complaint before report.
    complaint = await db.scalar(select(LaboratoryComplaint).where(
        LaboratoryComplaint.id == payload.complaint_id
    ).with_for_update())
    report = await db.scalar(select(LaboratoryOptocouplerReport).where(
        LaboratoryOptocouplerReport.id == payload.report_id
    ).with_for_update())
    record = await db.scalar(select(LaboratoryOptocouplerTestRecord).where(
        LaboratoryOptocouplerTestRecord.id == payload.test_record_id
    ).with_for_update())
    if report is None or complaint is None or record is None:
        raise HTTPException(404, "Report, complaint or original test record not found")
    if report.status != "approved":
        raise HTTPException(409, "Corrections can only be requested for a currently approved report")
    check_report_snapshot_integrity(report.content or {})
    report_customer_id, snapshot = check_correction_snapshot_observation(report.content or {}, record.id)
    check_correction_source_consistency(
        complaint_report_id=complaint.laboratory_report_id, complaint_sample_id=complaint.sample_id,
        complaint_customer_id=complaint.customer_id, report_id=report.id, report_sample_id=report.sample_id,
        report_customer_id=report_customer_id, record_sample_id=record.sample_id,
        record_in_snapshot=snapshot is not None,
    )
    check_correction_complaint_status(complaint.status)
    delivered = await db.scalar(_locked_report_delivery_query(report.id))
    if delivered is None:
        raise HTTPException(409, "The report must have documented customer delivery")
    existing = await db.scalar(select(LaboratoryOptocouplerDataCorrection.id).where(
        LaboratoryOptocouplerDataCorrection.report_id == report.id,
        LaboratoryOptocouplerDataCorrection.test_record_id == record.id,
    ))
    if existing is not None:
        raise HTTPException(409, "A correction request already exists for this report observation")
    check_correction_snapshot_values(
        previous_values={"measured_value": snapshot.get("measured_value"), "verdict": snapshot.get("verdict")},
        corrected_values={"measured_value": payload.corrected_measured_value}, snapshot_row=snapshot,
    )
    item = LaboratoryOptocouplerDataCorrection(
        report_id=report.id, complaint_id=complaint.id, test_record_id=record.id,
        previous_values={"measured_value": snapshot.get("measured_value"), "verdict": snapshot.get("verdict")},
        corrected_values={"measured_value": payload.corrected_measured_value},
        reason=payload.reason, evidence_reference=payload.evidence_reference,
        requested_by=actor.id, status="pending",
    )
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_result_correction.request",
        entity_type="laboratory_optocoupler_data_correction", entity_id=str(item.id),
        details=correction_audit_details(report_id=report.id, complaint_id=complaint.id, test_record_id=record.id, previous_values=item.previous_values, corrected_values=item.corrected_values, reason=payload.reason, evidence_reference=payload.evidence_reference))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("")
async def list_result_corrections(
    _: Annotated[User, Depends(require_permission("laboratory.complaints.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    report_id: int | None = None,
):
    query = select(LaboratoryOptocouplerDataCorrection).order_by(
        LaboratoryOptocouplerDataCorrection.requested_at.desc(),
        LaboratoryOptocouplerDataCorrection.id.desc(),
    )
    if report_id is not None:
        query = query.where(LaboratoryOptocouplerDataCorrection.report_id == report_id)
    return await _load_complete_correction_rows(db, query)


@router.post("/{correction_id}/review")
async def review_result_correction(
    correction_id: int,
    payload: CorrectionReview,
    actor: Annotated[User, Depends(require_permission("laboratory.complaints.review"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(LaboratoryOptocouplerDataCorrection).where(
        LaboratoryOptocouplerDataCorrection.id == correction_id
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Correction request not found")
    complaint = await db.scalar(select(LaboratoryComplaint).where(
        LaboratoryComplaint.id == item.complaint_id
    ).with_for_update())
    if complaint is None:
        raise HTTPException(404, "Linked complaint not found")
    check_correction_complaint_status(complaint.status)
    report = await db.scalar(select(LaboratoryOptocouplerReport).where(
        LaboratoryOptocouplerReport.id == item.report_id
    ).with_for_update())
    record = await db.scalar(select(LaboratoryOptocouplerTestRecord).where(
        LaboratoryOptocouplerTestRecord.id == item.test_record_id
    ).with_for_update())
    if report is None or record is None or report.status != "approved":
        raise HTTPException(409, "The source report and original measurement must remain available and approved")
    check_correction_review(
        status=item.status, requested_by=item.requested_by,
        complaint_created_by=complaint.created_by, assigned_to=complaint.assigned_to,
        response_reviewed_by=complaint.response_reviewed_by,
        report_created_by=report.created_by,
        report_technical_reviewer_id=report.technical_reviewed_by,
        report_approver_id=report.approved_by, actor_id=actor.id,
    )
    delivery_id = await db.scalar(_locked_report_delivery_query(report.id))
    if delivery_id is None:
        raise HTTPException(409, "The approved report must retain documented customer delivery during correction review")
    check_report_snapshot_integrity(report.content or {})
    report_customer_id, current_snapshot = check_correction_snapshot_observation(report.content or {}, record.id)
    check_correction_source_consistency(
        complaint_report_id=complaint.laboratory_report_id, complaint_sample_id=complaint.sample_id,
        complaint_customer_id=complaint.customer_id, report_id=report.id, report_sample_id=report.sample_id,
        report_customer_id=report_customer_id,
        record_sample_id=record.sample_id,
        record_in_snapshot=current_snapshot is not None,
    )
    if current_snapshot is None:
        raise HTTPException(409, "The original test record is no longer present in the report snapshot")
    check_correction_snapshot_values(
        previous_values=item.previous_values, corrected_values=item.corrected_values,
        snapshot_row=current_snapshot,
    )
    item.status = payload.decision
    item.reviewed_by = actor.id
    item.reviewed_at = datetime.now(timezone.utc)
    item.review_notes = payload.notes
    await write_audit(db, actor_user_id=actor.id, action=f"laboratory.optocoupler_result_correction.{payload.decision}",
        entity_type="laboratory_optocoupler_data_correction", entity_id=str(item.id),
        details=correction_audit_details(report_id=item.report_id, complaint_id=item.complaint_id, test_record_id=item.test_record_id, previous_values=item.previous_values, corrected_values=item.corrected_values, reason=item.reason, evidence_reference=item.evidence_reference, decision=payload.decision, review_notes=payload.notes))
    await db.commit()
    await db.refresh(item)
    return item
