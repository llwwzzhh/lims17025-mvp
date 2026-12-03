"""Receipt, traceability and independent review of outsourced test reports."""
import re
from datetime import date, datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.core import TestTask
from app.models.laboratory_external_providers import LaboratoryExternalProvider, LaboratoryExternalProviderEvaluation
from app.models.external_test_results import ExternalTestResultSubmission, ExternalTestResultReview

router = APIRouter(prefix="/api/laboratory", tags=["external test results"])


def validate_external_result_hash(value: str) -> str:
    value = value.strip().lower()
    if not re.fullmatch(r"[0-9a-f]{64}", value):
        raise HTTPException(422, "file_sha256 must be a 64-character hexadecimal SHA-256 digest")
    return value


def validate_external_result_review(*, received_by: int, reviewer_id: int, decision: str, review_notes: str) -> None:
    if received_by == reviewer_id:
        raise HTTPException(403, "The person who received the external report cannot review it")
    if decision not in {"accepted", "rejected"}:
        raise HTTPException(422, "Review decision must be accepted or rejected")
    if not review_notes.strip():
        raise HTTPException(422, "Review notes are required")


async def _current_approved_provider(db: AsyncSession, provider_id: int):
    provider = await db.scalar(select(LaboratoryExternalProvider).where(
        LaboratoryExternalProvider.id == provider_id
    ).with_for_update())
    if provider is None or provider.status != "approved":
        raise HTTPException(409, "The assigned external provider is not currently approved")
    latest = await db.scalar(select(LaboratoryExternalProviderEvaluation).where(
        LaboratoryExternalProviderEvaluation.provider_id == provider_id
    ).order_by(LaboratoryExternalProviderEvaluation.evaluation_date.desc(), LaboratoryExternalProviderEvaluation.id.desc()).limit(1))
    if latest is None or latest.result != "acceptable":
        raise HTTPException(409, "A current acceptable provider evaluation is required")
    if latest.next_review_date and latest.next_review_date < date.today():
        raise HTTPException(409, "External provider evaluation is overdue")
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
    await _current_approved_provider(db, task.external_provider_id)
    report_date = payload.report_date
    if report_date.tzinfo is None:
        report_date = report_date.replace(tzinfo=timezone.utc)
    item = ExternalTestResultSubmission(
        task_id=task.id, provider_id=task.external_provider_id,
        **payload.model_dump(exclude={"report_date"}),
        report_date=report_date, received_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.external_test_result.receive",
        entity_type="external_test_result_submission", entity_id=str(item.id),
        details={"task_id": task.id, "provider_id": task.external_provider_id, "report_number": item.report_number, "file_sha256": item.file_sha256})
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
    validate_external_result_review(received_by=submission.received_by, reviewer_id=actor.id,
        decision=payload.decision, review_notes=payload.review_notes)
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
        details={"submission_id": submission.id, "decision": item.decision, "task_id": submission.task_id})
    await db.commit()
    await db.refresh(item)
    return item
