"""ISO/IEC 17025 internal audit and management review endpoints."""
from datetime import datetime, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.quality_management import InternalAudit, ManagementReview
from app.models.audit_finding_links import AuditFindingNonconformityLink
from app.schemas_quality_management import AuditCreate, AuditComplete, AuditView, ManagementReviewCreate, ManagementReviewView

router = APIRouter(prefix="/api/quality-management", tags=["ISO/IEC 17025 quality management"])


def _internal_audit_approval_audit_details(item: InternalAudit) -> dict:
    return {
        "audit_code": item.audit_code,
        "title": item.title,
        "scope": item.scope,
        "criteria": item.criteria,
        "audit_type": item.audit_type,
        "planned_start": item.planned_start.isoformat() if item.planned_start else None,
        "planned_end": item.planned_end.isoformat() if item.planned_end else None,
        "lead_auditor_id": item.lead_auditor_id,
        "auditor_ids": list(item.auditor_ids or []),
        "created_by": item.created_by,
        "completed_at": item.completed_at.isoformat() if item.completed_at else None,
        "findings": list(item.findings or []),
        "conclusion": item.conclusion,
        "approved_by": item.approved_by,
        "approved_at": item.approved_at.isoformat() if item.approved_at else None,
    }


def _management_review_approval_audit_details(item: ManagementReview) -> dict:
    return {
        "review_code": item.review_code,
        "review_date": item.review_date.isoformat() if item.review_date else None,
        "period_start": item.period_start.isoformat() if item.period_start else None,
        "period_end": item.period_end.isoformat() if item.period_end else None,
        "participants": list(item.participants or []),
        "prepared_by": item.prepared_by,
        "inputs": dict(item.inputs or {}),
        "outputs": dict(item.outputs or {}),
        "action_items": list(item.action_items or []),
        "conclusion": item.conclusion,
        "approved_by": item.approved_by,
        "approved_at": item.approved_at.isoformat() if item.approved_at else None,
    }


async def _validate_management_review_action_owners(
    db: AsyncSession, action_items: list[dict], *, status_code: int = 422
) -> None:
    """Ensure every assigned management-review action owner is still active."""
    for uid in {entry["owner_id"] for entry in action_items}:
        person = await db.get(User, uid, with_for_update=True)
        if person is None or not person.is_active:
            raise HTTPException(status_code, f"Management review action owner {uid} is not an active user")


async def _validate_management_review_participants_active(
    db: AsyncSession, participant_ids: list[int], *, status_code: int = 422
) -> None:
    """Require every management-review participant to remain an active user."""
    for uid in set(participant_ids):
        person = await db.get(User, uid, with_for_update=True)
        if person is None or not person.is_active:
            raise HTTPException(status_code, f"Management review participant {uid} is not an active user")


async def _validate_internal_audit_team_is_active(db: AsyncSession, lead_auditor_id: int, auditor_ids: list[int]) -> None:
    """Revalidate the assigned audit team at completion and approval."""
    for uid in set(auditor_ids + [lead_auditor_id]):
        person = await db.get(User, uid, with_for_update=True)
        if person is None or not person.is_active:
            raise HTTPException(409, f"Assigned auditor {uid} is no longer an active user")


def _validate_audit_findings_have_nc_links(findings: list[dict], linked_finding_codes: set[str]) -> None:
    """Require every classified audit NC to enter the controlled NC/CAPA workflow before approval."""
    required_codes = {
        str(finding.get("finding_code", ""))
        for finding in (findings or [])
        if finding.get("classification") in {"minor_nc", "major_nc"}
    }
    missing = sorted(required_codes - linked_finding_codes)
    if missing:
        raise HTTPException(409, f"Internal audit cannot be approved until NC findings are converted and linked: {missing}")



@router.post("/internal-audits", response_model=AuditView, status_code=201)
async def create_internal_audit(payload: AuditCreate, actor: Annotated[User, Depends(require_permission("laboratory.audit.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if actor.id in payload.auditor_ids or actor.id == payload.lead_auditor_id:
        raise HTTPException(422, "Audit planner cannot be listed as an auditor or lead auditor")
    for uid in set(payload.auditor_ids + [payload.lead_auditor_id]):
        person = await db.get(User, uid)
        if person is None or not person.is_active:
            raise HTTPException(422, f"Auditor {uid} is not an active user")
    item = InternalAudit(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="quality.internal_audit.create", entity_type="internal_audit", entity_id=str(item.id), details={"audit_code": item.audit_code, "scope": item.scope})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/internal-audits", response_model=list[AuditView])
async def list_internal_audits(_: Annotated[User, Depends(require_permission("laboratory.audit.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(InternalAudit).order_by(InternalAudit.planned_start.desc()).limit(500))).all())


@router.post("/internal-audits/{audit_id}/complete", response_model=AuditView)
async def complete_internal_audit(audit_id: int, payload: AuditComplete, actor: Annotated[User, Depends(require_permission("laboratory.audit.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.get(InternalAudit, audit_id, with_for_update=True)
    if item is None:
        raise HTTPException(404, "Internal audit not found")
    if item.status != "planned":
        raise HTTPException(409, "Only planned audits can be completed")
    await _validate_internal_audit_team_is_active(db, item.lead_auditor_id, item.auditor_ids or [])
    if actor.id == item.lead_auditor_id or actor.id in item.auditor_ids:
        pass
    else:
        raise HTTPException(403, "Only an assigned audit team member may complete this audit")
    for finding in payload.findings:
        required = {"finding_code", "classification", "requirement", "objective_evidence", "description"}
        if not required.issubset(finding) or finding["classification"] not in {"conformity", "observation", "minor_nc", "major_nc"}:
            raise HTTPException(422, "Each finding requires code, valid classification, requirement, objective evidence and description")
    item.findings = payload.findings
    item.conclusion = payload.conclusion
    item.status = "completed"
    item.completed_at = datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="quality.internal_audit.complete", entity_type="internal_audit", entity_id=str(item.id), details={"finding_count": len(item.findings)})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/internal-audits/{audit_id}/approve", response_model=AuditView)
async def approve_internal_audit(audit_id: int, actor: Annotated[User, Depends(require_permission("laboratory.audit.approve"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.get(InternalAudit, audit_id, with_for_update=True)
    if item is None:
        raise HTTPException(404, "Internal audit not found")
    if item.status != "completed":
        raise HTTPException(409, "Only completed audits can be approved")
    if actor.id in item.auditor_ids or actor.id == item.lead_auditor_id or actor.id == item.created_by:
        raise HTTPException(403, "Auditors and audit planner cannot approve their own audit")
    # Revalidate the assigned audit team at approval: accounts may have been
    # disabled after fieldwork was completed but before independent approval.
    await _validate_internal_audit_team_is_active(db, item.lead_auditor_id, item.auditor_ids or [])
    linked_finding_codes = set((await db.scalars(
        select(AuditFindingNonconformityLink.finding_code).where(
            AuditFindingNonconformityLink.audit_id == item.id,
        )
    )).all())
    _validate_audit_findings_have_nc_links(item.findings or [], linked_finding_codes)
    item.status = "approved"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="quality.internal_audit.approve", entity_type="internal_audit", entity_id=str(item.id), details=_internal_audit_approval_audit_details(item))
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/management-reviews", response_model=ManagementReviewView, status_code=201)
async def create_management_review(payload: ManagementReviewCreate, actor: Annotated[User, Depends(require_permission("laboratory.management_review.manage"))], db: Annotated[AsyncSession, Depends(get_db)]):
    if actor.id in payload.participants:
        raise HTTPException(422, "Review preparer cannot be a listed participant approving their own review")
    await _validate_management_review_participants_active(db, payload.participants)
    await _validate_management_review_action_owners(db, payload.action_items)
    item = ManagementReview(**payload.model_dump(), prepared_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="quality.management_review.create", entity_type="management_review", entity_id=str(item.id), details={"review_code": item.review_code, "period_start": item.period_start.isoformat(), "period_end": item.period_end.isoformat()})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/management-reviews", response_model=list[ManagementReviewView])
async def list_management_reviews(_: Annotated[User, Depends(require_permission("laboratory.management_review.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    return list((await db.scalars(select(ManagementReview).order_by(ManagementReview.review_date.desc()).limit(500))).all())


@router.post("/management-reviews/{review_id}/approve", response_model=ManagementReviewView)
async def approve_management_review(review_id: int, actor: Annotated[User, Depends(require_permission("laboratory.management_review.approve"))], db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.get(ManagementReview, review_id, with_for_update=True)
    if item is None:
        raise HTTPException(404, "Management review not found")
    if item.status != "draft":
        raise HTTPException(409, "Only draft management reviews can be approved")
    if actor.id == item.prepared_by or actor.id in item.participants:
        raise HTTPException(403, "Preparer and listed participants cannot approve the same management review")
    await _validate_management_review_participants_active(db, item.participants or [], status_code=409)
    await _validate_management_review_action_owners(db, item.action_items or [], status_code=409)
    item.status = "approved"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="quality.management_review.approve", entity_type="management_review", entity_id=str(item.id), details=_management_review_approval_audit_details(item))
    await db.commit()
    await db.refresh(item)
    return item
