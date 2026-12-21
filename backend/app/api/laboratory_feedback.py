"""Internal trial feedback and defect registration with private screenshot storage."""
import hashlib
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.config import settings
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.laboratory_feedback import LaboratoryFeedback, LaboratoryFeedbackEvent, LaboratoryFeedbackScreenshot
from app.schemas_laboratory_feedback import (
    LaboratoryFeedbackCreate, LaboratoryFeedbackEventView, LaboratoryFeedbackScreenshotView,
    LaboratoryFeedbackTransition, LaboratoryFeedbackView,
)

router = APIRouter(prefix="/api/feedback", tags=["internal laboratory feedback"])
MAX_SCREENSHOT_BYTES = 10 * 1024 * 1024
_ALLOWED_MIME = {"image/png": (b"\x89PNG\r\n\x1a\n", ".png"),
                 "image/jpeg": (b"\xff\xd8\xff", (".jpg", ".jpeg")),
                 "image/webp": (b"RIFF", ".webp")}
_TRANSITIONS = {
    "submitted": {"triaged", "rejected"},
    "triaged": {"in_progress", "rejected"},
    "in_progress": {"resolved", "rejected"},
    "resolved": {"in_progress", "closed"},
    "closed": {"in_progress"},
    "rejected": {"triaged"},
}


def _permissions(actor: User) -> set[str]:
    return {permission for role in actor.roles for permission in (role.permissions or [])}


def _ensure_can_view(item: LaboratoryFeedback, actor: User) -> None:
    permissions = _permissions(actor)
    if "*" not in permissions and "laboratory.feedback.read" not in permissions and item.created_by != actor.id:
        raise HTTPException(404, "Feedback record not found")


def _validate_feedback_transition(current: str, target: str, notes: str | None) -> None:
    if target not in _TRANSITIONS.get(current, set()):
        raise HTTPException(409, f"Feedback cannot transition from {current} to {target}")
    if target in {"resolved", "closed", "rejected"} or (current in {"resolved", "closed", "rejected"} and target == "in_progress") or (current == "rejected" and target == "triaged"):
        if not notes or len(notes.strip()) < 10:
            raise HTTPException(422, "A reason of at least 10 characters is required for this state transition")


def _validate_screenshot(file_name: str, content_type: str, data: bytes) -> str:
    if not file_name or len(file_name) > 255 or Path(file_name).name != file_name or "/" in file_name or chr(92) in file_name or "\r" in file_name or "\n" in file_name:
        raise HTTPException(422, "Screenshot filename is invalid")
    if content_type not in _ALLOWED_MIME or len(data) <= 0 or len(data) > MAX_SCREENSHOT_BYTES:
        raise HTTPException(413 if len(data) > MAX_SCREENSHOT_BYTES else 422, "Screenshot must be a PNG, JPEG or WebP image no larger than 10 MiB")
    signature, extensions = _ALLOWED_MIME[content_type]
    if content_type == "image/webp":
        valid = data.startswith(signature) and len(data) >= 12 and data[8:12] == b"WEBP"
    else:
        valid = data.startswith(signature)
    extension = Path(file_name).suffix.lower()
    allowed_extensions = extensions if isinstance(extensions, tuple) else (extensions,)
    if not valid or extension not in allowed_extensions:
        raise HTTPException(422, "Screenshot content does not match its declared image type and filename")
    return extension


def _storage_root() -> Path:
    return Path(settings.attachment_storage_root).expanduser().resolve() / "feedback"


@router.post("", response_model=LaboratoryFeedbackView, status_code=201)
async def create_feedback(
    payload: LaboratoryFeedbackCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.feedback.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = LaboratoryFeedback(
        title=payload.title, description=payload.description, category=payload.category,
        severity=payload.severity, status="submitted", created_by=actor.id,
    )
    db.add(item)
    await db.flush()
    db.add(LaboratoryFeedbackEvent(
        feedback_id=item.id, actor_user_id=actor.id, event_type="created",
        from_status=None, to_status="submitted", note="问题反馈已登记",
    ))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.feedback.create",
                     entity_type="laboratory_feedback", entity_id=str(item.id),
                     details={"severity": item.severity, "category": item.category})
    await db.commit()
    await db.refresh(item)
    return item


@router.get("", response_model=list[LaboratoryFeedbackView])
async def list_feedback(
    actor: Annotated[User, Depends(require_permission("laboratory.feedback.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    status: str | None = Query(default=None, max_length=20),
    severity: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
):
    query = select(LaboratoryFeedback)
    permissions = _permissions(actor)
    if "*" not in permissions and "laboratory.feedback.read" not in permissions:
        query = query.where(LaboratoryFeedback.created_by == actor.id)
    if status:
        if status not in _TRANSITIONS and status != "submitted":
            raise HTTPException(422, "Unknown feedback status")
        query = query.where(LaboratoryFeedback.status == status)
    if severity:
        if severity not in {"critical", "high", "medium", "low"}:
            raise HTTPException(422, "Unknown feedback severity")
        query = query.where(LaboratoryFeedback.severity == severity)
    query = query.order_by(LaboratoryFeedback.created_at.desc(), LaboratoryFeedback.id.desc()).offset(offset).limit(limit)
    return list((await db.scalars(query)).all())


@router.get("/{feedback_id}", response_model=LaboratoryFeedbackView)
async def get_feedback(
    feedback_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.feedback.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(LaboratoryFeedback, feedback_id)
    if item is None:
        raise HTTPException(404, "Feedback record not found")
    _ensure_can_view(item, actor)
    return item


@router.get("/{feedback_id}/events", response_model=list[LaboratoryFeedbackEventView])
async def list_feedback_events(
    feedback_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.feedback.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(LaboratoryFeedback, feedback_id)
    if item is None:
        raise HTTPException(404, "Feedback record not found")
    _ensure_can_view(item, actor)
    return list((await db.scalars(select(LaboratoryFeedbackEvent).where(
        LaboratoryFeedbackEvent.feedback_id == feedback_id
    ).order_by(LaboratoryFeedbackEvent.created_at, LaboratoryFeedbackEvent.id))).all())


@router.get("/{feedback_id}/screenshots", response_model=list[LaboratoryFeedbackScreenshotView])
async def list_feedback_screenshots(
    feedback_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.feedback.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(LaboratoryFeedback, feedback_id)
    if item is None:
        raise HTTPException(404, "Feedback record not found")
    _ensure_can_view(item, actor)
    return list((await db.scalars(select(LaboratoryFeedbackScreenshot).where(
        LaboratoryFeedbackScreenshot.feedback_id == feedback_id
    ).order_by(LaboratoryFeedbackScreenshot.uploaded_at, LaboratoryFeedbackScreenshot.id))).all())


@router.post("/{feedback_id}/screenshots", response_model=LaboratoryFeedbackScreenshotView, status_code=201)
async def upload_feedback_screenshot(
    feedback_id: int,
    file: Annotated[UploadFile, File(...)],
    actor: Annotated[User, Depends(require_permission("laboratory.feedback.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(LaboratoryFeedback, feedback_id)
    if item is None:
        raise HTTPException(404, "Feedback record not found")
    _ensure_can_view(item, actor)
    if item.status in {"closed", "rejected"}:
        raise HTTPException(409, "Screenshots cannot be added to closed or rejected feedback")
    file_name = file.filename or ""
    content_type = (file.content_type or "").lower()
    data = await file.read(MAX_SCREENSHOT_BYTES + 1)
    _validate_screenshot(file_name, content_type, data)
    root = _storage_root()
    root.mkdir(parents=True, exist_ok=True)
    storage_key = uuid.uuid4().hex
    destination = root / storage_key
    digest = hashlib.sha256(data).hexdigest()
    try:
        with destination.open("xb") as output:
            output.write(data)
        screenshot = LaboratoryFeedbackScreenshot(
            feedback_id=item.id, storage_key=storage_key, file_name=file_name,
            content_type=content_type, size_bytes=len(data), sha256=digest, uploaded_by=actor.id,
        )
        db.add(screenshot)
        await db.flush()
        await write_audit(db, actor_user_id=actor.id, action="laboratory.feedback.screenshot_upload",
                         entity_type="laboratory_feedback_screenshot", entity_id=str(screenshot.id),
                         details={"feedback_id": item.id, "file_name": file_name,
                                  "size_bytes": len(data), "sha256": digest})
        await db.commit()
        await db.refresh(screenshot)
        return screenshot
    except Exception:
        destination.unlink(missing_ok=True)
        raise


@router.get("/{feedback_id}/screenshots/{screenshot_id}/download")
async def download_feedback_screenshot(
    feedback_id: int,
    screenshot_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.feedback.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(LaboratoryFeedback, feedback_id)
    if item is None:
        raise HTTPException(404, "Feedback record not found")
    _ensure_can_view(item, actor)
    screenshot = await db.scalar(select(LaboratoryFeedbackScreenshot).where(
        LaboratoryFeedbackScreenshot.id == screenshot_id,
        LaboratoryFeedbackScreenshot.feedback_id == feedback_id,
    ))
    if screenshot is None:
        raise HTTPException(404, "Screenshot not found")
    root = _storage_root().resolve()
    archived = (root / screenshot.storage_key).resolve()
    if archived.parent != root or not archived.is_file():
        raise HTTPException(404, "Archived screenshot file is unavailable")
    return FileResponse(archived, media_type=screenshot.content_type, filename=screenshot.file_name)


@router.post("/{feedback_id}/transition", response_model=LaboratoryFeedbackView)
async def transition_feedback(
    feedback_id: int,
    payload: LaboratoryFeedbackTransition,
    actor: Annotated[User, Depends(require_permission("laboratory.feedback.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(LaboratoryFeedback).where(
        LaboratoryFeedback.id == feedback_id
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Feedback record not found")
    _validate_feedback_transition(item.status, payload.status, payload.resolution_notes)
    if payload.assigned_to_user_id is not None:
        assignee = await db.get(User, payload.assigned_to_user_id)
        if assignee is None or not assignee.is_active:
            raise HTTPException(422, "Assigned user does not exist or is inactive")
        item.assigned_to_user_id = assignee.id
    from_status = item.status
    item.status = payload.status
    if payload.severity is not None:
        item.severity = payload.severity
    if payload.resolution_notes is not None:
        item.resolution_notes = payload.resolution_notes
    if payload.status == "resolved":
        item.resolved_at = datetime.now(timezone.utc)
    if payload.status == "closed":
        item.closed_at = datetime.now(timezone.utc)
    if payload.status == "in_progress" and from_status in {"resolved", "closed", "rejected"}:
        item.resolved_at = None
        item.closed_at = None
    item.updated_at = datetime.now(timezone.utc)
    db.add(LaboratoryFeedbackEvent(
        feedback_id=item.id, actor_user_id=actor.id, event_type="status_transition",
        from_status=from_status, to_status=payload.status, note=payload.resolution_notes,
    ))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.feedback.transition",
                     entity_type="laboratory_feedback", entity_id=str(item.id),
                     details={"from_status": from_status, "to_status": payload.status,
                              "severity": item.severity, "assigned_to_user_id": item.assigned_to_user_id})
    await db.commit()
    await db.refresh(item)
    return item
