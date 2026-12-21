"""Receipt, traceability and independent review of outsourced test reports."""
import re
import hashlib
import mimetypes
import uuid
from pathlib import Path
from datetime import date, datetime, timezone, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, File, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.config import settings
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.core import TestTask, EquipmentCalibrationImpactAssessment
from app.models.laboratory_external_providers import LaboratoryExternalProvider, LaboratoryExternalProviderEvaluation
from app.models.external_test_results import ExternalTestResultSubmission, ExternalTestResultReview, ExternalTaskDeliveryDeadlineEvent, ExternalTestResultNonconformityLink, ExternalTestResultFile
from app.models.quality import Nonconformity, NonconformityEvent, CAPAAction

router = APIRouter(prefix="/api/laboratory", tags=["external test results"])

async def _load_complete_external_result_rows(db: AsyncSession, query, batch_size: int = 500):
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)



def _locked_external_result_task_query(task_id: int):
    return select(TestTask).where(TestTask.id == task_id).with_for_update()


def _locked_external_result_submission_query(submission_id: int):
    return select(ExternalTestResultSubmission).where(
        ExternalTestResultSubmission.id == submission_id
    ).with_for_update()


def _validate_external_result_calibration_impact_scope(*, task_id: int, assessments: list) -> list[dict]:
    """Prevent an outsourced result from bypassing a calibration impact review on its task."""
    evidence = []
    blocked = []
    for assessment in assessments:
        if task_id not in set(assessment.candidate_task_ids or []):
            continue
        evidence.append({
            "assessment_id": assessment.id,
            "calibration_id": assessment.calibration_id,
            "status": assessment.status,
            "disposition": assessment.disposition,
            "reviewed_by": assessment.reviewed_by,
            "reviewed_at": assessment.reviewed_at.isoformat() if assessment.reviewed_at else None,
            "evidence_reference": assessment.evidence_reference,
        })
        if assessment.status != "reviewed" or assessment.disposition != "no_impact":
            blocked.append(assessment.id)
    if blocked:
        raise HTTPException(
            409,
            "External test task is covered by unresolved/adverse calibration impact assessment(s): "
            + ", ".join(str(item_id) for item_id in sorted(set(blocked))),
        )
    return evidence


async def _ensure_external_task_calibration_impact_clear(db: AsyncSession, task_id: int) -> list[dict]:
    assessments = list((await db.scalars(
        select(EquipmentCalibrationImpactAssessment)
        .where(EquipmentCalibrationImpactAssessment.status.in_(["pending", "reviewed"]))
        .order_by(EquipmentCalibrationImpactAssessment.id)
    )).all())
    return _validate_external_result_calibration_impact_scope(
        task_id=task_id, assessments=assessments,
    )


def is_external_report_number_conflict(error: Exception) -> bool:
    message = str(error).lower()
    return (
        "uq_external_result_task_report" in message
        or (
            "external_test_result_submissions.task_id" in message
            and "external_test_result_submissions.report_number" in message
        )
    )


def is_nonconformity_code_conflict(error: Exception) -> bool:
    message = str(error).lower()
    return (
        "ix_nonconformities_nc_code" in message
        or "nonconformities.nc_code" in message
        or "key (nc_code)" in message
    )


def validate_external_result_hash(value: str) -> str:
    value = value.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise HTTPException(422, "file_sha256 must be a 64-character hexadecimal SHA-256 digest")
    return value


def _external_result_nonconformity_link_audit_details(*, link, submission, nonconformity) -> dict:
    """Capture immutable source report and NC evidence in the audit event."""
    return {
        "link_id": link.id,
        "submission_id": submission.id,
        "report_number": submission.report_number,
        "report_sha256": submission.file_sha256,
        "provider_id": submission.provider_id,
        "task_id": submission.task_id,
        "nonconformity_id": nonconformity.id,
        "nonconformity_code": nonconformity.nc_code,
        "nonconformity_title": nonconformity.title,
        "rationale": link.rationale,
        "linked_by": link.linked_by,
        "linked_at": link.linked_at.isoformat() if link.linked_at else None,
    }


def validate_external_result_nonconformity_task(*, submission_task_id: int, nonconformity_task_id: int | None) -> None:
    if nonconformity_task_id != submission_task_id:
        raise HTTPException(409, "The nonconformity must reference the same outsourced test task")


def validate_external_result_review(*, received_by: int, reviewer_id: int, decision: str, review_notes: str) -> None:
    if received_by == reviewer_id:
        raise HTTPException(403, "The person who received the external report cannot review it")
    if decision not in {"accepted", "rejected"}:
        raise HTTPException(422, "Review decision must be accepted or rejected")
    if not review_notes.strip():
        raise HTTPException(422, "Review notes are required")


def validate_external_result_file_for_review(*, file_attached: bool, file_integrity_valid: bool = True) -> None:
    if not file_attached:
        raise HTTPException(409, "A server-verified original report file is required before independent review")
    if not file_integrity_valid:
        raise HTTPException(409, "The archived external report failed its integrity check; review is blocked")


def validate_current_provider_evaluation(*, result: str, next_review_date: date | None, today: date | None = None) -> None:
    if result != "acceptable":
        raise HTTPException(409, "A current acceptable provider evaluation is required")
    if next_review_date is None:
        raise HTTPException(409, "A documented next review date is required for the current provider evaluation")
    if next_review_date < (today or datetime.now(timezone.utc).date()):
        raise HTTPException(409, "External provider evaluation is overdue")


async def _current_approved_provider(db: AsyncSession, provider_id: int):
    provider = await db.scalar(select(LaboratoryExternalProvider).where(
        LaboratoryExternalProvider.id == provider_id
    ).with_for_update())
    if provider is None or provider.status != "approved":
        raise HTTPException(409, "The assigned external provider is not currently approved")
    latest = await db.scalar(select(LaboratoryExternalProviderEvaluation).where(
        LaboratoryExternalProviderEvaluation.provider_id == provider_id
    ).order_by(LaboratoryExternalProviderEvaluation.evaluation_date.desc(), LaboratoryExternalProviderEvaluation.id.desc()).limit(1))
    if latest is None:
        raise HTTPException(409, "A current acceptable provider evaluation is required")
    validate_current_provider_evaluation(
        result=latest.result, next_review_date=latest.next_review_date
    )
    return provider


class ExternalTestResultCreate(BaseModel):
    report_number: str = Field(min_length=1, max_length=120)
    report_date: datetime
    archive_reference: str = Field(min_length=3, max_length=500)
    file_name: str = Field(min_length=1, max_length=255)
    file_sha256: str = Field(min_length=64, max_length=64)
    result_summary: str = Field(min_length=5, max_length=5000)

    @field_validator("report_number", "archive_reference", "file_name", "result_summary", mode="before")
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("file_sha256")
    @classmethod
    def valid_digest(cls, value):
        if not re.fullmatch(r"[0-9a-fA-F]{64}", value):
            raise ValueError("file_sha256 must be a 64-character hexadecimal SHA-256 digest")
        return value.lower()

    @field_validator("report_date")
    @classmethod
    def require_timezone_aware_non_future_report_date(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("report_date must include a timezone")
        if value.astimezone(timezone.utc) > datetime.now(timezone.utc):
            raise ValueError("report_date cannot be in the future")
        return value


class ExternalTestResultReviewCreate(BaseModel):
    decision: str
    review_notes: str = Field(min_length=5, max_length=4000)

    @field_validator("review_notes", mode="before")
    @classmethod
    def trim_notes(cls, value):
        return value.strip() if isinstance(value, str) else value


class ExternalTestResultView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    task_id: int
    provider_id: int
    report_number: str
    report_date: datetime
    archive_reference: str
    file_name: str
    file_sha256: str
    result_summary: str
    received_by: int
    received_at: datetime


class ExternalTestResultReviewView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    submission_id: int
    decision: str
    review_notes: str
    reviewed_by: int
    reviewed_at: datetime


@router.post("/tasks/{task_id}/external-results", response_model=ExternalTestResultView, status_code=201)
async def receive_external_test_result(
    task_id: int,
    payload: ExternalTestResultCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.external_results.submit"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    task = await db.scalar(select(TestTask).where(TestTask.id == task_id).with_for_update())
    if task is None:
        raise HTTPException(404, "Test task not found")
    if task.external_provider_id is None:
        raise HTTPException(409, "This task is not assigned to an external provider")
    if task.status != "in_progress":
        raise HTTPException(409, "External result can only be received for a task in progress")
    calibration_impact_evidence = await _ensure_external_task_calibration_impact_clear(db, task.id)
    await _current_approved_provider(db, task.external_provider_id)
    report_date = payload.report_date
    item = ExternalTestResultSubmission(
        task_id=task.id, provider_id=task.external_provider_id,
        **payload.model_dump(exclude={"report_date"}),
        report_date=report_date, received_by=actor.id,
    )
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        if is_external_report_number_conflict(exc):
            raise HTTPException(409, "This external report number is already registered for the task") from exc
        raise
    await write_audit(db, actor_user_id=actor.id, action="laboratory.external_test_result.receive",
        entity_type="external_test_result_submission", entity_id=str(item.id),
        details={"task_id": task.id, "provider_id": task.external_provider_id, "report_number": item.report_number, "file_sha256": item.file_sha256, "calibration_impact_assessments": calibration_impact_evidence})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/tasks/{task_id}/external-results", response_model=list[ExternalTestResultView])
async def list_external_test_results(
    task_id: int,
    _: Annotated[User, Depends(require_permission("tasks.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(TestTask, task_id) is None:
        raise HTTPException(404, "Test task not found")
    return list((await db.scalars(select(ExternalTestResultSubmission).where(
        ExternalTestResultSubmission.task_id == task_id
    ).order_by(ExternalTestResultSubmission.received_at.desc(), ExternalTestResultSubmission.id.desc()))).all())


@router.get("/external-results/{submission_id}/reviews", response_model=list[ExternalTestResultReviewView])
async def list_external_test_result_reviews(
    submission_id: int,
    _: Annotated[User, Depends(require_permission("tasks.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(ExternalTestResultSubmission, submission_id) is None:
        raise HTTPException(404, "External test result not found")
    return list((await db.scalars(select(ExternalTestResultReview).where(
        ExternalTestResultReview.submission_id == submission_id
    ).order_by(ExternalTestResultReview.reviewed_at.desc(), ExternalTestResultReview.id.desc()))).all())


@router.post("/external-results/{submission_id}/review", response_model=ExternalTestResultReviewView, status_code=201)
async def review_external_test_result(
    submission_id: int,
    payload: ExternalTestResultReviewCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.external_results.review"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    submission = await db.scalar(select(ExternalTestResultSubmission).where(
        ExternalTestResultSubmission.id == submission_id
    ).with_for_update())
    if submission is None:
        raise HTTPException(404, "External test result not found")
    calibration_impact_evidence = await _ensure_external_task_calibration_impact_clear(db, submission.task_id)
    validate_external_result_review(received_by=submission.received_by, reviewer_id=actor.id,
        decision=payload.decision, review_notes=payload.review_notes)
    file_item = await db.scalar(select(ExternalTestResultFile).where(
        ExternalTestResultFile.submission_id == submission.id
    ))
    if file_item is None:
        validate_external_result_file_for_review(file_attached=False)
    storage_root = Path(settings.attachment_storage_root).expanduser().resolve() / "external-results"
    file_integrity_valid = verify_external_result_submission_file(
        submission=submission, file_item=file_item, storage_root=storage_root
    )
    validate_external_result_file_for_review(
        file_attached=True, file_integrity_valid=file_integrity_valid
    )
    existing = await db.scalar(select(ExternalTestResultReview.id).where(
        ExternalTestResultReview.submission_id == submission.id
    ).limit(1))
    if existing is not None:
        raise HTTPException(409, "This immutable submission has already been reviewed; submit a corrected report as a new record")
    item = ExternalTestResultReview(submission_id=submission.id, decision=payload.decision,
        review_notes=payload.review_notes, reviewed_by=actor.id)
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.external_test_result.review",
        entity_type="external_test_result_review", entity_id=str(item.id),
        details={"submission_id": submission.id, "decision": item.decision, "task_id": submission.task_id, "calibration_impact_assessments": calibration_impact_evidence})
    await db.commit()
    await db.refresh(item)
    return item


class ExternalTaskDeadlineUpdate(BaseModel):
    due_at: datetime
    reason: str = Field(min_length=5, max_length=2000)

    @field_validator("due_at")
    @classmethod
    def require_timezone_aware_future_deadline(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("due_at must include a timezone")
        if value <= datetime.now(timezone.utc):
            raise ValueError("due_at must be in the future")
        return value

    @field_validator("reason", mode="before")
    @classmethod
    def trim_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class ExternalTaskDeadlineEventView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    task_id: int
    previous_due_at: datetime | None
    new_due_at: datetime
    change_reason: str
    changed_by: int
    changed_at: datetime


def classify_external_task_deadline(*, due_at: datetime | None, now: datetime, days_ahead: int = 7) -> str | None:
    if due_at is None:
        return "missing_deadline"
    normalized_due = due_at if due_at.tzinfo else due_at.replace(tzinfo=timezone.utc)
    normalized_now = now if now.tzinfo else now.replace(tzinfo=timezone.utc)
    if normalized_due < normalized_now:
        return "overdue"
    if normalized_due <= normalized_now + timedelta(days=days_ahead):
        return "due_soon"
    return None


@router.put("/tasks/{task_id}/external-deadline", response_model=ExternalTaskDeadlineEventView, status_code=201)
async def set_external_task_deadline(
    task_id: int,
    payload: ExternalTaskDeadlineUpdate,
    actor: Annotated[User, Depends(require_permission("tasks.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    task = await db.scalar(select(TestTask).where(TestTask.id == task_id).with_for_update())
    if task is None:
        raise HTTPException(404, "Test task not found")
    if task.external_provider_id is None:
        raise HTTPException(409, "Delivery deadlines apply only to outsourced test tasks")
    if task.status not in {"planned", "in_progress"}:
        raise HTTPException(409, "Delivery deadline can only be changed while the task is planned or in progress")
    due_at = payload.due_at
    event = ExternalTaskDeliveryDeadlineEvent(
        task_id=task.id,
        previous_due_at=task.external_due_at,
        new_due_at=due_at,
        change_reason=payload.reason,
        changed_by=actor.id,
    )
    task.external_due_at = due_at
    db.add(event)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.external_task.deadline.set",
        entity_type="test_task", entity_id=str(task.id),
        details={"previous_due_at": event.previous_due_at.isoformat() if event.previous_due_at else None,
                 "new_due_at": due_at.isoformat(), "reason": payload.reason})
    await db.commit()
    await db.refresh(event)
    return event


@router.get("/tasks/{task_id}/external-deadline-history", response_model=list[ExternalTaskDeadlineEventView])
async def list_external_task_deadline_history(
    task_id: int,
    _: Annotated[User, Depends(require_permission("tasks.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    task = await db.get(TestTask, task_id)
    if task is None:
        raise HTTPException(404, "Test task not found")
    query = select(ExternalTaskDeliveryDeadlineEvent).where(
        ExternalTaskDeliveryDeadlineEvent.task_id == task_id
    ).order_by(ExternalTaskDeliveryDeadlineEvent.changed_at.desc(), ExternalTaskDeliveryDeadlineEvent.id.desc())
    return await _load_complete_external_result_rows(db, query)


@router.get("/external-task-delivery-alerts")
async def list_external_task_delivery_alerts(
    _: Annotated[User, Depends(require_permission("tasks.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    days_ahead: int = 7,
    alert_filter: str | None = None,
):
    if days_ahead < 0 or days_ahead > 90:
        raise HTTPException(422, "days_ahead must be between 0 and 90")
    allowed = {"missing_deadline", "overdue", "due_soon"}
    if alert_filter is not None and alert_filter not in allowed:
        raise HTTPException(422, "Invalid delivery alert filter")
    tasks = list((await db.scalars(select(TestTask)
        .where(TestTask.external_provider_id.is_not(None), TestTask.status.in_(["planned", "in_progress"]))
        .order_by(TestTask.id.desc()).limit(2000))).all())
    now = datetime.now(timezone.utc)
    alerts = []
    for task in tasks:
        alert = classify_external_task_deadline(due_at=task.external_due_at, now=now, days_ahead=days_ahead)
        if alert is None or (alert_filter and alert != alert_filter):
            continue
        alerts.append({
            "task_id": task.id,
            "task_code": task.task_code,
            "provider_id": task.external_provider_id,
            "task_status": task.status,
            "due_at": task.external_due_at.isoformat() if task.external_due_at else None,
            "alert": alert,
            "hours_overdue": round((now - (task.external_due_at if task.external_due_at.tzinfo else task.external_due_at.replace(tzinfo=timezone.utc))).total_seconds() / 3600, 2) if alert == "overdue" else None,
        })
    priority = {"overdue": 0, "missing_deadline": 1, "due_soon": 2}
    alerts.sort(key=lambda item: (priority[item["alert"]], item["due_at"] or ""))
    return alerts


def _external_delivery_alert_tasks_query():
    """Select every active outsourced task eligible for delivery alert classification."""
    return (
        select(TestTask)
        .where(
            TestTask.external_provider_id.is_not(None),
            TestTask.status.in_(["planned", "in_progress"]),
        )
        .order_by(TestTask.id.desc())
    )


@router.get("/external-task-delivery-alerts/paged")
async def list_external_task_delivery_alerts_paged(
    _: Annotated[User, Depends(require_permission("tasks.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    days_ahead: int = 7,
    alert_filter: str | None = None,
    limit: int = 100,
    offset: int = 0,
):
    """Return a complete, deterministically ordered page of external delivery alerts."""
    if days_ahead < 0 or days_ahead > 90:
        raise HTTPException(422, "days_ahead must be between 0 and 90")
    allowed = {"missing_deadline", "overdue", "due_soon"}
    if alert_filter is not None and alert_filter not in allowed:
        raise HTTPException(422, "Invalid delivery alert filter")
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(422, "limit must be 1-500 and offset must be non-negative")

    tasks = await _load_complete_external_result_rows(
        db, _external_delivery_alert_tasks_query()
    )
    now = datetime.now(timezone.utc)
    alerts = []
    for task in tasks:
        alert = classify_external_task_deadline(
            due_at=task.external_due_at, now=now, days_ahead=days_ahead
        )
        if alert is None or (alert_filter and alert != alert_filter):
            continue
        due_at = task.external_due_at
        alerts.append({
            "task_id": task.id,
            "task_code": task.task_code,
            "provider_id": task.external_provider_id,
            "task_status": task.status,
            "due_at": due_at.isoformat() if due_at else None,
            "alert": alert,
            "hours_overdue": round(
                (now - (due_at if due_at.tzinfo else due_at.replace(tzinfo=timezone.utc))).total_seconds() / 3600,
                2,
            ) if alert == "overdue" else None,
        })
    priority = {"overdue": 0, "missing_deadline": 1, "due_soon": 2}
    alerts.sort(key=lambda item: (
        priority[item["alert"]],
        item["due_at"] or "",
        item["task_id"],
    ))
    total = len(alerts)
    items = alerts[offset:offset + limit]
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
    }


class ExternalResultNonconformityLinkCreate(BaseModel):
    nonconformity_id: int
    rationale: str = Field(min_length=5, max_length=2000)

    @field_validator("rationale", mode="before")
    @classmethod
    def trim_rationale(cls, value):
        return value.strip() if isinstance(value, str) else value


class ExternalResultNonconformityLinkView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    submission_id: int
    nonconformity_id: int
    rationale: str
    linked_by: int
    linked_at: datetime


@router.post("/external-results/{submission_id}/nonconformity-links", response_model=ExternalResultNonconformityLinkView, status_code=201)
async def link_external_result_nonconformity(
    submission_id: int,
    payload: ExternalResultNonconformityLinkCreate,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    submission = await db.scalar(select(ExternalTestResultSubmission).where(
        ExternalTestResultSubmission.id == submission_id
    ).with_for_update())
    if submission is None:
        raise HTTPException(404, "External test result not found")
    nc = await db.scalar(select(Nonconformity).where(
        Nonconformity.id == payload.nonconformity_id
    ).with_for_update())
    if nc is None:
        raise HTTPException(404, "Nonconformity not found")
    validate_external_result_nonconformity_task(submission_task_id=submission.task_id, nonconformity_task_id=nc.task_id)
    existing = await db.scalar(select(ExternalTestResultNonconformityLink.id).where(
        ExternalTestResultNonconformityLink.submission_id == submission.id,
        ExternalTestResultNonconformityLink.nonconformity_id == nc.id,
    ).limit(1))
    if existing is not None:
        raise HTTPException(409, "This report and nonconformity are already linked")
    item = ExternalTestResultNonconformityLink(
        submission_id=submission.id, nonconformity_id=nc.id,
        rationale=payload.rationale, linked_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.external_test_result.nonconformity_link",
        entity_type="external_test_result_nonconformity_link", entity_id=str(item.id),
        details=_external_result_nonconformity_link_audit_details(link=item, submission=submission, nonconformity=nc))
    await db.commit()
    await db.refresh(item)
    return item


@router.get("/external-results/{submission_id}/nonconformity-links", response_model=list[ExternalResultNonconformityLinkView])
async def list_external_result_nonconformity_links(
    submission_id: int,
    _: Annotated[User, Depends(require_permission("tasks.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(ExternalTestResultSubmission, submission_id) is None:
        raise HTTPException(404, "External test result not found")
    query = select(ExternalTestResultNonconformityLink).where(
        ExternalTestResultNonconformityLink.submission_id == submission_id
    ).order_by(ExternalTestResultNonconformityLink.linked_at.desc(), ExternalTestResultNonconformityLink.id.desc())
    return await _load_complete_external_result_rows(db, query)

ALLOWED_EXTERNAL_REPORT_EXTENSIONS = {".pdf", ".xls", ".xlsx", ".csv", ".doc", ".docx", ".png", ".jpg", ".jpeg", ".zip"}


def normalize_external_report_filename(file_name: str) -> str:
    """Normalize client paths to a basename independent of OS conventions."""
    return Path(file_name.replace("\\", "/")).name.strip()


def validate_external_report_upload(*, file_name: str, size_bytes: int, actual_sha256: str, expected_sha256: str) -> str:
    safe_name = normalize_external_report_filename(file_name)
    if not safe_name or safe_name in {".", ".."}:
        raise HTTPException(422, "A valid report filename is required")
    if Path(safe_name).suffix.lower() not in ALLOWED_EXTERNAL_REPORT_EXTENSIONS:
        raise HTTPException(415, "Unsupported external report file type")
    if size_bytes <= 0:
        raise HTTPException(422, "External report file must not be empty")
    if size_bytes > settings.attachment_max_bytes:
        raise HTTPException(413, "External report file exceeds the configured size limit")
    digest = validate_external_result_hash(actual_sha256)
    if digest != validate_external_result_hash(expected_sha256):
        raise HTTPException(409, "Uploaded file SHA-256 does not match the report submission metadata")
    return safe_name


def verify_external_report_file_integrity(path: Path, *, expected_sha256: str, expected_size: int) -> bool:
    """Verify archived bytes without loading the entire file into memory.

    Missing or temporarily inaccessible archive files are integrity failures,
    not unhandled server errors.
    """
    if expected_size <= 0:
        return False
    try:
        if path.stat().st_size != expected_size:
            return False
        digest = hashlib.sha256()
        with path.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest() == validate_external_result_hash(expected_sha256)
    except OSError:
        return False


def verify_external_result_submission_file(*, submission, file_item, storage_root: Path) -> bool:
    """Verify that archived bytes match both immutable file and submission metadata."""
    if file_item is None:
        return False
    try:
        root = storage_root.expanduser().resolve()
        archived_path = (root / file_item.storage_key).resolve()
        return (
            archived_path.parent == root
            and file_item.sha256 == validate_external_result_hash(submission.file_sha256)
            and file_item.file_name == normalize_external_report_filename(submission.file_name)
            and verify_external_report_file_integrity(
                archived_path,
                expected_sha256=file_item.sha256,
                expected_size=file_item.size_bytes,
            )
        )
    except (HTTPException, OSError, ValueError, TypeError):
        return False



class ExternalTestResultFileView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    submission_id: int
    file_name: str
    content_type: str
    size_bytes: int
    sha256: str
    uploaded_by: int
    uploaded_at: datetime


@router.get("/external-results/{submission_id}/file-metadata", response_model=ExternalTestResultFileView)
async def get_external_test_result_file_metadata(
    submission_id: int,
    _: Annotated[User, Depends(require_permission("tasks.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(ExternalTestResultSubmission, submission_id) is None:
        raise HTTPException(404, "External test result not found")
    item = await db.scalar(select(ExternalTestResultFile).where(
        ExternalTestResultFile.submission_id == submission_id
    ))
    if item is None:
        raise HTTPException(404, "No verified file is attached to this external report")
    return item


@router.post("/external-results/{submission_id}/file", response_model=ExternalTestResultFileView, status_code=201)
async def upload_external_test_result_file(
    submission_id: int,
    file: Annotated[UploadFile, File(...)],
    actor: Annotated[User, Depends(require_permission("laboratory.external_results.submit"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    submission = await db.scalar(select(ExternalTestResultSubmission).where(
        ExternalTestResultSubmission.id == submission_id
    ).with_for_update())
    if submission is None:
        raise HTTPException(404, "External test result not found")
    if await db.scalar(select(ExternalTestResultFile.id).where(
        ExternalTestResultFile.submission_id == submission_id
    ).limit(1)) is not None:
        raise HTTPException(409, "A file is already attached; submit a corrected report as a new immutable record")

    root = Path(settings.attachment_storage_root).expanduser().resolve() / "external-results"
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
                    raise HTTPException(413, "External report file exceeds the configured size limit")
                digest.update(chunk)
                output.write(chunk)
        safe_name = validate_external_report_upload(
            file_name=file.filename or "",
            size_bytes=size_bytes,
            actual_sha256=digest.hexdigest(),
            expected_sha256=submission.file_sha256,
        )
        if safe_name != normalize_external_report_filename(submission.file_name):
            raise HTTPException(409, "Uploaded filename does not match the external report submission")
        content_type = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
        item = ExternalTestResultFile(
            submission_id=submission.id, storage_key=storage_key,
            file_name=safe_name, content_type=content_type, size_bytes=size_bytes,
            sha256=digest.hexdigest(), uploaded_by=actor.id,
        )
        db.add(item)
        await db.flush()
        await write_audit(db, actor_user_id=actor.id, action="laboratory.external_test_result.file_upload",
            entity_type="external_test_result_file", entity_id=str(item.id),
            details={"submission_id": submission.id, "file_name": safe_name, "size_bytes": size_bytes, "sha256": digest.hexdigest()})
        await db.commit()
        committed = True
        await db.refresh(item)
        return item
    except Exception:
        if not committed:
            destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@router.get("/external-results/{submission_id}/file", response_model=None)
async def download_external_test_result_file(
    submission_id: int,
    actor: Annotated[User, Depends(require_permission("tasks.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(ExternalTestResultFile).where(
        ExternalTestResultFile.submission_id == submission_id
    ))
    if item is None:
        raise HTTPException(404, "No verified file is attached to this external report")
    storage_root = Path(settings.attachment_storage_root).expanduser().resolve() / "external-results"
    path = (storage_root / item.storage_key).resolve()
    if path.parent != storage_root.resolve() or not path.is_file():
        raise HTTPException(410, "The archived external report file is unavailable")
    if not verify_external_report_file_integrity(
        path, expected_sha256=item.sha256, expected_size=item.size_bytes
    ):
        raise HTTPException(410, "The archived external report failed its integrity check")
    await write_audit(db, actor_user_id=actor.id, action="laboratory.external_test_result.file_download",
        entity_type="external_test_result_file", entity_id=str(item.id),
        details={"submission_id": submission_id, "filename": item.file_name, "content_type": item.content_type, "size_bytes": item.size_bytes, "sha256": item.sha256})
    await db.commit()
    return FileResponse(path, media_type=item.content_type, filename=item.file_name)


class ExternalResultNonconformityCreate(BaseModel):
    nc_code: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=5, max_length=240)
    description: str = Field(min_length=10, max_length=5000)
    rationale: str = Field(min_length=5, max_length=2000)
    immediate_action: str = Field(min_length=5, max_length=2000)
    risk_level: str = Field(default="medium", pattern="^(low|medium|high|critical)$")
    risk_assessment: str | None = Field(default=None, max_length=4000)
    due_at: datetime | None = None
    owner_id: int | None = None

    @field_validator("nc_code", "title", "description", "rationale", "immediate_action", mode="before")
    @classmethod
    def trim_fields(cls, value):
        return value.strip() if isinstance(value, str) else value


def validate_external_result_nc_creation(*, review_decision: str | None, risk_level: str, risk_assessment: str | None, due_at: datetime | None, now: datetime | None = None) -> None:
    if review_decision != "rejected":
        raise HTTPException(409, "An external report must be rejected by independent review before creating a provider nonconformity")
    if risk_level in {"high", "critical"}:
        if due_at is None or risk_assessment is None or len(risk_assessment.strip()) < 10:
            raise HTTPException(422, "High and critical provider nonconformities require a due date and documented risk assessment")
    if due_at is not None:
        if due_at.tzinfo is None or due_at.utcoffset() is None:
            raise HTTPException(422, "Nonconformity due date must include a timezone")
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None or current_time.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        if due_at <= current_time:
            raise HTTPException(422, "Nonconformity due date must be in the future")


@router.post("/external-results/{submission_id}/nonconformity", status_code=201)
async def create_external_result_nonconformity(
    submission_id: int,
    payload: ExternalResultNonconformityCreate,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    # Lock order is task -> submission, matching report creation and task
    # completion so concurrent quality workflows cannot deadlock in reverse order.
    submission_task_id = await db.scalar(select(ExternalTestResultSubmission.task_id).where(
        ExternalTestResultSubmission.id == submission_id
    ))
    if submission_task_id is None:
        raise HTTPException(404, "External test result not found")
    task = await db.scalar(_locked_external_result_task_query(submission_task_id))
    if task is None:
        raise HTTPException(409, "External report task no longer exists")
    submission = await db.scalar(_locked_external_result_submission_query(submission_id))
    if submission is None:
        raise HTTPException(404, "External test result not found")
    if submission.task_id != task.id or task.external_provider_id != submission.provider_id:
        raise HTTPException(409, "External report task/provider relationship is no longer valid")
    review = await db.scalar(select(ExternalTestResultReview).where(
        ExternalTestResultReview.submission_id == submission.id
    ).limit(1))
    validate_external_result_nc_creation(
        review_decision=review.decision if review else None,
        risk_level=payload.risk_level,
        risk_assessment=payload.risk_assessment,
        due_at=payload.due_at,
    )
    verified_file = await db.scalar(select(ExternalTestResultFile).where(
        ExternalTestResultFile.submission_id == submission.id
    ).with_for_update())
    if verified_file is None:
        raise HTTPException(409, "A server-verified original report file is required before opening a provider nonconformity")
    storage_root = Path(settings.attachment_storage_root).expanduser().resolve() / "external-results"
    if not verify_external_result_submission_file(
        submission=submission, file_item=verified_file, storage_root=storage_root
    ):
        raise HTTPException(409, "The archived external report failed its integrity check; provider nonconformity creation is blocked")
    existing_link = await db.scalar(select(ExternalTestResultNonconformityLink.id).where(
        ExternalTestResultNonconformityLink.submission_id == submission.id
    ).limit(1))
    if existing_link is not None:
        raise HTTPException(409, "This rejected external report already has a linked nonconformity")
    if await db.scalar(select(Nonconformity.id).where(Nonconformity.nc_code == payload.nc_code).limit(1)):
        raise HTTPException(409, "Nonconformity code already exists")
    if payload.owner_id is not None:
        owner = await db.get(User, payload.owner_id, with_for_update=True)
        if owner is None or not owner.is_active:
            raise HTTPException(422, "Nonconformity owner must be an active laboratory user")
    nc = Nonconformity(
        nc_code=payload.nc_code, title=payload.title, description=payload.description,
        source="external_provider_report", task_id=task.id, sample_id=task.sample_id,
        immediate_action=payload.immediate_action, owner_id=payload.owner_id,
        due_at=payload.due_at, risk_level=payload.risk_level,
        risk_assessment=payload.risk_assessment, created_by=actor.id,
    )
    db.add(nc)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        if is_nonconformity_code_conflict(exc):
            raise HTTPException(409, "Nonconformity code already exists") from exc
        raise
    link = ExternalTestResultNonconformityLink(
        submission_id=submission.id, nonconformity_id=nc.id,
        rationale=payload.rationale, linked_by=actor.id,
    )
    db.add(link)
    db.add(NonconformityEvent(
        nonconformity_id=nc.id, event_type="external_provider_report_rejected",
        actor_id=actor.id,
        details={
            "submission_id": submission.id, "provider_id": submission.provider_id,
            "report_number": submission.report_number, "external_review_id": review.id,
            "external_review_notes": review.review_notes, "file_sha256": submission.file_sha256,
            "rationale": payload.rationale,
        },
    ))
    await db.flush()
    await write_audit(db, actor_user_id=actor.id,
        action="laboratory.external_test_result.nonconformity_create",
        entity_type="nonconformity", entity_id=str(nc.id),
        details={"submission_id": submission.id, "provider_id": submission.provider_id,
                 "task_id": task.id, "nonconformity_code": nc.nc_code})
    await db.commit()
    await db.refresh(nc)
    return {
        "nonconformity_id": nc.id, "nc_code": nc.nc_code, "submission_id": submission.id,
        "task_id": task.id, "sample_id": task.sample_id, "status": nc.status,
        "risk_level": nc.risk_level, "created_by": nc.created_by,
    }


@router.get("/external-results/{submission_id}/quality-traceability")
async def get_external_result_quality_traceability(
    submission_id: int,
    _: Annotated[User, Depends(require_permission("tasks.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    submission = await db.get(ExternalTestResultSubmission, submission_id)
    if submission is None:
        raise HTTPException(404, "External test result not found")
    file_item = await db.scalar(select(ExternalTestResultFile).where(
        ExternalTestResultFile.submission_id == submission.id
    ))
    storage_root = Path(settings.attachment_storage_root).expanduser().resolve() / "external-results"
    file_integrity_valid = verify_external_result_submission_file(
        submission=submission, file_item=file_item, storage_root=storage_root
    )
    link_rows = list((await db.scalars(select(ExternalTestResultNonconformityLink).where(
        ExternalTestResultNonconformityLink.submission_id == submission.id
    ).order_by(ExternalTestResultNonconformityLink.linked_at, ExternalTestResultNonconformityLink.id))).all())
    result = []
    for link in link_rows:
        nc = await db.get(Nonconformity, link.nonconformity_id)
        actions = list((await db.scalars(select(CAPAAction).where(
            CAPAAction.nonconformity_id == link.nonconformity_id
        ).order_by(CAPAAction.proposed_at, CAPAAction.id))).all())
        result.append({
            "link_id": link.id, "rationale": link.rationale, "linked_at": link.linked_at,
            "nonconformity": {
                "id": nc.id, "nc_code": nc.nc_code, "title": nc.title,
                "status": nc.status, "risk_level": nc.risk_level, "due_at": nc.due_at,
            },
            "capa_actions": [{
                "id": action.id, "action_type": action.action_type,
                "description": action.description, "status": action.status,
                "owner_id": action.owner_id, "due_at": action.due_at,
                "verification_outcome": action.verification_outcome,
            } for action in actions],
        })
    return {
        "submission_id": submission.id, "report_number": submission.report_number,
        "provider_id": submission.provider_id, "task_id": submission.task_id,
        "file": None if file_item is None else {
            "file_id": file_item.id, "file_name": file_item.file_name,
            "size_bytes": file_item.size_bytes, "sha256": file_item.sha256,
            "integrity_valid": file_integrity_valid,
            "uploaded_at": file_item.uploaded_at,
        },
        "nonconformities": result,
    }
