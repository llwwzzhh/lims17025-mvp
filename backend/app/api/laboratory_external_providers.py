"""Approved external-provider control and re-evaluation workflow."""
from datetime import date, datetime, timezone, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.laboratory_external_providers import LaboratoryExternalProvider, LaboratoryExternalProviderEvaluation
from app.models.core import TestTask
from app.models.external_test_results import ExternalTestResultSubmission, ExternalTestResultReview
from app.models.quality import Nonconformity, CAPAAction

router = APIRouter(prefix="/api/laboratory", tags=["external provider control"])


async def _load_complete_provider_rows(db: AsyncSession, query, batch_size: int = 500):
    """Load all matching provider/evaluation records in bounded database batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)


def _locked_provider_query(provider_id: int):
    return select(LaboratoryExternalProvider).where(
        LaboratoryExternalProvider.id == provider_id
    ).with_for_update()


def _validate_provider_approval(*, status: str, created_by: int, actor_id: int, latest_result: str | None, latest_evaluation_date: datetime | None = None, next_review_date: date | None = None, suspended_at: datetime | None = None, today: date | None = None, evaluator_id: int | None = None) -> None:
    if status not in {"pending", "suspended"}:
        raise HTTPException(409, "Only pending or suspended external providers can be approved or reinstated")
    if created_by == actor_id:
        raise HTTPException(403, "Provider creator cannot approve the same provider")
    if evaluator_id is not None and evaluator_id == actor_id:
        raise HTTPException(403, "Provider evaluation author cannot approve the same evaluation")
    if latest_result != "acceptable":
        raise HTTPException(409, "An acceptable documented evaluation is required before approval")
    if next_review_date is None:
        raise HTTPException(409, "A documented next review date is required before provider approval")
    if next_review_date < (today or datetime.now(timezone.utc).date()):
        raise HTTPException(409, "The provider evaluation review date is overdue; a new evaluation is required before approval")
    if status == "suspended" and (latest_evaluation_date is None or suspended_at is None or latest_evaluation_date <= suspended_at):
        raise HTTPException(409, "A new acceptable re-evaluation after suspension is required for reinstatement")


def _validate_provider_evaluation(*, status: str, result: str, next_review_date, evaluation_date, now: datetime | None = None) -> None:
    if result not in {"acceptable", "conditional", "unacceptable"}:
        raise HTTPException(422, "Invalid provider evaluation result")
    if evaluation_date.tzinfo is None or evaluation_date.utcoffset() is None:
        raise HTTPException(422, "Provider evaluation date must include a timezone")
    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    if evaluation_date > current_time:
        raise HTTPException(422, "Provider evaluation date cannot be in the future")
    if next_review_date is None:
        raise HTTPException(422, "A next review date is required for every external-provider evaluation")
    if next_review_date < evaluation_date.date():
        raise HTTPException(422, "Next review date cannot precede evaluation date")


class ExternalProviderCreate(BaseModel):
    provider_code: str = Field(min_length=1, max_length=80)
    provider_name: str = Field(min_length=1, max_length=200)
    service_category: str = Field(min_length=1, max_length=80)
    supplied_scope: str = Field(min_length=5, max_length=4000)
    risk_level: str = "medium"
    evaluation_criteria: str = Field(min_length=5, max_length=4000)

    @field_validator("provider_code", "provider_name", "service_category", "supplied_scope", "evaluation_criteria", mode="before")
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("risk_level")
    @classmethod
    def valid_risk_level(cls, value):
        if value not in {"low", "medium", "high"}:
            raise ValueError("risk_level must be low, medium or high")
        return value


class ExternalProviderSuspend(BaseModel):
    reason: str = Field(min_length=5, max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def trim_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class ExternalProviderEvaluationCreate(BaseModel):
    result: str = Field(pattern="^(acceptable|conditional|unacceptable)$")
    evaluation_date: datetime
    next_review_date: date
    criteria_summary: str = Field(min_length=5, max_length=4000)
    evidence_reference: str | None = Field(default=None, max_length=500)

    @field_validator("evaluation_date")
    @classmethod
    def require_timezone_aware_evaluation_date(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("evaluation_date must include a timezone")
        return value

    @field_validator("criteria_summary", mode="before")
    @classmethod
    def trim_criteria_summary(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("evidence_reference", mode="before")
    @classmethod
    def trim_evidence_reference(cls, value):
        if isinstance(value, str):
            return value.strip() or None
        return value


class ExternalProviderView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    provider_code: str
    provider_name: str
    service_category: str
    supplied_scope: str
    risk_level: str
    evaluation_criteria: str
    status: str
    created_by: int
    approved_by: int | None
    approved_at: datetime | None
    suspended_by: int | None
    suspended_at: datetime | None
    suspension_reason: str | None
    created_at: datetime


class ExternalProviderEvaluationView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    provider_id: int
    result: str
    evaluation_date: datetime
    next_review_date: date | None
    criteria_summary: str
    evidence_reference: str | None
    evaluated_by: int
    created_at: datetime


@router.get("/external-providers/{provider_id}/tasks/paged")
async def list_external_provider_tasks_paged(
    provider_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.providers.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    """Expose the exact outsourced task register linked to one external provider."""
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(422, "limit must be between 1 and 500 and offset must be non-negative")
    provider = await db.get(LaboratoryExternalProvider, provider_id)
    if provider is None:
        raise HTTPException(404, "External provider not found")
    filtered = select(TestTask).where(TestTask.external_provider_id == provider_id)
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    rows = list((await db.scalars(
        filtered.order_by(TestTask.created_at.desc(), TestTask.id.desc())
        .offset(offset).limit(limit)
    )).all())
    return {
        "items": [{
            "id": row.id,
            "task_code": row.task_code,
            "sample_id": row.sample_id,
            "template_id": row.template_id,
            "external_provider_id": row.external_provider_id,
            "external_due_at": row.external_due_at,
            "status": row.status,
            "assigned_to": row.assigned_to,
            "created_at": row.created_at,
        } for row in rows],
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(rows) < total,
    }


@router.post("/external-providers", response_model=ExternalProviderView, status_code=201)
async def create_external_provider(
    payload: ExternalProviderCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.providers.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    code = payload.provider_code.strip()
    if await db.scalar(select(LaboratoryExternalProvider.id).where(LaboratoryExternalProvider.provider_code == code)):
        raise HTTPException(409, "External provider code already exists")
    item = LaboratoryExternalProvider(**payload.model_dump(), created_by=actor.id, status="pending")
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        if "provider_code" in str(exc).lower():
            raise HTTPException(409, "External provider code already exists") from exc
        raise
    await write_audit(db, actor_user_id=actor.id, action="laboratory.external_provider.create", entity_type="laboratory_external_provider", entity_id=str(item.id), details={"provider_code": item.provider_code, "service_category": item.service_category, "risk_level": item.risk_level})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/external-providers", response_model=list[ExternalProviderView])
async def list_external_providers(
    _: Annotated[User, Depends(require_permission("laboratory.providers.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str | None = None,
    service_category: str | None = None,
):
    query = select(LaboratoryExternalProvider).order_by(LaboratoryExternalProvider.provider_name, LaboratoryExternalProvider.id)
    if status_filter:
        if status_filter not in {"pending", "approved", "suspended"}:
            raise HTTPException(422, "Invalid provider status")
        query = query.where(LaboratoryExternalProvider.status == status_filter)
    if service_category:
        query = query.where(LaboratoryExternalProvider.service_category == service_category.strip())
    return await _load_complete_provider_rows(db, query)


@router.post("/external-providers/{provider_id}/evaluations", response_model=ExternalProviderEvaluationView, status_code=201)
async def evaluate_external_provider(
    provider_id: int,
    payload: ExternalProviderEvaluationCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.providers.evaluate"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    provider = await db.scalar(_locked_provider_query(provider_id))
    if provider is None:
        raise HTTPException(404, "External provider not found")
    evaluation_date = payload.evaluation_date
    _validate_provider_evaluation(status=provider.status, result=payload.result, next_review_date=payload.next_review_date, evaluation_date=evaluation_date)
    item = LaboratoryExternalProviderEvaluation(
        provider_id=provider.id, result=payload.result, evaluation_date=evaluation_date,
        next_review_date=payload.next_review_date, criteria_summary=payload.criteria_summary,
        evidence_reference=payload.evidence_reference, evaluated_by=actor.id,
    )
    db.add(item)
    if payload.result != "acceptable" and provider.status == "approved":
        provider.status = "suspended"
        provider.suspended_by = actor.id
        provider.suspended_at = datetime.now(timezone.utc)
        provider.suspension_reason = f"Latest provider evaluation: {payload.result}"
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.external_provider.evaluate", entity_type="laboratory_external_provider_evaluation", entity_id=str(item.id), details={"provider_id": provider.id, "result": item.result, "provider_status": provider.status})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/external-providers/{provider_id}/evaluations", response_model=list[ExternalProviderEvaluationView])
async def list_external_provider_evaluations(
    provider_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.providers.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(LaboratoryExternalProvider, provider_id) is None:
        raise HTTPException(404, "External provider not found")
    query = select(LaboratoryExternalProviderEvaluation).where(
        LaboratoryExternalProviderEvaluation.provider_id == provider_id
    ).order_by(LaboratoryExternalProviderEvaluation.evaluation_date.desc(), LaboratoryExternalProviderEvaluation.id.desc())
    return list((await db.scalars(query)).all())


@router.post("/external-providers/{provider_id}/approve", response_model=ExternalProviderView)
async def approve_external_provider(
    provider_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.providers.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    provider = await db.scalar(_locked_provider_query(provider_id))
    if provider is None:
        raise HTTPException(404, "External provider not found")
    latest = await db.scalar(select(LaboratoryExternalProviderEvaluation).where(
        LaboratoryExternalProviderEvaluation.provider_id == provider.id
    ).order_by(LaboratoryExternalProviderEvaluation.evaluation_date.desc(), LaboratoryExternalProviderEvaluation.id.desc()).limit(1))
    _validate_provider_approval(
        status=provider.status, created_by=provider.created_by, actor_id=actor.id,
        latest_result=latest.result if latest else None,
        latest_evaluation_date=latest.evaluation_date if latest else None,
        next_review_date=latest.next_review_date if latest else None,
        suspended_at=provider.suspended_at,
        evaluator_id=latest.evaluated_by if latest else None,
    )
    provider.status = "approved"
    provider.approved_by = actor.id
    provider.approved_at = datetime.now(timezone.utc)
    provider.suspended_by = None
    provider.suspended_at = None
    provider.suspension_reason = None
    await write_audit(db, actor_user_id=actor.id, action="laboratory.external_provider.approve", entity_type="laboratory_external_provider", entity_id=str(provider.id), details={"provider_code": provider.provider_code, "evaluation_result": latest.result})
    await db.commit()
    await db.refresh(provider)
    return provider


@router.post("/external-providers/{provider_id}/suspend", response_model=ExternalProviderView)
async def suspend_external_provider(
    provider_id: int,
    payload: ExternalProviderSuspend,
    actor: Annotated[User, Depends(require_permission("laboratory.providers.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    provider = await db.scalar(_locked_provider_query(provider_id))
    if provider is None:
        raise HTTPException(404, "External provider not found")
    if provider.status == "suspended":
        raise HTTPException(409, "External provider is already suspended")
    reason = payload.reason
    provider.status = "suspended"
    provider.suspended_by = actor.id
    provider.suspended_at = datetime.now(timezone.utc)
    provider.suspension_reason = reason
    await write_audit(db, actor_user_id=actor.id, action="laboratory.external_provider.suspend", entity_type="laboratory_external_provider", entity_id=str(provider.id), details={"provider_code": provider.provider_code, "reason": reason})
    await db.commit()
    await db.refresh(provider)
    return provider


def _provider_evaluation_alert(*, status: str, next_review_date: date | None, today: date, days_ahead: int) -> str | None:
    if status == "pending":
        return None
    if next_review_date is None:
        return "no_review_date"
    if next_review_date < today:
        return "overdue"
    if next_review_date <= today.fromordinal(today.toordinal() + days_ahead):
        return "due_soon"
    return None


async def _build_external_provider_evaluation_alerts(
    db: AsyncSession, *, days_ahead: int, alert_filter: str | None
):
    if days_ahead < 0 or days_ahead > 365:
        raise HTTPException(422, "days_ahead must be between 0 and 365")
    allowed = {"no_review_date", "overdue", "due_soon"}
    if alert_filter is not None and alert_filter not in allowed:
        raise HTTPException(422, "Invalid evaluation alert filter")

    providers = list((await db.scalars(
        select(LaboratoryExternalProvider)
        .where(LaboratoryExternalProvider.status != "pending")
        .order_by(LaboratoryExternalProvider.provider_name, LaboratoryExternalProvider.id)
    )).all())
    if not providers:
        return []
    provider_ids = [provider.id for provider in providers]
    evaluations = list((await db.scalars(
        select(LaboratoryExternalProviderEvaluation)
        .where(LaboratoryExternalProviderEvaluation.provider_id.in_(provider_ids))
        .order_by(
            LaboratoryExternalProviderEvaluation.evaluation_date.desc(),
            LaboratoryExternalProviderEvaluation.id.desc(),
        )
    )).all())
    latest_by_provider = {}
    for evaluation in evaluations:
        latest_by_provider.setdefault(evaluation.provider_id, evaluation)

    today = datetime.now(timezone.utc).date()
    alerts = []
    for provider in providers:
        latest = latest_by_provider.get(provider.id)
        alert = _provider_evaluation_alert(
            status=provider.status,
            next_review_date=latest.next_review_date if latest else None,
            today=today,
            days_ahead=days_ahead,
        )
        if alert is None or (alert_filter and alert != alert_filter):
            continue
        alerts.append({
            "provider_id": provider.id,
            "provider_code": provider.provider_code,
            "provider_name": provider.provider_name,
            "service_category": provider.service_category,
            "provider_status": provider.status,
            "alert": alert,
            "next_review_date": latest.next_review_date.isoformat() if latest and latest.next_review_date else None,
            "latest_evaluation_result": latest.result if latest else None,
            "latest_evaluation_date": latest.evaluation_date.isoformat() if latest else None,
            "evaluated_by": latest.evaluated_by if latest else None,
            "days_until_review": (latest.next_review_date - today).days if latest and latest.next_review_date else None,
        })
    priority = {"overdue": 0, "no_review_date": 1, "due_soon": 2}
    alerts.sort(key=lambda item: (
        priority[item["alert"]],
        item["next_review_date"] or "",
        item["provider_name"].casefold(),
        item["provider_id"],
    ))
    return alerts


@router.get("/external-providers/evaluation-alerts")
async def list_external_provider_evaluation_alerts(
    _: Annotated[User, Depends(require_permission("laboratory.providers.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    days_ahead: int = 30,
    alert_filter: str | None = None,
):
    """Return the complete compatible alert list; use the paged route for large registers."""
    return await _build_external_provider_evaluation_alerts(
        db, days_ahead=days_ahead, alert_filter=alert_filter
    )


@router.get("/external-providers/evaluation-alerts/paged")
async def list_external_provider_evaluation_alerts_paged(
    _: Annotated[User, Depends(require_permission("laboratory.providers.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    days_ahead: int = 30,
    alert_filter: str | None = None,
    limit: int = 100,
    offset: int = 0,
):
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")
    alerts = await _build_external_provider_evaluation_alerts(
        db, days_ahead=days_ahead, alert_filter=alert_filter
    )
    total = len(alerts)
    items = alerts[offset:offset + limit]
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
    }


def calculate_provider_quality_score(*, rejected_reports: int, overdue_deliveries: int,
                                     linked_nonconformities: int, overdue_capa_actions: int,
                                     failed_capa_verifications: int) -> dict:
    """Transparent advisory score; each penalty is capped to avoid unbounded deductions."""
    penalties = {
        "rejected_reports": min(max(rejected_reports, 0) * 10, 40),
        "overdue_deliveries": min(max(overdue_deliveries, 0) * 5, 30),
        "linked_nonconformities": min(max(linked_nonconformities, 0) * 4, 20),
        "overdue_capa_actions": min(max(overdue_capa_actions, 0) * 5, 20),
        "failed_capa_verifications": min(max(failed_capa_verifications, 0) * 15, 30),
    }
    score = max(0, 100 - sum(penalties.values()))
    grade = "high" if score < 60 else "medium" if score < 80 else "low"
    return {"score": score, "risk_grade": grade, "penalties": penalties,
            "is_advisory": True}


@router.get("/external-providers/quality-performance")
async def list_external_provider_quality_performance(
    _: Annotated[User, Depends(require_permission("laboratory.providers.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Derived supplier-quality indicators; scores are advisory and never auto-suspend providers."""
    providers = list((await db.scalars(
        select(LaboratoryExternalProvider).order_by(LaboratoryExternalProvider.provider_name, LaboratoryExternalProvider.id)
    )).all())
    if not providers:
        return {"formula": "100 minus capped penalties: rejected report 10 (max 40), overdue delivery 5 (max 30), linked NC 4 (max 20), overdue CAPA 5 (max 20), failed CAPA verification 15 (max 30)", "items": []}
    ids = [p.id for p in providers]
    now = datetime.now(timezone.utc)
    task_rows = (await db.execute(
        select(TestTask.external_provider_id, func.count(TestTask.id))
        .where(TestTask.external_provider_id.in_(ids))
        .group_by(TestTask.external_provider_id)
    )).all()
    overdue_rows = (await db.execute(
        select(TestTask.external_provider_id, func.count(TestTask.id))
        .where(TestTask.external_provider_id.in_(ids), TestTask.external_due_at.is_not(None),
               TestTask.external_due_at < now, TestTask.status.notin_({"completed", "cancelled"}))
        .group_by(TestTask.external_provider_id)
    )).all()
    rejected_rows = (await db.execute(
        select(ExternalTestResultSubmission.provider_id, func.count(ExternalTestResultSubmission.id))
        .join(ExternalTestResultReview, ExternalTestResultReview.submission_id == ExternalTestResultSubmission.id)
        .where(ExternalTestResultSubmission.provider_id.in_(ids), ExternalTestResultReview.decision == "rejected")
        .group_by(ExternalTestResultSubmission.provider_id)
    )).all()
    nc_rows = (await db.execute(
        select(TestTask.external_provider_id, func.count(Nonconformity.id))
        .join(Nonconformity, Nonconformity.task_id == TestTask.id)
        .where(TestTask.external_provider_id.in_(ids))
        .group_by(TestTask.external_provider_id)
    )).all()
    capa_rows = (await db.execute(
        select(TestTask.external_provider_id, func.count(CAPAAction.id))
        .join(Nonconformity, Nonconformity.task_id == TestTask.id)
        .join(CAPAAction, CAPAAction.nonconformity_id == Nonconformity.id)
        .where(TestTask.external_provider_id.in_(ids), CAPAAction.status.in_({"approved", "implemented"}),
               CAPAAction.due_at < now)
        .group_by(TestTask.external_provider_id)
    )).all()
    failed_rows = (await db.execute(
        select(TestTask.external_provider_id, func.count(CAPAAction.id))
        .join(Nonconformity, Nonconformity.task_id == TestTask.id)
        .join(CAPAAction, CAPAAction.nonconformity_id == Nonconformity.id)
        .where(TestTask.external_provider_id.in_(ids),
               CAPAAction.verification_outcome.in_({"failed", "ineffective"}))
        .group_by(TestTask.external_provider_id)
    )).all()
    to_map = lambda rows: {key: value for key, value in rows}
    tasks, overdue, rejected = map(to_map, (task_rows, overdue_rows, rejected_rows))
    ncs, capas, failed = map(to_map, (nc_rows, capa_rows, failed_rows))
    items = []
    for provider in providers:
        metrics = {
            "outsourced_tasks": tasks.get(provider.id, 0),
            "overdue_deliveries": overdue.get(provider.id, 0),
            "rejected_reports": rejected.get(provider.id, 0),
            "linked_nonconformities": ncs.get(provider.id, 0),
            "overdue_capa_actions": capas.get(provider.id, 0),
            "failed_capa_verifications": failed.get(provider.id, 0),
        }
        assessment = calculate_provider_quality_score(
            rejected_reports=metrics["rejected_reports"],
            overdue_deliveries=metrics["overdue_deliveries"],
            linked_nonconformities=metrics["linked_nonconformities"],
            overdue_capa_actions=metrics["overdue_capa_actions"],
            failed_capa_verifications=metrics["failed_capa_verifications"],
        )
        items.append({
            "provider_id": provider.id, "provider_code": provider.provider_code,
            "provider_name": provider.provider_name, "provider_status": provider.status,
            **metrics, **assessment,
            "recommendation": ("quality_review_required" if assessment["risk_grade"] == "high"
                               else "monitor" if assessment["risk_grade"] == "medium"
                               else "normal_monitoring"),
        })
    items.sort(key=lambda item: (item["score"], item["provider_name"]))
    return {
        "formula": "100 minus capped penalties: rejected report 10 (max 40), overdue delivery 5 (max 30), linked NC 4 (max 20), overdue CAPA 5 (max 20), failed CAPA verification 15 (max 30)",
        "score_is_advisory": True,
        "automatic_suspension": False,
        "items": items,
    }


def _classify_provider_recurrence(occurrences: int) -> str:
    if occurrences >= 4:
        return "repeated"
    if occurrences >= 2:
        return "recurring"
    return "isolated"


def _provider_recurrence_response(*, days: int, window_start: datetime, window_end: datetime, items: list[dict]) -> dict:
    """Keep populated and empty recurrence responses on the same auditable window contract."""
    return {
        "window_days": days,
        "window_start": window_start.isoformat(),
        "window_end": window_end.isoformat(),
        "items": items,
    }


def _provider_recurrence_window(*, days: int, now: datetime | None = None) -> tuple[datetime, datetime]:
    if days < 30 or days > 1825:
        raise HTTPException(422, "days must be between 30 and 1825")
    end = now or datetime.now(timezone.utc)
    if end.tzinfo is None or end.utcoffset() is None:
        raise ValueError("now must be timezone-aware")
    end = end.astimezone(timezone.utc)
    return end - timedelta(days=days), end


@router.get("/external-providers/recurrence-analysis")
async def list_external_provider_recurrence_analysis(
    _: Annotated[User, Depends(require_permission("laboratory.providers.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    days: int = 365,
):
    """Identify repeated supplier NC patterns from linked tasks; never auto-suspend suppliers."""
    cutoff, window_end = _provider_recurrence_window(days=days)
    providers = list((await db.scalars(
        select(LaboratoryExternalProvider).order_by(LaboratoryExternalProvider.provider_name, LaboratoryExternalProvider.id)
    )).all())
    if not providers:
        return _provider_recurrence_response(days=days, window_start=cutoff, window_end=window_end, items=[])
    provider_by_id = {item.id: item for item in providers}
    rows = (await db.execute(
        select(
            TestTask.external_provider_id,
            func.lower(func.trim(Nonconformity.title)).label("normalized_title"),
            func.count(Nonconformity.id).label("occurrences"),
            func.min(Nonconformity.created_at).label("first_seen"),
            func.max(Nonconformity.created_at).label("last_seen"),
        )
        .join(Nonconformity, Nonconformity.task_id == TestTask.id)
        .where(TestTask.external_provider_id.in_(list(provider_by_id)),
               Nonconformity.created_at >= cutoff,
               Nonconformity.created_at <= window_end)
        .group_by(TestTask.external_provider_id, func.lower(func.trim(Nonconformity.title)))
        .having(func.count(Nonconformity.id) >= 2)
        .order_by(func.count(Nonconformity.id).desc(), TestTask.external_provider_id)
    )).all()
    items = []
    for row in rows:
        provider = provider_by_id.get(row.external_provider_id)
        if provider is None:
            continue
        items.append({
            "provider_id": provider.id,
            "provider_code": provider.provider_code,
            "provider_name": provider.provider_name,
            "provider_status": provider.status,
            "recurrence_pattern": row.normalized_title,
            "occurrences": row.occurrences,
            "classification": _classify_provider_recurrence(row.occurrences),
            "first_seen": row.first_seen.isoformat() if row.first_seen else None,
            "last_seen": row.last_seen.isoformat() if row.last_seen else None,
            "management_action": "supplier_quality_review" if row.occurrences >= 4 else "investigate_root_cause",
        })
    return _provider_recurrence_response(days=days, window_start=cutoff, window_end=window_end, items=items)
