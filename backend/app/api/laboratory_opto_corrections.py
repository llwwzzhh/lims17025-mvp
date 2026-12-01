"""Controlled correction workflow for published optocoupler laboratory results."""
from datetime import datetime, timezone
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


class CorrectionCreate(BaseModel):
    report_id: int = Field(gt=0)
    complaint_id: int = Field(gt=0)
    test_record_id: int = Field(gt=0)
    corrected_measured_value: float
    reason: str = Field(min_length=5, max_length=2000)
    evidence_reference: str = Field(min_length=3, max_length=1000)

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




def check_correction_review(*, status: str, requested_by: int, complaint_created_by: int,
                            assigned_to: int | None, response_reviewed_by: int | None,
                            actor_id: int) -> None:
    if status != "pending":
        raise HTTPException(409, "Only pending correction requests can be reviewed")
    if actor_id in {requested_by, complaint_created_by, assigned_to, response_reviewed_by}:
        raise HTTPException(403, "Correction reviewer must be independent of requester, complaint registrar, investigator and response reviewer")


@router.post("", status_code=201)
async def request_result_correction(
    payload: CorrectionCreate,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    report = await db.get(LaboratoryOptocouplerReport, payload.report_id)
    complaint = await db.get(LaboratoryComplaint, payload.complaint_id)
    record = await db.get(LaboratoryOptocouplerTestRecord, payload.test_record_id)
    if report is None or complaint is None or record is None:
        raise HTTPException(404, "Report, complaint or original test record not found")
    if report.status != "approved":
        raise HTTPException(409, "Corrections can only be requested for a currently approved report")
    if complaint.laboratory_report_id != report.id or complaint.sample_id != report.sample_id:
        raise HTTPException(422, "Complaint must refer to this report and its sample")
    if complaint.status not in {"response_approved", "response_sent", "closed"}:
        raise HTTPException(409, "Complaint investigation and independent response review must be completed first")
    delivered = await db.scalar(select(LaboratoryOptocouplerReportDelivery.id).where(
        LaboratoryOptocouplerReportDelivery.report_id == report.id
    ).limit(1))
    if delivered is None:
        raise HTTPException(409, "The report must have documented customer delivery")
    if record.sample_id != report.sample_id:
        raise HTTPException(422, "Correction record must belong to the report sample")
    snapshot_rows = (report.content or {}).get("observations", [])
    snapshot = next((row for row in snapshot_rows if row.get("record_id") == record.id), None)
    if snapshot is None:
        raise HTTPException(422, "The original test record is not part of this report snapshot")
    existing = await db.scalar(select(LaboratoryOptocouplerDataCorrection.id).where(
        LaboratoryOptocouplerDataCorrection.report_id == report.id,
        LaboratoryOptocouplerDataCorrection.test_record_id == record.id,
    ))
    if existing is not None:
        raise HTTPException(409, "A correction request already exists for this report observation")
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
        details={"report_id": report.id, "complaint_id": complaint.id, "test_record_id": record.id, "reason": payload.reason, "evidence_reference": payload.evidence_reference})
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
    ).limit(1000)
    if report_id is not None:
        query = query.where(LaboratoryOptocouplerDataCorrection.report_id == report_id)
    return list((await db.scalars(query)).all())


@router.post("/{correction_id}/review")
async def review_result_correction(
    correction_id: int,
    payload: CorrectionReview,
    actor: Annotated[User, Depends(require_permission("laboratory.complaints.review"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(LaboratoryOptocouplerDataCorrection, correction_id)
    if item is None:
        raise HTTPException(404, "Correction request not found")
    complaint = await db.get(LaboratoryComplaint, item.complaint_id)
    if complaint is None:
        raise HTTPException(404, "Linked complaint not found")
    check_correction_review(
        status=item.status, requested_by=item.requested_by,
        complaint_created_by=complaint.created_by, assigned_to=complaint.assigned_to,
        response_reviewed_by=complaint.response_reviewed_by, actor_id=actor.id,
    )
    report = await db.get(LaboratoryOptocouplerReport, item.report_id)
    record = await db.get(LaboratoryOptocouplerTestRecord, item.test_record_id)
    if report is None or record is None or report.status != "approved":
        raise HTTPException(409, "The source report and original measurement must remain available and approved")
    item.status = payload.decision
    item.reviewed_by = actor.id
    item.reviewed_at = datetime.now(timezone.utc)
    item.review_notes = payload.notes
    await write_audit(db, actor_user_id=actor.id, action=f"laboratory.optocoupler_result_correction.{payload.decision}",
        entity_type="laboratory_optocoupler_data_correction", entity_id=str(item.id),
        details={"report_id": item.report_id, "test_record_id": item.test_record_id, "evidence_reference": item.evidence_reference, "notes": payload.notes})
    await db.commit()
    await db.refresh(item)
    return item
