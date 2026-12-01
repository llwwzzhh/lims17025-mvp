"""Versioned report workflow for customer-submitted optocoupler samples."""
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import Contract, Customer, Equipment, Sample, ControlledDocument
from app.models.identity import User
from app.models.optocoupler import LaboratoryOptocouplerReport, LaboratoryOptocouplerTestRecord
from app.models.semiconductor import ICProduct

router = APIRouter(prefix="/api/laboratory/optocoupler-tests/reports", tags=["independent laboratory optocoupler reports"])


class ReportCreate(BaseModel):
    report_code: str = Field(min_length=3, max_length=80)
    sample_id: int = Field(gt=0)

    @field_validator("report_code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        value = value.strip().upper()
        if not value:
            raise ValueError("Report code cannot be blank")
        return value


class ReviewDecision(BaseModel):
    decision: str
    notes: str = Field(min_length=3, max_length=2000)

    @field_validator("notes")
    @classmethod
    def meaningful_notes(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Review notes cannot be blank")
        return value


class RevisionCreate(BaseModel):
    reason: str = Field(min_length=3, max_length=2000)

    @field_validator("reason")
    @classmethod
    def meaningful_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A revision reason is required")
        return value


def check_technical_review(*, status: str, created_by: int, actor_id: int) -> None:
    if status != "draft":
        raise HTTPException(409, "Only draft reports can enter technical review")
    if created_by == actor_id:
        raise HTTPException(403, "The report author cannot technically review their own report")


def check_approval(*, status: str, created_by: int, technical_reviewer_id: int | None, actor_id: int) -> None:
    if status != "technically_reviewed":
        raise HTTPException(409, "Only technically reviewed reports can be approved")
    if actor_id in {created_by, technical_reviewer_id}:
        raise HTTPException(403, "The report author and technical reviewer cannot approve this report")


def check_revision(*, status: str, reason: str) -> None:
    if status != "approved":
        raise HTTPException(409, "Only approved reports can be revised")
    if not reason.strip():
        raise HTTPException(422, "A revision reason is required")


async def _report_or_404(db: AsyncSession, report_id: int) -> LaboratoryOptocouplerReport:
    item = await db.get(LaboratoryOptocouplerReport, report_id)
    if item is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    return item


@router.post("", status_code=201)
async def create_report(
    payload: ReportCreate,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> LaboratoryOptocouplerReport:
    sample = await db.get(Sample, payload.sample_id)
    if sample is None:
        raise HTTPException(404, "Customer laboratory sample not found")
    contract = await db.get(Contract, sample.contract_id)
    customer = await db.get(Customer, sample.customer_id)
    if contract is None or customer is None or contract.customer_id != customer.id or contract.review_status != "accepted":
        raise HTTPException(409, "An accepted customer contract is required before report preparation")

    records = list((await db.scalars(
        select(LaboratoryOptocouplerTestRecord)
        .where(LaboratoryOptocouplerTestRecord.sample_id == sample.id)
        .order_by(LaboratoryOptocouplerTestRecord.measured_at, LaboratoryOptocouplerTestRecord.id)
    )).all())
    if not records:
        raise HTTPException(409, "At least one original test record is required before report preparation")
    product_ids = {row.product_id for row in records}
    revisions = {row.specification_revision for row in records}
    if len(product_ids) != 1 or len(revisions) != 1:
        raise HTTPException(409, "A report can only contain records for one product and one specification revision")
    product = await db.get(ICProduct, records[0].product_id)
    if product is None:
        raise HTTPException(409, "The product referenced by test records no longer exists")
    if await db.scalar(select(LaboratoryOptocouplerReport.id).where(
        LaboratoryOptocouplerReport.report_code == payload.report_code,
        LaboratoryOptocouplerReport.version == 1,
    )) is not None:
        raise HTTPException(409, "Report code already exists; use a new report code")

    observations = []
    for row in records:
        method = await db.get(ControlledDocument, row.method_document_id)
        equipment = await db.get(Equipment, row.equipment_id)
        observations.append({
            "record_id": row.id,
            "unit_identifier": row.unit_identifier,
            "parameter_code": row.parameter_code,
            "measured_value": row.measured_value,
            "unit": row.unit,
            "lower_limit": row.lower_limit,
            "upper_limit": row.upper_limit,
            "verdict": row.verdict,
            "test_conditions": row.test_conditions,
            "equipment_id": row.equipment_id,
            "equipment_code": equipment.equipment_code if equipment else None,
            "method_document_id": row.method_document_id,
            "method_code": method.document_code if method else None,
            "method_title": method.title if method else None,
            "method_version": row.method_version,
            "specification_revision": row.specification_revision,
            "recorded_by": row.recorded_by,
            "measured_at": row.measured_at.isoformat() if row.measured_at else None,
        })

    content: dict[str, Any] = {
        "report_type": "customer_submitted_optocoupler_test",
        "customer": {"id": customer.id, "code": customer.customer_code, "name": customer.name},
        "contract": {"id": contract.id, "code": contract.contract_code, "scope": contract.scope},
        "sample": {
            "id": sample.id, "code": sample.sample_code, "model": sample.model,
            "manufacturer": sample.manufacturer, "lot_number": sample.lot_number,
            "serial_number": sample.serial_number, "quantity": sample.quantity,
            "condition_on_receipt": sample.condition_on_receipt,
        },
        "product": {"id": product.id, "code": product.product_code, "name": product.product_name},
        "specification_revision": records[0].specification_revision,
        "observation_count": len(observations),
        "pass_count": sum(row["verdict"] == "pass" for row in observations),
        "fail_count": sum(row["verdict"] == "fail" for row in observations),
        "observations": observations,
        "disclaimer": "Results apply only to the customer-submitted sample and tested units described in this report; they do not automatically establish conformity of an entire production lot.",
    }
    item = LaboratoryOptocouplerReport(
        report_code=payload.report_code, version=1, sample_id=sample.id,
        product_id=product.id, specification_revision=records[0].specification_revision,
        status="draft", content=content, created_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_report.create", entity_type="laboratory_optocoupler_report", entity_id=str(item.id), details={"report_code": item.report_code, "sample_id": sample.id, "version": 1})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("")
async def list_reports(
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    sample_id: int | None = None,
):
    query = select(LaboratoryOptocouplerReport).order_by(
        LaboratoryOptocouplerReport.created_at.desc(), LaboratoryOptocouplerReport.id.desc()
    ).limit(1000)
    if sample_id is not None:
        query = query.where(LaboratoryOptocouplerReport.sample_id == sample_id)
    return list((await db.scalars(query)).all())


@router.post("/{report_id}/submit-technical-review")
async def submit_technical_review(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await _report_or_404(db, report_id)
    if item.created_by != actor.id:
        raise HTTPException(403, "Only the report author can submit this draft for technical review")
    if item.status != "draft":
        raise HTTPException(409, "Only draft reports can be submitted for technical review")
    item.status = "technical_review"
    await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_report.submit_review", entity_type="laboratory_optocoupler_report", entity_id=str(item.id), details={"report_code": item.report_code, "version": item.version})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/{report_id}/technical-review")
async def technically_review_report(
    report_id: int,
    payload: ReviewDecision,
    actor: Annotated[User, Depends(require_permission("reports.review"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await _report_or_404(db, report_id)
    if item.status != "technical_review":
        raise HTTPException(409, "Report is not awaiting technical review")
    if item.created_by == actor.id:
        raise HTTPException(403, "The report author cannot technically review their own report")
    if payload.decision not in {"accepted", "rejected"}:
        raise HTTPException(422, "Technical review decision must be accepted or rejected")
    if payload.decision == "rejected":
        item.status = "draft"
        item.revision_reason = payload.notes
    else:
        item.status = "technically_reviewed"
        item.technical_reviewed_by = actor.id
        item.technical_reviewed_at = datetime.now(timezone.utc)
        item.revision_reason = payload.notes
    await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_report.technical_review", entity_type="laboratory_optocoupler_report", entity_id=str(item.id), details={"decision": payload.decision, "notes": payload.notes})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/{report_id}/approve")
async def approve_report(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await _report_or_404(db, report_id)
    if item.status != "technically_reviewed":
        raise HTTPException(409, "Only technically reviewed reports can be approved")
    if actor.id in {item.created_by, item.technical_reviewed_by}:
        raise HTTPException(403, "The report author and technical reviewer cannot approve this report")
    item.status = "approved"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_report.approve", entity_type="laboratory_optocoupler_report", entity_id=str(item.id), details={"report_code": item.report_code, "version": item.version})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/{report_id}/revisions", status_code=201)
async def create_report_revision(
    report_id: int,
    payload: RevisionCreate,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    original = await _report_or_404(db, report_id)
    if original.status != "approved":
        raise HTTPException(409, "Only an approved report can be revised")
    latest = await db.scalar(select(LaboratoryOptocouplerReport).where(
        LaboratoryOptocouplerReport.report_code == original.report_code
    ).order_by(LaboratoryOptocouplerReport.version.desc()).limit(1))
    if latest is None or latest.id != original.id:
        raise HTTPException(409, "A newer report revision already exists")
    item = LaboratoryOptocouplerReport(
        report_code=original.report_code, version=original.version + 1,
        sample_id=original.sample_id, product_id=original.product_id,
        specification_revision=original.specification_revision,
        status="draft", content=original.content, revision_reason=payload.reason,
        supersedes_report_id=original.id, created_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_report.revision.create", entity_type="laboratory_optocoupler_report", entity_id=str(item.id), details={"report_code": item.report_code, "version": item.version, "supersedes_report_id": original.id, "reason": payload.reason})
    await db.commit()
    await db.refresh(item)
    return item
