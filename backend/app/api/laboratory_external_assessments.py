"""External accreditation, regulatory and customer assessment evidence."""
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.quality import Nonconformity
from app.models.laboratory_external_assessments import (
    LaboratoryExternalAssessment,
    LaboratoryExternalAssessmentEvent,
    LaboratoryExternalAssessmentFindingLink,
)

router = APIRouter(prefix="/api/laboratory/external-assessments", tags=["external assessments"])


class ExternalAssessmentFinding(BaseModel):
    finding_code: str = Field(min_length=1, max_length=80)
    classification: str = Field(pattern="^(conformity|observation|minor_nc|major_nc)$")
    requirement: str = Field(min_length=3, max_length=500)
    objective_evidence: str = Field(min_length=5, max_length=2000)
    description: str = Field(min_length=5, max_length=2000)

    @field_validator("finding_code", "requirement", "objective_evidence", "description", mode="before")
    @classmethod
    def trim_finding_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class ExternalAssessmentCreate(BaseModel):
    assessment_code: str = Field(min_length=3, max_length=80)
    assessment_type: str = Field(pattern="^(accreditation|regulatory|customer|other)$")
    assessing_organization: str = Field(min_length=2, max_length=240)
    assessment_reference: str | None = Field(default=None, max_length=160)
    assessment_date: datetime
    scope: str = Field(min_length=10, max_length=4000)
    criteria: str = Field(min_length=5, max_length=2000)
    outcome: str = Field(pattern="^(satisfactory|findings_raised|major_findings|suspended)$")
    summary: str = Field(min_length=10, max_length=4000)
    findings: list[ExternalAssessmentFinding] = Field(default_factory=list)

    @field_validator("assessment_date")
    @classmethod
    def require_aware_assessment_date(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("assessment_date must include a timezone")
        if value.astimezone(timezone.utc) > datetime.now(timezone.utc):
            raise ValueError("assessment_date cannot be in the future")
        return value

    @field_validator("assessment_code", "assessing_organization", "scope", "criteria", "summary", mode="before")
    @classmethod
    def trim_required_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("assessment_reference", mode="before")
    @classmethod
    def trim_reference(cls, value):
        return value.strip() or None if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_findings_and_outcome(self):
        codes = [item.finding_code.casefold() for item in self.findings]
        if len(codes) != len(set(codes)):
            raise ValueError("External assessment finding codes must be unique")
        has_nc = any(item.classification in {"minor_nc", "major_nc"} for item in self.findings)
        has_major = any(item.classification == "major_nc" for item in self.findings)
        if self.outcome == "satisfactory" and has_nc:
            raise ValueError("A satisfactory assessment cannot contain classified nonconformity findings")
        if self.outcome in {"findings_raised", "major_findings", "suspended"} and not self.findings:
            raise ValueError("An adverse external assessment outcome requires recorded findings")
        if self.outcome == "major_findings" and not has_major:
            raise ValueError("A major_findings outcome requires at least one major NC finding")
        return self


class ExternalAssessmentFindingLinkCreate(BaseModel):
    finding_code: str = Field(min_length=1, max_length=80)
    nonconformity_id: int = Field(gt=0)
    rationale: str = Field(min_length=20, max_length=4000)

    @field_validator("nonconformity_id", mode="before")
    @classmethod
    def reject_boolean_nc_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("nonconformity_id must be an integer")
        return value

    @field_validator("finding_code", "rationale", mode="before")
    @classmethod
    def trim_link_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class ExternalAssessmentView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    assessment_code: str
    assessment_type: str
    assessing_organization: str
    assessment_reference: str | None
    assessment_date: datetime
    scope: str
    criteria: str
    outcome: str
    summary: str
    findings: list
    created_by: int
    created_at: datetime


def _locked_assessment_query(assessment_id: int):
    return select(LaboratoryExternalAssessment).where(
        LaboratoryExternalAssessment.id == assessment_id
    ).with_for_update()


def _external_assessment_traceability(assessment, links: list) -> dict:
    links_by_code = {link.finding_code: link for link in links}
    items = []
    missing = []
    for finding in assessment.findings or []:
        code = finding.get("finding_code", "")
        link = links_by_code.get(code)
        required = finding.get("classification") in {"minor_nc", "major_nc"}
        if required and link is None:
            missing.append(code)
        items.append({
            **finding,
            "formal_nc_required": required,
            "nonconformity_id": link.nonconformity_id if link else None,
            "link_id": link.id if link else None,
            "traceability_status": "linked" if link else ("link_missing" if required else "not_required"),
        })
    return {
        "assessment_id": assessment.id,
        "assessment_code": assessment.assessment_code,
        "finding_count": len(items),
        "nonconformity_finding_count": sum(item["formal_nc_required"] for item in items),
        "missing_nc_link_count": len(missing),
        "missing_nc_finding_codes": missing,
        "traceability_status": "attention_required" if missing else "consistent",
        "items": items,
        "read_only": True,
    }


@router.post("", response_model=ExternalAssessmentView, status_code=201)
async def create_external_assessment(
    payload: ExternalAssessmentCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.external_assessments.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    code = payload.assessment_code.strip()
    if await db.scalar(select(LaboratoryExternalAssessment.id).where(
        LaboratoryExternalAssessment.assessment_code == code
    )):
        raise HTTPException(409, "External assessment code already exists")
    item = LaboratoryExternalAssessment(
        assessment_code=code,
        assessment_type=payload.assessment_type,
        assessing_organization=payload.assessing_organization,
        assessment_reference=payload.assessment_reference,
        assessment_date=payload.assessment_date,
        scope=payload.scope,
        criteria=payload.criteria,
        outcome=payload.outcome,
        summary=payload.summary,
        findings=[finding.model_dump() for finding in payload.findings],
        created_by=actor.id,
    )
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "External assessment code already exists") from exc
    db.add(LaboratoryExternalAssessmentEvent(
        assessment_id=item.id, event_type="recorded", actor_user_id=actor.id,
        notes="External assessment evidence recorded and frozen.",
        event_data={"finding_count": len(item.findings), "outcome": item.outcome},
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="laboratory.external_assessment.record",
        entity_type="laboratory_external_assessment", entity_id=str(item.id),
        details={"assessment_code": item.assessment_code, "assessment_type": item.assessment_type,
                 "outcome": item.outcome, "finding_count": len(item.findings)},
    )
    await db.commit()
    await db.refresh(item)
    return item


async def _load_complete_external_assessment_rows(
    db: AsyncSession, query, *, batch_size: int = 500
) -> list:
    if type(batch_size) is not int or not 1 <= batch_size <= 500:
        raise ValueError("External assessment page size must be between 1 and 500")
    rows = []
    offset = 0
    while True:
        page = list((await db.scalars(
            query.limit(batch_size).offset(offset)
        )).all())
        rows.extend(page)
        if len(page) < batch_size:
            return rows
        offset += len(page)


@router.get("", response_model=list[ExternalAssessmentView])
async def list_external_assessments(
    _: Annotated[User, Depends(require_permission("laboratory.external_assessments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    query = select(LaboratoryExternalAssessment).order_by(
        LaboratoryExternalAssessment.assessment_date.desc(),
        LaboratoryExternalAssessment.id.desc(),
    )
    return await _load_complete_external_assessment_rows(db, query)


@router.get("/paged")
async def list_external_assessments_paged(
    _: Annotated[User, Depends(require_permission("laboratory.external_assessments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Return a stable, count-aware page of external assessment evidence."""
    total = int(await db.scalar(
        select(func.count(LaboratoryExternalAssessment.id))
    ) or 0)
    items = list((await db.scalars(
        select(LaboratoryExternalAssessment)
        .order_by(
            LaboratoryExternalAssessment.assessment_date.desc(),
            LaboratoryExternalAssessment.id.desc(),
        )
        .offset(offset)
        .limit(limit)
    )).all())
    return {
        "items": items,
        "total": total,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < total,
    }


@router.post("/{assessment_id}/finding-links", status_code=201)
async def link_external_assessment_finding(
    assessment_id: int,
    payload: ExternalAssessmentFindingLinkCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.external_assessments.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    assessment = await db.scalar(_locked_assessment_query(assessment_id))
    if assessment is None:
        raise HTTPException(404, "External assessment not found")
    finding = next((
        item for item in (assessment.findings or [])
        if item.get("finding_code") == payload.finding_code
    ), None)
    if finding is None or finding.get("classification") not in {"minor_nc", "major_nc"}:
        raise HTTPException(422, "Only a classified nonconformity finding may link to a formal NC")
    nc = await db.get(Nonconformity, payload.nonconformity_id)
    if nc is None:
        raise HTTPException(404, "Linked nonconformity not found")
    if await db.scalar(select(LaboratoryExternalAssessmentFindingLink.id).where(
        LaboratoryExternalAssessmentFindingLink.assessment_id == assessment.id,
        LaboratoryExternalAssessmentFindingLink.finding_code == payload.finding_code,
    )):
        raise HTTPException(409, "External assessment finding is already linked")
    link = LaboratoryExternalAssessmentFindingLink(
        assessment_id=assessment.id, finding_code=payload.finding_code,
        nonconformity_id=nc.id, rationale=payload.rationale, linked_by=actor.id,
    )
    db.add(link)
    await db.flush()
    db.add(LaboratoryExternalAssessmentEvent(
        assessment_id=assessment.id, event_type="finding_linked", actor_user_id=actor.id,
        notes=payload.rationale,
        event_data={"finding_code": payload.finding_code, "nonconformity_id": nc.id, "link_id": link.id},
    ))
    await write_audit(
        db, actor_user_id=actor.id, action="laboratory.external_assessment.finding_link",
        entity_type="laboratory_external_assessment", entity_id=str(assessment.id),
        details={"finding_code": payload.finding_code, "nonconformity_id": nc.id, "link_id": link.id},
    )
    await db.commit()
    return {"link_id": link.id, "assessment_id": assessment.id, "finding_code": link.finding_code,
            "nonconformity_id": link.nonconformity_id, "linked_at": link.linked_at,
            "traceability_status": "linked"}


@router.get("/{assessment_id}/traceability")
async def external_assessment_traceability(
    assessment_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.external_assessments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    assessment = await db.get(LaboratoryExternalAssessment, assessment_id)
    if assessment is None:
        raise HTTPException(404, "External assessment not found")
    links = list((await db.scalars(
        select(LaboratoryExternalAssessmentFindingLink)
        .where(LaboratoryExternalAssessmentFindingLink.assessment_id == assessment.id)
        .order_by(LaboratoryExternalAssessmentFindingLink.id)
    )).all())
    return _external_assessment_traceability(assessment, links)


@router.get("/{assessment_id}/events")
async def list_external_assessment_events(
    assessment_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.external_assessments.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(LaboratoryExternalAssessment, assessment_id) is None:
        raise HTTPException(404, "External assessment not found")
    return list((await db.scalars(
        select(LaboratoryExternalAssessmentEvent)
        .where(LaboratoryExternalAssessmentEvent.assessment_id == assessment_id)
        .order_by(LaboratoryExternalAssessmentEvent.occurred_at, LaboratoryExternalAssessmentEvent.id)
    )).all())
