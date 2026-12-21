"""Controlled laboratory report template settings and report number allocation."""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.laboratory_report_settings import LaboratoryReportSettings, LaboratoryReportCodeCounter
from app.schemas_report_settings import LaboratoryReportSettingsUpdate, LaboratoryReportSettingsView, ReportCodePreview

router = APIRouter(prefix="/api/report-settings", tags=["laboratory report template settings"])


def _format_report_code(pattern: str, prefix: str, sequence: int, at: datetime) -> str:
    return pattern.format(prefix=prefix, YYYY=at.strftime("%Y"), YY=at.strftime("%y"),
                          MM=at.strftime("%m"), DD=at.strftime("%d"), sequence=sequence)


@router.get("", response_model=LaboratoryReportSettingsView)
async def get_report_settings(
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.get(LaboratoryReportSettings, 1)
    if item is None:
        item = LaboratoryReportSettings(id=1)
        db.add(item)
        await db.flush()
        await db.commit()
        await db.refresh(item)
    return item


@router.put("", response_model=LaboratoryReportSettingsView)
async def update_report_settings(
    payload: LaboratoryReportSettingsUpdate,
    actor: Annotated[User, Depends(require_permission("reports.settings.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(LaboratoryReportSettings).where(
        LaboratoryReportSettings.id == 1
    ).with_for_update())
    if item is None:
        item = LaboratoryReportSettings(id=1, updated_by=actor.id)
        db.add(item)
    for key, value in payload.model_dump().items():
        setattr(item, key, value)
    item.updated_by = actor.id
    item.updated_at = datetime.now(timezone.utc)
    await write_audit(
        db, actor_user_id=actor.id, action="reports.template_settings.update",
        entity_type="laboratory_report_settings", entity_id="1",
        details={"report_code_prefix": item.report_code_prefix,
                 "report_code_pattern": item.report_code_pattern,
                 "accreditation_mark_placeholder_enabled": item.accreditation_mark_placeholder_enabled},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/next-code", response_model=ReportCodePreview)
async def allocate_next_report_code(
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    settings = await db.get(LaboratoryReportSettings, 1)
    if settings is None:
        settings = LaboratoryReportSettings(id=1)
        db.add(settings)
        await db.flush()
    counter = await db.scalar(select(LaboratoryReportCodeCounter).where(
        LaboratoryReportCodeCounter.id == 1
    ).with_for_update())
    if counter is None:
        counter = LaboratoryReportCodeCounter(id=1, next_sequence=1)
        db.add(counter)
        await db.flush()
    sequence = counter.next_sequence
    if sequence < 1:
        raise HTTPException(409, "Report number sequence is invalid")
    counter.next_sequence = sequence + 1
    counter.updated_at = datetime.now(timezone.utc)
    now = datetime.now(timezone.utc)
    code = _format_report_code(settings.report_code_pattern, settings.report_code_prefix, sequence, now)
    await write_audit(
        db, actor_user_id=actor.id, action="reports.number.allocate",
        entity_type="laboratory_report_code_counter", entity_id="1",
        details={"report_code": code, "sequence": sequence, "pattern": settings.report_code_pattern},
    )
    await db.commit()
    return ReportCodePreview(report_code=code, sequence=sequence, generated_at=now)
