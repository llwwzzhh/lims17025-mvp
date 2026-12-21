"""PT/ILC planning, result submission, evaluation and NC traceability."""
import hashlib
import math
import uuid
from pathlib import Path
from datetime import datetime, timedelta, timezone
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, File, Form, UploadFile, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.config import settings
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import User
from app.models.quality import Nonconformity
from app.models.laboratory_proficiency_testing import (
    ProficiencyTestingProgram, ProficiencyTestingSubmission,
    ProficiencyTestingEvaluation, ProficiencyTestingReview, ProficiencyTestingEvent, ProficiencyTestingNCLink,
    ProficiencyTestingEvidenceFile, ProficiencyTestingItem, ProficiencyTestingSample,
)

router = APIRouter(prefix="/api/laboratory/proficiency-testing", tags=["PT/ILC"])


async def _load_complete_ptilc_programs(db: AsyncSession, query, batch_size: int = 500):
    """Load every PT/ILC program while keeping database reads bounded."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)

def _evaluate_z_score(result_value: float, assigned_value: float, proficiency_sd: float, criteria: dict) -> tuple[float, str]:
    if not all(math.isfinite(value) for value in (result_value, assigned_value, proficiency_sd)) or proficiency_sd <= 0:
        raise ValueError("PT/ILC numeric values must be finite and proficiency SD must be positive")
    bands = criteria.get("z_score_bands")
    satisfactory = bands.get("satisfactory") if isinstance(bands, dict) else None
    warning = bands.get("warning") if isinstance(bands, dict) else None
    if (not isinstance(satisfactory, (int, float)) or isinstance(satisfactory, bool)
        or not isinstance(warning, (int, float)) or isinstance(warning, bool)
        or not math.isfinite(satisfactory) or not math.isfinite(warning)
        or satisfactory <= 0 or warning <= satisfactory):
        raise ValueError("Provider z_score_bands must define finite positive increasing thresholds")
    score = (result_value - assigned_value) / proficiency_sd
    outcome = "satisfactory" if abs(score) <= satisfactory else ("warning" if abs(score) < warning else "unsatisfactory")
    return score, outcome

def _evaluate_en_score(result_value: float, assigned_value: float, lab_expanded_uncertainty: float,
    provider_expanded_uncertainty: float, common_coverage_factor: float, criteria: dict) -> tuple[float, str]:
    values = (result_value, assigned_value, lab_expanded_uncertainty,
        provider_expanded_uncertainty, common_coverage_factor)
    if not all(math.isfinite(value) for value in values):
        raise ValueError("PT/ILC En-score inputs must be finite")
    if lab_expanded_uncertainty <= 0 or provider_expanded_uncertainty <= 0 or common_coverage_factor <= 0:
        raise ValueError("PT/ILC expanded uncertainties and common coverage factor must be positive")
    bands = criteria.get("en_score_bands")
    satisfactory = bands.get("satisfactory") if isinstance(bands, dict) else None
    warning = bands.get("warning") if isinstance(bands, dict) else None
    if (not isinstance(satisfactory, (int, float)) or isinstance(satisfactory, bool)
        or not isinstance(warning, (int, float)) or isinstance(warning, bool)
        or not math.isfinite(satisfactory) or not math.isfinite(warning)
        or satisfactory <= 0 or warning <= satisfactory):
        raise ValueError("Provider en_score_bands must define finite positive increasing thresholds")
    combined_expanded_uncertainty = math.sqrt(
        lab_expanded_uncertainty ** 2 + provider_expanded_uncertainty ** 2
    )
    if not math.isfinite(combined_expanded_uncertainty) or combined_expanded_uncertainty <= 0:
        raise ValueError("Combined expanded uncertainty is invalid")
    score = (result_value - assigned_value) / combined_expanded_uncertainty
    outcome = "satisfactory" if abs(score) <= satisfactory else ("warning" if abs(score) < warning else "unsatisfactory")
    return score, outcome


class ProgramCreate(BaseModel):
    program_code: str = Field(min_length=3, max_length=80)
    program_type: str = Field(pattern="^(pt|ilc)$")
    provider_name: str = Field(min_length=2, max_length=240)
    round_reference: str = Field(min_length=1, max_length=160)
    product_family: str = Field(min_length=2, max_length=160)
    test_stage: str = Field(pattern="^(final|reliability|fa|electrical|package|other)$")
    measurand: str = Field(min_length=2, max_length=240)
    method_reference: str = Field(min_length=2, max_length=240)
    planned_at: datetime
    due_at: datetime
    evaluation_criteria: dict
    risk_level: str = Field(pattern="^(low|medium|high)$")
    participation_rationale: str = Field(min_length=20, max_length=3000)
    participation_frequency_months: int = Field(ge=1, le=60)
    interim_monitoring_plan: str = Field(min_length=20, max_length=3000)
    strategy_review_due_at: datetime
    notes: str = Field(min_length=5, max_length=3000)
    @model_validator(mode="after")
    def dates(self):
        for value in (self.planned_at, self.due_at, self.strategy_review_due_at):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("PT/ILC dates must include timezone")
        if (self.due_at <= self.planned_at or self.strategy_review_due_at <= self.planned_at
            or self.strategy_review_due_at <= datetime.now(timezone.utc) or not self.evaluation_criteria):
            raise ValueError("Due date and provider criteria are required")
        supported_methods = ("z_score_bands", "en_score_bands")
        configured_methods = [key for key in supported_methods if key in self.evaluation_criteria]
        if not configured_methods:
            raise ValueError("Provider must define z_score_bands and/or en_score_bands")
        for method_key in configured_methods:
            bands = self.evaluation_criteria.get(method_key)
            if not isinstance(bands, dict):
                raise ValueError(f"Provider {method_key} must be an object")
            satisfactory, warning = bands.get("satisfactory"), bands.get("warning")
            if (not isinstance(satisfactory, (int, float)) or isinstance(satisfactory, bool)
                or not isinstance(warning, (int, float)) or isinstance(warning, bool)
                or not math.isfinite(satisfactory) or not math.isfinite(warning)
                or satisfactory <= 0 or warning <= satisfactory):
                raise ValueError(f"Provider {method_key} must define finite positive increasing thresholds")
        return self

class SubmissionCreate(BaseModel):
    result_value: float
    result_unit: str = Field(min_length=1, max_length=80)
    evidence_file_id: int = Field(gt=0)
    result_note: str = Field(min_length=5, max_length=3000)

    @field_validator("result_unit")
    @classmethod
    def result_unit_normalized(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Result unit is required")
        return value

    @field_validator("result_value", mode="before")
    @classmethod
    def reject_boolean_result(cls, value):
        if isinstance(value, bool):
            raise ValueError("Boolean values are not valid PT/ILC measurement results")
        return value

    @field_validator("result_value")
    @classmethod
    def finite(cls, value):
        if not math.isfinite(value):
            raise ValueError("Result must be finite")
        return value

class EvaluationCreate(BaseModel):
    submission_id: int = Field(gt=0)
    assigned_value: float
    assigned_unit: str = Field(min_length=1, max_length=80)
    evaluation_method: str = Field(default="z_score", pattern="^(z_score|en_score)$")
    proficiency_sd: float | None = Field(default=None, gt=0)
    lab_expanded_uncertainty: float | None = Field(default=None, gt=0)
    provider_expanded_uncertainty: float | None = Field(default=None, gt=0)
    common_coverage_factor: float | None = Field(default=None, gt=0)

    @field_validator("assigned_unit")
    @classmethod
    def assigned_unit_normalized(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Provider assigned-value unit is required")
        return value

    @field_validator("assigned_value", "proficiency_sd", "lab_expanded_uncertainty",
        "provider_expanded_uncertainty", "common_coverage_factor", mode="before")
    @classmethod
    def reject_boolean_numeric_inputs(cls, value):
        if isinstance(value, bool):
            raise ValueError("Boolean values are not valid PT/ILC evaluation inputs")
        return value

    @field_validator("assigned_value", "proficiency_sd", "lab_expanded_uncertainty",
        "provider_expanded_uncertainty", "common_coverage_factor")
    @classmethod
    def numeric_finite(cls, value):
        if value is not None and not math.isfinite(value):
            raise ValueError("PT/ILC evaluation values must be finite")
        return value

    @model_validator(mode="after")
    def method_inputs(self):
        uncertainty_values = (self.lab_expanded_uncertainty,
            self.provider_expanded_uncertainty, self.common_coverage_factor)
        if self.evaluation_method == "z_score":
            if self.proficiency_sd is None or any(value is not None for value in uncertainty_values):
                raise ValueError("z_score requires proficiency_sd and does not accept En-score uncertainty inputs")
        elif self.proficiency_sd is not None or any(value is None for value in uncertainty_values):
            raise ValueError("en_score requires both expanded uncertainties and a common coverage factor, without proficiency_sd")
        return self


class SubmissionCorrectionCreate(BaseModel):
    result_value: float
    result_unit: str = Field(min_length=1, max_length=80)
    evidence_file_id: int = Field(gt=0)
    result_note: str = Field(min_length=5, max_length=3000)
    correction_reason: str = Field(min_length=20, max_length=3000)

    @field_validator("result_value", mode="before")
    @classmethod
    def reject_boolean_result(cls, value):
        if isinstance(value, bool):
            raise ValueError("Boolean values are not valid PT/ILC measurement results")
        return value

    @field_validator("result_value")
    @classmethod
    def finite(cls, value):
        if not math.isfinite(value):
            raise ValueError("Corrected result must be finite")
        return value

    @field_validator("result_unit")
    @classmethod
    def result_unit_normalized(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Corrected result unit is required")
        return value


class ReviewCreate(BaseModel):
    review_notes: str = Field(min_length=10, max_length=3000)

class NCLinkCreate(BaseModel):
    nonconformity_id: int = Field(gt=0)
    rationale: str = Field(min_length=20, max_length=3000)

class ProgramClose(BaseModel):
    closure_reason: str = Field(min_length=20, max_length=3000)

class ProviderReportCreate(BaseModel):
    evidence_file_id: int = Field(gt=0)
    report_reference: str = Field(min_length=2, max_length=160)
    issued_at: datetime
    notes: str = Field(min_length=10, max_length=3000)

    @field_validator("issued_at")
    @classmethod
    def issued_at_timezone(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Provider report issue date must include timezone")
        return value

class StrategyReviewCreate(BaseModel):
    risk_level: str = Field(pattern="^(low|medium|high)$")
    participation_rationale: str = Field(min_length=20, max_length=3000)
    participation_frequency_months: int = Field(ge=1, le=60)
    interim_monitoring_plan: str = Field(min_length=20, max_length=3000)
    strategy_review_due_at: datetime
    review_notes: str = Field(min_length=10, max_length=3000)

    @field_validator("strategy_review_due_at")
    @classmethod
    def review_due_timezone(cls, value):
        if value.tzinfo is None or value.utcoffset() is None or value <= datetime.now(timezone.utc):
            raise ValueError("Strategy review due date must be timezone-aware and in the future")
        return value

class ProgramView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    program_code: str
    program_type: str
    provider_name: str
    round_reference: str
    product_family: str
    test_stage: str
    measurand: str
    method_reference: str
    planned_at: datetime
    due_at: datetime
    evaluation_criteria: dict
    risk_level: str | None
    participation_rationale: str | None
    participation_frequency_months: int | None
    interim_monitoring_plan: str | None
    strategy_review_due_at: datetime | None
    notes: str
    status: str
    created_by: int
    created_at: datetime


class PTILCItemCreate(BaseModel):
    item_code: str = Field(min_length=1, max_length=80)
    measurand: str = Field(min_length=2, max_length=240)
    method_reference: str = Field(min_length=2, max_length=240)
    result_type: str = Field(default="numeric", pattern="^(numeric|qualitative)$")
    result_unit: str | None = Field(default=None, max_length=80)
    evaluation_criteria: dict

    @field_validator("item_code", "measurand", "method_reference")
    @classmethod
    def normalize_item_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("PT/ILC item text is required")
        return value

    @field_validator("result_unit")
    @classmethod
    def normalize_item_unit(cls, value):
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def item_rules(self):
        if not self.evaluation_criteria:
            raise ValueError("Provider-defined item evaluation criteria are required")
        if self.result_type == "numeric" and not self.result_unit:
            raise ValueError("Numeric item requires a result unit")
        if self.result_type == "qualitative" and self.result_unit is not None:
            raise ValueError("Qualitative item must not have a numeric unit")
        if self.result_type == "qualitative":
            categories = self.evaluation_criteria.get("qualitative_categories")
            expected = self.evaluation_criteria.get("expected_category")
            if (not isinstance(categories, list) or not categories
                or any(not isinstance(x, str) or not x.strip() for x in categories)
                or len({x.strip() for x in categories}) != len(categories)
                or not isinstance(expected, str) or expected not in [x.strip() for x in categories]):
                raise ValueError("Qualitative criteria must define unique categories and an expected_category")
        return self

class PTILCSampleCreate(BaseModel):
    sample_code: str = Field(min_length=1, max_length=100)
    product_family: str = Field(min_length=1, max_length=160)
    sample_description: str = Field(min_length=5, max_length=3000)
    received_at: datetime | None = None

    @field_validator("sample_code", "product_family", "sample_description")
    @classmethod
    def normalize_sample_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("PT/ILC sample text is required")
        return value

    @field_validator("received_at")
    @classmethod
    def received_timezone(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("Sample received date must include timezone")
        return value

@router.post("", response_model=ProgramView, status_code=201)
async def create_program(payload: ProgramCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    item = ProficiencyTestingProgram(**payload.model_dump(), created_by=actor.id)
    db.add(item)
    try:
        await db.flush()
        db.add(ProficiencyTestingEvent(program_id=item.id, event_type="planned", actor_user_id=actor.id,
            notes="PT/ILC round planned.", event_data={"program_code": item.program_code,
                "risk_level": item.risk_level,
                "participation_rationale": item.participation_rationale,
                "participation_frequency_months": item.participation_frequency_months,
                "interim_monitoring_plan": item.interim_monitoring_plan,
                "strategy_review_due_at": item.strategy_review_due_at.isoformat()}))
        await write_audit(db, actor_user_id=actor.id, action="laboratory.pt_ilc.plan",
            entity_type="proficiency_testing_program", entity_id=str(item.id),
            details={"program_code": item.program_code, "program_type": item.program_type,
                "risk_level": item.risk_level,
                "participation_frequency_months": item.participation_frequency_months,
                "strategy_review_due_at": item.strategy_review_due_at.isoformat()})
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "PT/ILC program code already exists") from exc
    await db.refresh(item)
    return item


@router.post("/{program_id}/items", status_code=201)
async def create_ptilc_item(program_id: int, payload: PTILCItemCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    program = await db.scalar(select(ProficiencyTestingProgram).where(
        ProficiencyTestingProgram.id == program_id).with_for_update())
    if program is None:
        raise HTTPException(404, "PT/ILC program not found")
    if program.status not in {"planned", "in_progress"}:
        raise HTTPException(409, "PT/ILC items can only be configured before result submission")
    item = ProficiencyTestingItem(program_id=program_id, created_by=actor.id, **payload.model_dump())
    db.add(item)
    await db.flush()
    db.add(ProficiencyTestingEvent(program_id=program_id, event_type="item_configured",
        actor_user_id=actor.id, notes="PT/ILC measurand item configured.",
        event_data={"item_id": item.id, "item_code": item.item_code, "result_type": item.result_type,
            "measurand": item.measurand, "method_reference": item.method_reference,
            "result_unit": item.result_unit, "evaluation_criteria": item.evaluation_criteria}))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.pt_ilc.item_configure",
        entity_type="proficiency_testing_program", entity_id=str(program_id),
        details={"item_id": item.id, "item_code": item.item_code, "result_type": item.result_type})
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "PT/ILC item code already exists in this round") from exc
    await db.refresh(item)
    return {"id": item.id, "program_id": item.program_id, "item_code": item.item_code,
        "measurand": item.measurand, "method_reference": item.method_reference,
        "result_type": item.result_type, "result_unit": item.result_unit,
        "evaluation_criteria": item.evaluation_criteria, "created_by": item.created_by,
        "created_at": item.created_at}

@router.get("/{program_id}/items")
async def list_ptilc_items(program_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.pt_ilc.read"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    if not await db.scalar(select(ProficiencyTestingProgram.id).where(ProficiencyTestingProgram.id == program_id)):
        raise HTTPException(404, "PT/ILC program not found")
    rows = list((await db.scalars(select(ProficiencyTestingItem).where(
        ProficiencyTestingItem.program_id == program_id).order_by(ProficiencyTestingItem.id))).all())
    return [{"id": x.id, "program_id": x.program_id, "item_code": x.item_code,
        "measurand": x.measurand, "method_reference": x.method_reference,
        "result_type": x.result_type, "result_unit": x.result_unit,
        "evaluation_criteria": x.evaluation_criteria, "created_by": x.created_by,
        "created_at": x.created_at} for x in rows]

@router.post("/{program_id}/samples", status_code=201)
async def create_ptilc_sample(program_id: int, payload: PTILCSampleCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    program = await db.scalar(select(ProficiencyTestingProgram).where(
        ProficiencyTestingProgram.id == program_id).with_for_update())
    if program is None:
        raise HTTPException(404, "PT/ILC program not found")
    if program.status not in {"planned", "in_progress"}:
        raise HTTPException(409, "PT/ILC samples can only be configured before result submission")
    sample = ProficiencyTestingSample(program_id=program_id, created_by=actor.id, **payload.model_dump())
    db.add(sample)
    await db.flush()
    db.add(ProficiencyTestingEvent(program_id=program_id, event_type="sample_registered",
        actor_user_id=actor.id, notes="PT/ILC sample registered.",
        event_data={"sample_id": sample.id, "sample_code": sample.sample_code,
            "product_family": sample.product_family,
            "received_at": sample.received_at.isoformat() if sample.received_at else None}))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.pt_ilc.sample_register",
        entity_type="proficiency_testing_program", entity_id=str(program_id),
        details={"sample_id": sample.id, "sample_code": sample.sample_code})
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "PT/ILC sample code already exists in this round") from exc
    await db.refresh(sample)
    return {"id": sample.id, "program_id": sample.program_id, "sample_code": sample.sample_code,
        "product_family": sample.product_family, "sample_description": sample.sample_description,
        "received_at": sample.received_at, "created_by": sample.created_by, "created_at": sample.created_at}

@router.get("/{program_id}/samples")
async def list_ptilc_samples(program_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.pt_ilc.read"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    if not await db.scalar(select(ProficiencyTestingProgram.id).where(ProficiencyTestingProgram.id == program_id)):
        raise HTTPException(404, "PT/ILC program not found")
    rows = list((await db.scalars(select(ProficiencyTestingSample).where(
        ProficiencyTestingSample.program_id == program_id).order_by(ProficiencyTestingSample.id))).all())
    return [{"id": x.id, "program_id": x.program_id, "sample_code": x.sample_code,
        "product_family": x.product_family, "sample_description": x.sample_description,
        "received_at": x.received_at, "created_by": x.created_by, "created_at": x.created_at} for x in rows]

@router.get("/paged")
async def list_programs_paged(
    _: Annotated[User, Depends(require_permission("laboratory.pt_ilc.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Return a stable page of PT/ILC programs while preserving the full register count."""
    total = await db.scalar(select(func.count(ProficiencyTestingProgram.id)))
    items = list((await db.scalars(
        select(ProficiencyTestingProgram).order_by(
            ProficiencyTestingProgram.planned_at.desc(),
            ProficiencyTestingProgram.id.desc(),
        ).offset(offset).limit(limit)
    )).all())
    return {"items": items, "total": total or 0, "limit": limit, "offset": offset,
            "has_more": offset + len(items) < (total or 0)}


@router.get("", response_model=list[ProgramView])
async def list_programs(_: Annotated[User, Depends(require_permission("laboratory.pt_ilc.read"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    return await _load_complete_ptilc_programs(db, select(ProficiencyTestingProgram).order_by(
        ProficiencyTestingProgram.planned_at.desc(), ProficiencyTestingProgram.id.desc()))

def _ptilc_evidence_root() -> Path:
    return Path(settings.attachment_storage_root).expanduser().resolve() / "pt-ilc"


def _verify_ptilc_evidence_file(item: ProficiencyTestingEvidenceFile, storage_root: Path) -> bool:
    try:
        root = storage_root.expanduser().resolve()
        archived = (root / item.storage_key).resolve()
        if archived.parent != root or not archived.is_file() or archived.stat().st_size != item.size_bytes:
            return False
        digest = hashlib.sha256()
        with archived.open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest() == item.sha256
    except (OSError, ValueError, TypeError):
        return False


@router.post("/{program_id}/evidence-files", status_code=201)
async def upload_ptilc_evidence_file(program_id: int, file: Annotated[UploadFile, File(...)],
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.submit"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    evidence_type: Annotated[str, Form()] = "result_source"):
    program = await db.scalar(select(ProficiencyTestingProgram).where(
        ProficiencyTestingProgram.id == program_id).with_for_update())
    if program is None:
        raise HTTPException(404, "PT/ILC program not found")
    if evidence_type not in {"result_source", "correction_source", "provider_report"}:
        raise HTTPException(422, "Unsupported PT/ILC evidence type")
    if evidence_type == "provider_report":
        pass
    elif evidence_type == "result_source":
        if program.status not in {"planned", "in_progress"} or datetime.now(timezone.utc) > program.due_at:
            raise HTTPException(409, "PT/ILC round is not accepting initial result evidence")
    elif program.status not in {"submitted", "evaluated"}:
        raise HTTPException(409, "PT/ILC round is not accepting correction evidence")
    filename = file.filename or ""
    suffix = Path(filename).suffix.lower()
    if (not filename or len(filename) > 240 or Path(filename).name != filename
        or "/" in filename or chr(92) in filename or suffix not in {".pdf", ".csv", ".xls", ".xlsx"}):
        raise HTTPException(422, "Only plain-named PDF, CSV, XLS or XLSX evidence files are accepted")
    root = _ptilc_evidence_root()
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
                    raise HTTPException(413, "PT/ILC evidence exceeds configured attachment size limit")
                digest.update(chunk)
                output.write(chunk)
        if size_bytes == 0:
            raise HTTPException(422, "PT/ILC evidence file is empty")
        with destination.open("rb") as source:
            signature = source.read(8)
        if suffix == ".pdf" and not signature.startswith(b"%PDF-"):
            raise HTTPException(422, "Evidence file does not contain a PDF signature")
        if suffix == ".xlsx" and not signature.startswith(b"PK"):
            raise HTTPException(422, "XLSX evidence must be a ZIP-based Office Open XML file")
        if suffix == ".xls" and not signature.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            raise HTTPException(422, "XLS evidence must use the legacy OLE compound-file signature")
        if suffix == ".csv":
            try:
                with destination.open("r", encoding="utf-8-sig") as source:
                    source.read(4096)
            except UnicodeDecodeError as exc:
                raise HTTPException(422, "CSV evidence must be UTF-8 encoded") from exc
        content_type = {
            ".pdf": "application/pdf",
            ".csv": "text/csv",
            ".xls": "application/vnd.ms-excel",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        }[suffix]
        item = ProficiencyTestingEvidenceFile(program_id=program_id, storage_key=storage_key,
            file_name=filename, content_type=content_type, size_bytes=size_bytes,
            sha256=digest.hexdigest(), evidence_type=evidence_type, uploaded_by=actor.id)
        db.add(item)
        await db.flush()
        db.add(ProficiencyTestingEvent(program_id=program_id, event_type="evidence_file_uploaded",
            actor_user_id=actor.id, notes="Original PT/ILC evidence file archived with server-calculated SHA-256.",
            event_data={"evidence_file_id": item.id, "sha256": item.sha256, "file_name": item.file_name,
                        "evidence_type": item.evidence_type}))
        await write_audit(db, actor_user_id=actor.id, action="laboratory.pt_ilc.evidence_upload",
            entity_type="proficiency_testing_evidence_file", entity_id=str(item.id),
            details={"program_id": program_id, "file_name": filename, "size_bytes": size_bytes, "sha256": item.sha256})
        await db.commit()
        committed = True
        await db.refresh(item)
        return {"id": item.id, "program_id": item.program_id, "file_name": item.file_name,
            "size_bytes": item.size_bytes, "sha256": item.sha256, "evidence_type": item.evidence_type,
            "uploaded_at": item.uploaded_at}
    except Exception:
        if not committed:
            await db.rollback()
            destination.unlink(missing_ok=True)
        raise
    finally:
        await file.close()


@router.get("/{program_id}/evidence-files/{file_id}")
async def download_ptilc_evidence_file(program_id: int, file_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.read"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.scalar(select(ProficiencyTestingEvidenceFile).where(
        ProficiencyTestingEvidenceFile.id == file_id,
        ProficiencyTestingEvidenceFile.program_id == program_id))
    if item is None:
        raise HTTPException(404, "PT/ILC evidence file not found")
    root = _ptilc_evidence_root()
    archived = (root / item.storage_key).resolve()
    if not _verify_ptilc_evidence_file(item, root):
        raise HTTPException(410, "PT/ILC archived evidence is unavailable or failed SHA-256 verification")
    await write_audit(db, actor_user_id=actor.id, action="laboratory.pt_ilc.evidence_download",
        entity_type="proficiency_testing_evidence_file", entity_id=str(item.id),
        details={"program_id": program_id, "filename": item.file_name, "content_type": item.content_type, "size_bytes": item.size_bytes, "sha256": item.sha256})
    await db.commit()
    return FileResponse(archived, media_type=item.content_type, filename=item.file_name)


@router.post("/{program_id}/submissions", status_code=201)
async def submit_result(program_id: int, payload: SubmissionCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.submit"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    program = await db.scalar(select(ProficiencyTestingProgram).where(
        ProficiencyTestingProgram.id == program_id).with_for_update())
    if not program: raise HTTPException(404, "PT/ILC program not found")
    if program.status not in {"planned", "in_progress"}: raise HTTPException(409, "Program is not accepting results")
    if datetime.now(timezone.utc) > program.due_at: raise HTTPException(409, "Submission deadline has passed")
    existing = await db.scalar(select(ProficiencyTestingSubmission.id).where(
        ProficiencyTestingSubmission.program_id == program_id))
    if existing: raise HTTPException(409, "A result has already been submitted; use a governed correction workflow")
    evidence_file = await db.scalar(select(ProficiencyTestingEvidenceFile).where(
        ProficiencyTestingEvidenceFile.id == payload.evidence_file_id,
        ProficiencyTestingEvidenceFile.program_id == program_id))
    if evidence_file is None or evidence_file.evidence_type != "result_source":
        raise HTTPException(422, "Select an archived result-source file belonging to this PT/ILC round")
    if not _verify_ptilc_evidence_file(evidence_file, _ptilc_evidence_root()):
        raise HTTPException(409, "Archived PT/ILC evidence failed SHA-256 verification")
    item = ProficiencyTestingSubmission(program_id=program_id, submitted_by=actor.id,
        evidence_filename=evidence_file.file_name, evidence_sha256=evidence_file.sha256,
        evidence_reference=f"ptilc-evidence:{evidence_file.id}",
        evidence_file_id=evidence_file.id, result_value=payload.result_value,
        result_unit=payload.result_unit, result_note=payload.result_note)
    db.add(item)
    program.status = "submitted"
    db.add(ProficiencyTestingEvent(program_id=program_id, event_type="result_submitted",
        actor_user_id=actor.id, notes="PT/ILC result submitted with source evidence digest.",
        event_data={"submission_sha256": item.evidence_sha256, "filename": item.evidence_filename}))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.pt_ilc.submit",
        entity_type="proficiency_testing_program", entity_id=str(program_id),
        details={"evidence_sha256": item.evidence_sha256})
    await db.commit()
    await db.refresh(item)
    return {"id": item.id, "program_id": program_id, "submitted_at": item.submitted_at,
        "evidence_sha256": item.evidence_sha256, "status": program.status}

@router.post("/{program_id}/submissions/{submission_id}/corrections", status_code=201)
async def correct_result(program_id: int, submission_id: int, payload: SubmissionCorrectionCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.submit"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    program = await db.scalar(select(ProficiencyTestingProgram).where(
        ProficiencyTestingProgram.id == program_id).with_for_update())
    if program is None:
        raise HTTPException(404, "PT/ILC program not found")
    if program.status not in {"submitted", "evaluated"}:
        raise HTTPException(409, "Only a submitted or evaluated, non-closed PT/ILC result can be corrected")
    prior = await db.scalar(select(ProficiencyTestingSubmission).where(
        ProficiencyTestingSubmission.id == submission_id,
        ProficiencyTestingSubmission.program_id == program_id).with_for_update())
    if prior is None:
        raise HTTPException(404, "PT/ILC submission not found")
    if payload.result_unit != prior.result_unit:
        raise HTTPException(422, "A corrected result must retain the original submission unit; create a separately governed PT/ILC round for a different measurand unit")
    successor = await db.scalar(select(ProficiencyTestingSubmission.id).where(
        ProficiencyTestingSubmission.supersedes_submission_id == prior.id))
    if successor is not None:
        raise HTTPException(409, "This submission has already been superseded; correct the latest version")
    evidence_file = await db.scalar(select(ProficiencyTestingEvidenceFile).where(
        ProficiencyTestingEvidenceFile.id == payload.evidence_file_id,
        ProficiencyTestingEvidenceFile.program_id == program_id))
    if (evidence_file is None or evidence_file.evidence_type != "correction_source"
        or not _verify_ptilc_evidence_file(evidence_file, _ptilc_evidence_root())):
        raise HTTPException(422, "Correction requires a verified correction-source file from this PT/ILC round")
    item = ProficiencyTestingSubmission(program_id=program_id, submitted_by=actor.id,
        evidence_filename=evidence_file.file_name, evidence_sha256=evidence_file.sha256,
        evidence_reference=f"ptilc-evidence:{evidence_file.id}", evidence_file_id=evidence_file.id,
        result_value=payload.result_value, result_unit=payload.result_unit,
        result_note=payload.result_note, supersedes_submission_id=prior.id,
        correction_reason=payload.correction_reason)
    db.add(item)
    await db.flush()
    db.add(ProficiencyTestingEvent(program_id=program_id, event_type="result_corrected",
        actor_user_id=actor.id, notes="PT/ILC result superseded by a new immutable submission version.",
        event_data={"prior_submission_id": prior.id, "new_submission_id": item.id,
                    "prior_evidence_sha256": prior.evidence_sha256,
                    "new_evidence_sha256": item.evidence_sha256,
                    "correction_reason": payload.correction_reason}))
    await db.flush()
    program.status = "submitted"
    await write_audit(db, actor_user_id=actor.id, action="laboratory.pt_ilc.correct_result",
        entity_type="proficiency_testing_program", entity_id=str(program_id),
        details={"prior_submission_id": prior.id, "new_submission_id": item.id,
                 "correction_reason": payload.correction_reason,
                 "prior_evidence_sha256": prior.evidence_sha256,
                 "new_evidence_sha256": item.evidence_sha256})
    await db.commit()
    await db.refresh(item)
    return {"id": item.id, "program_id": program_id, "supersedes_submission_id": prior.id,
        "submitted_at": item.submitted_at, "evidence_sha256": item.evidence_sha256,
        "status": program.status, "requires_new_evaluation_and_review": True}


@router.post("/{program_id}/strategy-reviews", status_code=201)
async def create_strategy_review(program_id: int, payload: StrategyReviewCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    program = await db.scalar(select(ProficiencyTestingProgram).where(
        ProficiencyTestingProgram.id == program_id).with_for_update())
    if program is None:
        raise HTTPException(404, "PT/ILC program not found")
    if actor.id == program.created_by:
        raise HTTPException(409, "PT/ILC participation strategy must be reviewed by someone other than the plan creator")
    if payload.strategy_review_due_at <= program.planned_at:
        raise HTTPException(422, "Strategy review due date must follow the planned date")
    event = ProficiencyTestingEvent(program_id=program_id, event_type="strategy_reviewed",
        actor_user_id=actor.id, notes=payload.review_notes,
        event_data={"risk_level": payload.risk_level,
            "participation_rationale": payload.participation_rationale,
            "participation_frequency_months": payload.participation_frequency_months,
            "interim_monitoring_plan": payload.interim_monitoring_plan,
            "strategy_review_due_at": payload.strategy_review_due_at.isoformat()})
    db.add(event)
    await write_audit(db, actor_user_id=actor.id, action="laboratory.pt_ilc.strategy_review",
        entity_type="proficiency_testing_program", entity_id=str(program_id),
        details={"risk_level": payload.risk_level,
            "participation_frequency_months": payload.participation_frequency_months,
            "strategy_review_due_at": payload.strategy_review_due_at.isoformat()})
    await db.commit()
    await db.refresh(event)
    return {"event_id": event.id, "program_id": program_id, "reviewed_by": actor.id,
        "reviewed_at": event.occurred_at, **event.event_data, "review_notes": event.notes}


@router.get("/{program_id}/strategy-reviews")
async def list_strategy_reviews(program_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.pt_ilc.read"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    if not await db.scalar(select(ProficiencyTestingProgram.id).where(
        ProficiencyTestingProgram.id == program_id)):
        raise HTTPException(404, "PT/ILC program not found")
    events = list((await db.scalars(select(ProficiencyTestingEvent).where(
        ProficiencyTestingEvent.program_id == program_id,
        ProficiencyTestingEvent.event_type == "strategy_reviewed"
    ).order_by(ProficiencyTestingEvent.occurred_at.asc(), ProficiencyTestingEvent.id.asc()))).all())
    return {"items": [{
        "event_id": event.id, "reviewed_by": event.actor_user_id,
        "reviewed_at": event.occurred_at, "review_notes": event.notes,
        **event.event_data
    } for event in events], "returned": len(events)}


@router.post("/{program_id}/provider-reports", status_code=201)
async def receive_provider_report(program_id: int, payload: ProviderReportCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.submit"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    program = await db.scalar(select(ProficiencyTestingProgram).where(
        ProficiencyTestingProgram.id == program_id).with_for_update())
    if program is None:
        raise HTTPException(404, "PT/ILC program not found")
    evidence = await db.scalar(select(ProficiencyTestingEvidenceFile).where(
        ProficiencyTestingEvidenceFile.id == payload.evidence_file_id,
        ProficiencyTestingEvidenceFile.program_id == program_id))
    if (evidence is None or getattr(evidence, "evidence_type", None) != "provider_report"
        or not _verify_ptilc_evidence_file(evidence, _ptilc_evidence_root())):
        raise HTTPException(422, "Provider report must reference a verified provider-report archive file")
    existing_events = list((await db.scalars(select(ProficiencyTestingEvent).where(
        ProficiencyTestingEvent.program_id == program_id,
        ProficiencyTestingEvent.event_type == "provider_report_received"))).all())
    if any(item.event_data.get("evidence_file_id") == evidence.id for item in existing_events):
        raise HTTPException(409, "This provider report file has already been registered")
    event = ProficiencyTestingEvent(program_id=program_id, event_type="provider_report_received",
        actor_user_id=actor.id, notes=payload.notes,
        event_data={"evidence_file_id": evidence.id, "sha256": evidence.sha256,
            "report_reference": payload.report_reference, "issued_at": payload.issued_at.isoformat(),
            "file_name": evidence.file_name})
    db.add(event)
    await write_audit(db, actor_user_id=actor.id, action="laboratory.pt_ilc.provider_report_received",
        entity_type="proficiency_testing_program", entity_id=str(program_id),
        details={"evidence_file_id": evidence.id, "sha256": evidence.sha256,
            "report_reference": payload.report_reference, "issued_at": payload.issued_at.isoformat()})
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "This provider report file has already been registered") from exc
    await db.refresh(event)
    return {"event_id": event.id, "program_id": program_id, "evidence_file_id": evidence.id,
        "report_reference": payload.report_reference, "issued_at": payload.issued_at,
        "received_at": event.occurred_at, "sha256": evidence.sha256}


@router.get("/{program_id}/provider-reports")
async def list_provider_reports(program_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.pt_ilc.read"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    if not await db.scalar(select(ProficiencyTestingProgram.id).where(
        ProficiencyTestingProgram.id == program_id)):
        raise HTTPException(404, "PT/ILC program not found")
    events = list((await db.scalars(select(ProficiencyTestingEvent).where(
        ProficiencyTestingEvent.program_id == program_id,
        ProficiencyTestingEvent.event_type == "provider_report_received"
    ).order_by(ProficiencyTestingEvent.occurred_at.asc(), ProficiencyTestingEvent.id.asc()))).all())
    file_ids = [item.event_data.get("evidence_file_id") for item in events
        if type(item.event_data.get("evidence_file_id")) is int]
    files = list((await db.scalars(select(ProficiencyTestingEvidenceFile).where(
        ProficiencyTestingEvidenceFile.id.in_(file_ids)))).all()) if file_ids else []
    file_by_id = {item.id: item for item in files}
    return {"items": [{
        "event_id": event.id, "report_reference": event.event_data.get("report_reference"),
        "issued_at": event.event_data.get("issued_at"), "received_at": event.occurred_at,
        "received_by": event.actor_user_id, "notes": event.notes,
        "evidence_file_id": event.event_data.get("evidence_file_id"),
        "file_name": file_by_id[event.event_data["evidence_file_id"]].file_name
            if event.event_data.get("evidence_file_id") in file_by_id else None,
        "sha256": event.event_data.get("sha256"),
        "integrity_status": "consistent" if (
            event.event_data.get("evidence_file_id") in file_by_id
            and file_by_id[event.event_data["evidence_file_id"]].program_id == program_id
            and file_by_id[event.event_data["evidence_file_id"]].evidence_type == "provider_report"
            and file_by_id[event.event_data["evidence_file_id"]].sha256 == event.event_data.get("sha256")
            and _verify_ptilc_evidence_file(file_by_id[event.event_data["evidence_file_id"]], _ptilc_evidence_root())
        ) else "attention_required",
    } for event in events], "returned": len(events)}


@router.post("/{program_id}/evaluations", status_code=201)
async def evaluate_result(program_id: int, payload: EvaluationCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.evaluate"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    program = await db.scalar(select(ProficiencyTestingProgram).where(
        ProficiencyTestingProgram.id == program_id).with_for_update())
    submission = await db.scalar(select(ProficiencyTestingSubmission).where(
        ProficiencyTestingSubmission.id == payload.submission_id,
        ProficiencyTestingSubmission.program_id == program_id))
    if not program or not submission: raise HTTPException(404, "Program or submission not found")
    if program.status != "submitted":
        raise HTTPException(409, "Only the current submitted result can be evaluated")
    if await db.scalar(select(ProficiencyTestingSubmission.id).where(
        ProficiencyTestingSubmission.supersedes_submission_id == submission.id)):
        raise HTTPException(409, "Superseded submissions cannot be evaluated; evaluate the latest version")
    if payload.assigned_unit != submission.result_unit.strip():
        raise HTTPException(422, "Provider assigned-value unit must exactly match the submitted result unit")
    if submission.submitted_by == actor.id: raise HTTPException(409, "Submitter cannot evaluate own result")
    if await db.scalar(select(ProficiencyTestingEvaluation.id).where(
        ProficiencyTestingEvaluation.submission_id == submission.id)):
        raise HTTPException(409, "Submission already evaluated")
    try:
        if payload.evaluation_method == "z_score":
            score, outcome = _evaluate_z_score(
                submission.result_value, payload.assigned_value, payload.proficiency_sd, program.evaluation_criteria
            )
        else:
            score, outcome = _evaluate_en_score(
                submission.result_value, payload.assigned_value,
                payload.lab_expanded_uncertainty, payload.provider_expanded_uncertainty,
                payload.common_coverage_factor, program.evaluation_criteria
            )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    item = ProficiencyTestingEvaluation(program_id=program_id, submission_id=submission.id,
        assigned_value=payload.assigned_value, assigned_unit=payload.assigned_unit,
        evaluation_method=payload.evaluation_method,
        proficiency_sd=payload.proficiency_sd,
        lab_expanded_uncertainty=payload.lab_expanded_uncertainty,
        provider_expanded_uncertainty=payload.provider_expanded_uncertainty,
        common_coverage_factor=payload.common_coverage_factor,
        score=score, outcome=outcome, provider_criteria=program.evaluation_criteria, evaluated_by=actor.id)
    db.add(item)
    program.status = "evaluated"
    db.add(ProficiencyTestingEvent(program_id=program_id, event_type="evaluated",
        actor_user_id=actor.id, notes="PT/ILC result evaluated against provider criteria.",
        event_data={"outcome": outcome, "score": score, "submission_id": submission.id,
            "assigned_value": payload.assigned_value, "assigned_unit": payload.assigned_unit,
            "evaluation_method": payload.evaluation_method,
            "lab_expanded_uncertainty": payload.lab_expanded_uncertainty,
            "provider_expanded_uncertainty": payload.provider_expanded_uncertainty,
            "common_coverage_factor": payload.common_coverage_factor}))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.pt_ilc.evaluate",
        entity_type="proficiency_testing_program", entity_id=str(program_id),
        details={"outcome": outcome, "score": score, "evaluation_method": payload.evaluation_method,
            "assigned_unit": payload.assigned_unit})
    await db.commit()
    await db.refresh(item)
    return {"id": item.id, "program_id": program_id, "score": item.score, "outcome": item.outcome,
        "evaluation_method": item.evaluation_method, "assigned_value": item.assigned_value, "assigned_unit": item.assigned_unit,
        "proficiency_sd": item.proficiency_sd, "lab_expanded_uncertainty": item.lab_expanded_uncertainty,
        "provider_expanded_uncertainty": item.provider_expanded_uncertainty,
        "common_coverage_factor": item.common_coverage_factor,
        "evaluated_by": actor.id, "review_required": True}

@router.post("/{program_id}/evaluations/{evaluation_id}/review", status_code=201)
async def review_evaluation(program_id: int, evaluation_id: int, payload: ReviewCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.review"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    item = await db.scalar(select(ProficiencyTestingEvaluation).where(
        ProficiencyTestingEvaluation.id == evaluation_id,
        ProficiencyTestingEvaluation.program_id == program_id).with_for_update())
    if not item: raise HTTPException(404, "Evaluation not found")
    if await db.scalar(select(ProficiencyTestingSubmission.id).where(
        ProficiencyTestingSubmission.supersedes_submission_id == item.submission_id)):
        raise HTTPException(409, "Superseded evaluations are historical records and cannot be newly reviewed")
    if item.evaluated_by == actor.id: raise HTTPException(409, "Evaluator cannot independently review own evaluation")
    if await db.scalar(select(ProficiencyTestingReview.id).where(ProficiencyTestingReview.evaluation_id == evaluation_id)):
        raise HTTPException(409, "Evaluation already reviewed")
    db.add(ProficiencyTestingReview(evaluation_id=evaluation_id, reviewed_by=actor.id, review_notes=payload.review_notes))
    db.add(ProficiencyTestingEvent(program_id=program_id, event_type="reviewed",
        actor_user_id=actor.id, notes=payload.review_notes, event_data={"evaluation_id": evaluation_id}))
    if item.outcome == "unsatisfactory":
        # Keep the round visibly blocked until a formal NC is linked.
        db.add(ProficiencyTestingEvent(program_id=program_id, event_type="nc_link_required",
            actor_user_id=actor.id, notes="Unsatisfactory PT/ILC outcome requires formal NC linkage.",
            event_data={"evaluation_id": evaluation_id}))
    await db.commit()
    return {"evaluation_id": evaluation_id, "reviewed_by": actor.id, "outcome": item.outcome,
        "nc_link_required": item.outcome == "unsatisfactory"}

@router.post("/{program_id}/evaluations/{evaluation_id}/nonconformity", status_code=201)
async def link_nc(program_id: int, evaluation_id: int, payload: NCLinkCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    evaluation = await db.scalar(select(ProficiencyTestingEvaluation).where(
        ProficiencyTestingEvaluation.id == evaluation_id,
        ProficiencyTestingEvaluation.program_id == program_id).with_for_update())
    nc = await db.scalar(select(Nonconformity).where(Nonconformity.id == payload.nonconformity_id))
    if not evaluation or not nc: raise HTTPException(404, "Evaluation or nonconformity not found")
    if await db.scalar(select(ProficiencyTestingSubmission.id).where(
        ProficiencyTestingSubmission.supersedes_submission_id == evaluation.submission_id)):
        raise HTTPException(409, "Superseded evaluations are historical records and cannot receive new NC links")
    if evaluation.outcome != "unsatisfactory": raise HTTPException(409, "Only unsatisfactory PT/ILC results require mandatory NC linkage")
    if not await db.scalar(select(ProficiencyTestingReview.id).where(ProficiencyTestingReview.evaluation_id == evaluation_id)): raise HTTPException(409, "Independent technical review is required before NC linkage")
    if await db.scalar(select(ProficiencyTestingNCLink.id).where(ProficiencyTestingNCLink.evaluation_id == evaluation_id)):
        raise HTTPException(409, "Evaluation already linked to a nonconformity")
    link = ProficiencyTestingNCLink(evaluation_id=evaluation_id, nonconformity_id=nc.id,
        rationale=payload.rationale, linked_by=actor.id)
    db.add(link)
    db.add(ProficiencyTestingEvent(program_id=program_id, event_type="nc_linked",
        actor_user_id=actor.id, notes=payload.rationale, event_data={"evaluation_id": evaluation_id, "nonconformity_id": nc.id}))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.pt_ilc.nc_link",
        entity_type="proficiency_testing_program", entity_id=str(program_id),
        details={"evaluation_id": evaluation_id, "nonconformity_id": nc.id})
    await db.commit()
    return {"link_id": link.id, "evaluation_id": evaluation_id, "nonconformity_id": nc.id,
        "traceability_status": "linked"}

@router.get("/{program_id}/submissions")
async def list_submissions(program_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.pt_ilc.read"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    if not await db.scalar(select(ProficiencyTestingProgram.id).where(
        ProficiencyTestingProgram.id == program_id)):
        raise HTTPException(404, "PT/ILC program not found")
    rows = list((await db.scalars(select(ProficiencyTestingSubmission).where(
        ProficiencyTestingSubmission.program_id == program_id
    ).order_by(ProficiencyTestingSubmission.id.asc()))).all())
    superseded_ids = {item.supersedes_submission_id for item in rows if item.supersedes_submission_id is not None}
    return {"items": [{
        "id": item.id, "program_id": item.program_id, "result_value": item.result_value,
        "result_unit": item.result_unit, "submitted_by": item.submitted_by,
        "submitted_at": item.submitted_at, "evidence_filename": item.evidence_filename,
        "evidence_sha256": item.evidence_sha256,
        "supersedes_submission_id": item.supersedes_submission_id,
        "correction_reason": item.correction_reason,
        "is_current": item.id not in superseded_ids,
    } for item in rows], "returned": len(rows)}


@router.get("/{program_id}/evaluations")
async def list_evaluations(program_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.pt_ilc.read"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    if not await db.scalar(select(ProficiencyTestingProgram.id).where(ProficiencyTestingProgram.id == program_id)):
        raise HTTPException(404, "PT/ILC program not found")
    rows = list((await db.scalars(select(ProficiencyTestingEvaluation).where(
        ProficiencyTestingEvaluation.program_id == program_id
    ).order_by(ProficiencyTestingEvaluation.evaluated_at.asc(), ProficiencyTestingEvaluation.id.asc()))).all())
    submissions = list((await db.scalars(select(ProficiencyTestingSubmission).where(
        ProficiencyTestingSubmission.program_id == program_id))).all())
    superseded_ids = {item.supersedes_submission_id for item in submissions
        if item.supersedes_submission_id is not None}
    current_submission_ids = {item.id for item in submissions if item.id not in superseded_ids}
    reviews = list((await db.scalars(select(ProficiencyTestingReview).where(
        ProficiencyTestingReview.evaluation_id.in_([item.id for item in rows])
    ))).all()) if rows else []
    review_by_evaluation = {review.evaluation_id: review for review in reviews}
    return [{"id": item.id, "program_id": item.program_id, "submission_id": item.submission_id,
        "score": item.score, "outcome": item.outcome,
        "assigned_unit": getattr(item, "assigned_unit", None),
        "evaluation_method": getattr(item, "evaluation_method", "z_score"),
        "proficiency_sd": item.proficiency_sd,
        "lab_expanded_uncertainty": getattr(item, "lab_expanded_uncertainty", None),
        "provider_expanded_uncertainty": getattr(item, "provider_expanded_uncertainty", None),
        "common_coverage_factor": getattr(item, "common_coverage_factor", None),
        "evaluated_by": item.evaluated_by,
        "is_current": item.submission_id in current_submission_ids,
        "reviewed_by": review_by_evaluation[item.id].reviewed_by if item.id in review_by_evaluation else None,
        "review_notes": review_by_evaluation[item.id].review_notes if item.id in review_by_evaluation else None} for item in rows]

@router.get("/dashboard/summary")
async def dashboard(_: Annotated[User, Depends(require_permission("laboratory.pt_ilc.read"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    programs = list((await db.scalars(select(ProficiencyTestingProgram))).all())
    submissions = list((await db.scalars(select(ProficiencyTestingSubmission))).all())
    superseded_ids = {item.supersedes_submission_id for item in submissions
        if item.supersedes_submission_id is not None}
    current_submission_ids = {item.id for item in submissions if item.id not in superseded_ids}
    evaluations = list((await db.scalars(select(ProficiencyTestingEvaluation).where(
        ProficiencyTestingEvaluation.submission_id.in_(current_submission_ids)
    ))).all()) if current_submission_ids else []
    links = list((await db.scalars(select(ProficiencyTestingNCLink))).all())
    strategy_events = list((await db.scalars(select(ProficiencyTestingEvent).where(
        ProficiencyTestingEvent.event_type == "strategy_reviewed"
    ).order_by(ProficiencyTestingEvent.occurred_at.asc(), ProficiencyTestingEvent.id.asc()))).all())
    latest_strategy_by_program = {event.program_id: event for event in strategy_events}
    def current_strategy(program, field):
        event = latest_strategy_by_program.get(program.id)
        if event is not None:
            return event.event_data.get(field)
        return getattr(program, field, None)
    def strategy_due(program):
        value = current_strategy(program, "strategy_review_due_at")
        if isinstance(value, str):
            try:
                value = datetime.fromisoformat(value)
            except ValueError:
                return None
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            return None
        return value
    now = datetime.now(timezone.utc)
    risk_levels = ("low", "medium", "high")
    risk_plan_missing = sum(
        not current_strategy(p, "risk_level")
        or len((current_strategy(p, "participation_rationale") or "").strip()) < 20
        or not isinstance(current_strategy(p, "participation_frequency_months"), int)
        or len((current_strategy(p, "interim_monitoring_plan") or "").strip()) < 20
        or strategy_due(p) is None
        for p in programs
    )
    return {"program_count": len(programs), "planned_or_active": sum(p.status in {"planned","in_progress","submitted"} for p in programs),
        "overdue_count": sum(p.status not in {"evaluated","closed"} and p.due_at < now for p in programs),
        "outcome_counts": {key: sum(e.outcome == key for e in evaluations) for key in ("satisfactory","warning","unsatisfactory")},
        "unsatisfactory_without_nc": sum(e.outcome == "unsatisfactory" and e.id not in {x.evaluation_id for x in links} for e in evaluations),
        "risk_level_counts": {key: sum(current_strategy(p, "risk_level") == key for p in programs) for key in risk_levels},
        "risk_plan_missing_count": risk_plan_missing,
        "overdue_strategy_review_count": sum(
            strategy_due(p) is not None and strategy_due(p) < now and p.status != "closed" for p in programs),
        "strategy_review_due_soon_count": sum(
            strategy_due(p) is not None and now <= strategy_due(p) <= now + timedelta(days=30)
            and p.status != "closed" for p in programs),
        "read_only": True}


def _ptilc_evidence_integrity(program, submissions, evaluations, reviews, events, links, evidence_files=None):
    review_by_eval = {item.evaluation_id: item for item in reviews}
    link_by_eval = {item.evaluation_id: item for item in links}
    submission_by_id = {item.id: item for item in submissions}
    evidence_by_id = {item.id: item for item in (evidence_files or [])}
    issues = []
    for item in submissions:
        if (len(item.evidence_sha256 or "") != 64
            or any(ch not in "0123456789abcdefABCDEF" for ch in (item.evidence_sha256 or ""))):
            issues.append({"code": "invalid_source_digest", "submission_id": item.id, "severity": "critical"})
        if item.program_id != program.id:
            issues.append({"code": "submission_program_mismatch", "submission_id": item.id, "severity": "critical"})
        evidence = evidence_by_id.get(getattr(item, "evidence_file_id", None))
        if evidence is None or evidence.program_id != program.id:
            issues.append({"code": "archived_evidence_missing_or_mismatched", "submission_id": item.id, "severity": "critical"})
        elif (evidence.sha256 != item.evidence_sha256 or evidence.file_name != item.evidence_filename
              or item.evidence_reference != f"ptilc-evidence:{evidence.id}"
              or not _verify_ptilc_evidence_file(evidence, _ptilc_evidence_root())):
            issues.append({"code": "archived_evidence_integrity_failed", "submission_id": item.id, "severity": "critical"})
    for evidence in evidence_by_id.values():
        if evidence.program_id == program.id and not any(
            event.event_type == "evidence_file_uploaded"
            and event.event_data.get("evidence_file_id") == evidence.id
            and event.event_data.get("sha256") == evidence.sha256
            and event.event_data.get("evidence_type", getattr(evidence, "evidence_type", "result_source")) == getattr(evidence, "evidence_type", "result_source")
            for event in events
        ):
            issues.append({"code": "evidence_file_event_missing_or_mismatched", "evidence_file_id": evidence.id, "severity": "major"})
    registered_provider_report_ids = set()
    for event in events:
        if event.event_type == "provider_report_received":
            file_id = event.event_data.get("evidence_file_id")
            if type(file_id) is int:
                registered_provider_report_ids.add(file_id)
            evidence = evidence_by_id.get(file_id) if type(file_id) is int else None
            if (evidence is None or evidence.program_id != program.id
                or getattr(evidence, "evidence_type", None) != "provider_report"
                or evidence.sha256 != event.event_data.get("sha256")
                or len((event.event_data.get("report_reference") or "").strip()) < 2
                or len((event.event_data.get("issued_at") or "").strip()) < 10
                or not _verify_ptilc_evidence_file(evidence, _ptilc_evidence_root())):
                issues.append({"code": "provider_report_archive_integrity_failed", "event_id": event.id, "severity": "critical"})
    for evidence in evidence_by_id.values():
        if (evidence.program_id == program.id
            and getattr(evidence, "evidence_type", None) == "provider_report"
            and evidence.id not in registered_provider_report_ids):
            issues.append({"code": "provider_report_not_registered", "evidence_file_id": evidence.id, "severity": "major"})
    if hasattr(program, "risk_level"):
        planned_event = next((event for event in events if event.event_type == "planned"), None)
        planned_review_due = getattr(program, "strategy_review_due_at", None)
        event_review_due = None
        if planned_event is not None and isinstance(planned_event.event_data.get("strategy_review_due_at"), str):
            try:
                event_review_due = datetime.fromisoformat(planned_event.event_data["strategy_review_due_at"])
            except ValueError:
                event_review_due = None
        due_matches = (planned_review_due is not None and event_review_due is not None
            and planned_review_due.tzinfo is not None and event_review_due.tzinfo is not None
            and planned_review_due.astimezone(timezone.utc) == event_review_due.astimezone(timezone.utc))
        if (planned_event is None
            or planned_event.event_data.get("risk_level") != getattr(program, "risk_level", None)
            or planned_event.event_data.get("participation_rationale") != getattr(program, "participation_rationale", None)
            or planned_event.event_data.get("participation_frequency_months") != getattr(program, "participation_frequency_months", None)
            or planned_event.event_data.get("interim_monitoring_plan") != getattr(program, "interim_monitoring_plan", None)
            or not due_matches):
            issues.append({"code": "initial_risk_plan_event_missing_or_mismatched", "severity": "major"})
    strategy_review_events = [event for event in events if event.event_type == "strategy_reviewed"]
    for event in strategy_review_events:
        data = event.event_data
        due_value = data.get("strategy_review_due_at")
        try:
            due_at = datetime.fromisoformat(due_value) if isinstance(due_value, str) else None
        except ValueError:
            due_at = None
        if (event.actor_user_id == getattr(program, "created_by", None)
            or data.get("risk_level") not in {"low", "medium", "high"}
            or len((data.get("participation_rationale") or "").strip()) < 20
            or type(data.get("participation_frequency_months")) is not int
            or not 1 <= data.get("participation_frequency_months", 0) <= 60
            or len((data.get("interim_monitoring_plan") or "").strip()) < 20
            or due_at is None or due_at.tzinfo is None or due_at <= event.occurred_at):
            issues.append({"code": "strategy_review_event_invalid", "event_id": event.id, "severity": "major"})
    if hasattr(program, "risk_level"):
        latest_strategy_event = max(strategy_review_events, key=lambda event: (event.occurred_at, event.id), default=None)
        if latest_strategy_event is None:
            risk_values = {
                "risk_level": getattr(program, "risk_level", None),
                "participation_rationale": getattr(program, "participation_rationale", None),
                "participation_frequency_months": getattr(program, "participation_frequency_months", None),
                "interim_monitoring_plan": getattr(program, "interim_monitoring_plan", None),
                "strategy_review_due_at": getattr(program, "strategy_review_due_at", None),
            }
        else:
            risk_values = latest_strategy_event.event_data
        due_value = risk_values.get("strategy_review_due_at")
        if isinstance(due_value, str):
            try:
                due_value = datetime.fromisoformat(due_value)
            except ValueError:
                due_value = None
        if (risk_values.get("risk_level") not in {"low", "medium", "high"}
            or len((risk_values.get("participation_rationale") or "").strip()) < 20
            or type(risk_values.get("participation_frequency_months")) is not int
            or not 1 <= risk_values.get("participation_frequency_months", 0) <= 60
            or len((risk_values.get("interim_monitoring_plan") or "").strip()) < 20
            or due_value is None or due_value.tzinfo is None):
            issues.append({"code": "risk_based_participation_plan_missing_or_invalid", "severity": "major"})
    child_counts = {}
    root_submission_ids = [item.id for item in submissions
        if getattr(item, "supersedes_submission_id", None) is None]
    if len(root_submission_ids) != 1 and submissions:
        issues.append({"code": "invalid_submission_root_count", "severity": "critical"})
    for submission in submissions:
        parent_id = getattr(submission, "supersedes_submission_id", None)
        if parent_id is not None:
            child_counts[parent_id] = child_counts.get(parent_id, 0) + 1
            parent = submission_by_id.get(parent_id)
            if (parent is None or parent.program_id != program.id
                or submission.program_id != program.id or parent.id >= submission.id
                or len((getattr(submission, "correction_reason", None) or "").strip()) < 20):
                issues.append({"code": "invalid_submission_correction_lineage", "submission_id": submission.id, "severity": "critical"})
            if not any(event.event_type == "result_corrected"
                and event.event_data.get("prior_submission_id") == parent_id
                and event.event_data.get("new_submission_id") == submission.id
                and event.event_data.get("new_evidence_sha256") == submission.evidence_sha256
                and event.event_data.get("correction_reason") == getattr(submission, "correction_reason", None)
                and event.actor_user_id == submission.submitted_by
                for event in events):
                issues.append({"code": "submission_correction_event_missing_or_mismatched", "submission_id": submission.id, "severity": "critical"})
    for parent_id, count in child_counts.items():
        if count > 1:
            issues.append({"code": "submission_correction_has_multiple_successors", "submission_id": parent_id, "severity": "critical"})
    superseded_submission_ids = set(child_counts)
    current_evaluations = [item for item in evaluations if item.submission_id not in superseded_submission_ids]
    for item in evaluations:
        if item.submission_id in superseded_submission_ids:
            continue
        submission = submission_by_id.get(item.submission_id)
        if submission is None or item.program_id != program.id or submission.program_id != program.id:
            issues.append({"code": "evaluation_source_missing_or_mismatched", "evaluation_id": item.id, "severity": "critical"})
            continue
        try:
            evaluation_method = getattr(item, "evaluation_method", "z_score")
            if evaluation_method == "z_score":
                score, outcome = _evaluate_z_score(
                    submission.result_value, item.assigned_value, item.proficiency_sd, item.provider_criteria
                )
            elif evaluation_method == "en_score":
                score, outcome = _evaluate_en_score(
                    submission.result_value, item.assigned_value,
                    item.lab_expanded_uncertainty, item.provider_expanded_uncertainty,
                    item.common_coverage_factor, item.provider_criteria
                )
            else:
                raise ValueError("Unsupported PT/ILC evaluation method")
            if abs(score - item.score) > 1e-9 or outcome != item.outcome:
                issues.append({"code": "evaluation_calculation_mismatch", "evaluation_id": item.id, "severity": "critical"})
            submission_unit = getattr(submission, "result_unit", None)
            if submission_unit is not None and getattr(item, "assigned_unit", submission_unit) != submission_unit:
                issues.append({"code": "evaluation_assigned_unit_mismatch", "evaluation_id": item.id, "severity": "critical"})
            if item.provider_criteria != program.evaluation_criteria:
                issues.append({"code": "provider_criteria_mismatch", "evaluation_id": item.id, "severity": "critical"})
        except (ValueError, TypeError):
            issues.append({"code": "evaluation_inputs_invalid", "evaluation_id": item.id, "severity": "critical"})
        review = review_by_eval.get(item.id)
        if review is None:
            issues.append({"code": "evaluation_without_independent_review", "evaluation_id": item.id, "severity": "major"})
        elif review.reviewed_by == item.evaluated_by:
            issues.append({"code": "reviewer_not_independent", "evaluation_id": item.id, "severity": "critical"})
        if item.outcome == "unsatisfactory" and item.id not in link_by_eval:
            issues.append({"code": "unsatisfactory_without_nc", "evaluation_id": item.id, "severity": "major"})
    if program.status == "evaluated" and not current_evaluations:
        issues.append({"code": "status_without_current_evaluation", "severity": "major"})
    if program.status == "closed" and not any(item.event_type == "closed" for item in events):
        issues.append({"code": "closure_event_missing", "severity": "critical"})
    if program.status == "closed" and any(
        item.outcome == "unsatisfactory" and item.id not in link_by_eval for item in current_evaluations
    ):
        issues.append({"code": "closed_with_unlinked_unsatisfactory_result", "severity": "critical"})
    current_submission_ids = {item.id for item in submissions
        if item.id not in superseded_submission_ids}
    evaluated_submission_ids = {item.submission_id for item in current_evaluations}
    if program.status == "closed" and current_submission_ids - evaluated_submission_ids:
        issues.append({"code": "closed_with_unevaluated_current_submission", "severity": "critical"})
    event_types = [item.event_type for item in events]
    if "planned" not in event_types:
        issues.append({"code": "plan_event_missing", "severity": "major"})
    for item in submissions:
        has_initial_event = (getattr(item, "supersedes_submission_id", None) is None and any(
            event.event_type == "result_submitted"
            and event.event_data.get("submission_sha256") == item.evidence_sha256
            for event in events
        ))
        has_correction_event = (getattr(item, "supersedes_submission_id", None) is not None and any(
            event.event_type == "result_corrected"
            and event.event_data.get("new_submission_id") == item.id
            and event.event_data.get("new_evidence_sha256") == item.evidence_sha256
            for event in events
        ))
        if not (has_initial_event or has_correction_event):
            issues.append({"code": "submission_event_missing_or_mismatched", "submission_id": item.id, "severity": "major"})
    for item in evaluations:
        evaluation_events = [event for event in events
            if event.event_type == "evaluated" and event.event_data.get("submission_id") == item.submission_id]
        if not evaluation_events:
            issues.append({"code": "evaluation_event_missing", "evaluation_id": item.id, "severity": "major"})
        else:
            event_score = evaluation_events[-1].event_data.get("score", item.score)
            try:
                event_score = float(event_score)
            except (TypeError, ValueError):
                event_score = None
            evaluation_method = getattr(item, "evaluation_method", "z_score")
            event_mismatch = (
                evaluation_events[-1].event_data.get("evaluation_method", "z_score") != evaluation_method
                or event_score is None or not math.isfinite(event_score)
                or abs(event_score - item.score) > 1e-9
                or evaluation_events[-1].event_data.get("assigned_unit", getattr(item, "assigned_unit", None))
                    != getattr(item, "assigned_unit", None)
            )
            if evaluation_method == "en_score":
                for field in ("lab_expanded_uncertainty", "provider_expanded_uncertainty", "common_coverage_factor"):
                    actual = evaluation_events[-1].event_data.get(field)
                    expected = getattr(item, field, None)
                    try:
                        actual = float(actual)
                    except (TypeError, ValueError):
                        actual = None
                    if (actual is None or expected is None or not math.isfinite(actual)
                        or abs(actual - expected) > 1e-9):
                        event_mismatch = True
            if event_mismatch:
                issues.append({"code": "evaluation_event_mismatched", "evaluation_id": item.id, "severity": "critical"})
        if item.id in review_by_eval and not any(
            event.event_type == "reviewed" and event.event_data.get("evaluation_id") == item.id for event in events
        ):
            issues.append({"code": "review_event_missing", "evaluation_id": item.id, "severity": "major"})
    return {
        "program_id": program.id,
        "status": "consistent" if not issues else "attention_required",
        "issue_count": len(issues),
        "critical_issue_count": sum(item["severity"] == "critical" for item in issues),
        "major_issue_count": sum(item["severity"] == "major" for item in issues),
        "submission_count": len(submissions),
        "evaluation_count": len(evaluations),
        "review_count": len(reviews),
        "event_count": len(events),
        "nc_link_count": len(links),
        "provider_report_count": sum(item.event_type == "provider_report_received" for item in events),
        "issues": issues,
        "limitations": ["Archive verification reads the stored file bytes and recomputes SHA-256 at query time; storage durability and backup restoration remain infrastructure controls."],
    }


def _ptilc_closure_blockers(evaluations, reviews, links, submissions=None) -> dict:
    reviewed_ids = {item.evaluation_id for item in reviews}
    linked_ids = {item.evaluation_id for item in links}
    unreviewed_ids = sorted(item.id for item in evaluations if item.id not in reviewed_ids)
    unsatisfactory_without_nc_ids = sorted(
        item.id for item in evaluations
        if item.outcome == "unsatisfactory" and item.id not in linked_ids
    )
    if submissions is None:
        unevaluated_submission_ids = []
    else:
        superseded_ids = {item.supersedes_submission_id for item in submissions
            if getattr(item, "supersedes_submission_id", None) is not None}
        current_submission_ids = {item.id for item in submissions if item.id not in superseded_ids}
        evaluated_submission_ids = {item.submission_id for item in evaluations}
        unevaluated_submission_ids = sorted(current_submission_ids - evaluated_submission_ids)
    return {
        "unreviewed_evaluation_ids": unreviewed_ids,
        "unsatisfactory_without_nc_ids": unsatisfactory_without_nc_ids,
        "unevaluated_current_submission_ids": unevaluated_submission_ids,
        "can_close": not unreviewed_ids and not unsatisfactory_without_nc_ids and not unevaluated_submission_ids,
    }


@router.post("/{program_id}/close")
async def close_program(program_id: int, payload: ProgramClose,
    actor: Annotated[User, Depends(require_permission("laboratory.pt_ilc.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    program = await db.scalar(select(ProficiencyTestingProgram).where(
        ProficiencyTestingProgram.id == program_id).with_for_update())
    if program is None:
        raise HTTPException(404, "PT/ILC program not found")
    if program.status == "closed":
        raise HTTPException(409, "PT/ILC program is already closed")
    all_evaluations = list((await db.scalars(select(ProficiencyTestingEvaluation).where(
        ProficiencyTestingEvaluation.program_id == program_id))).all())
    all_submissions = list((await db.scalars(select(ProficiencyTestingSubmission).where(
        ProficiencyTestingSubmission.program_id == program_id))).all())
    superseded_ids = {item.supersedes_submission_id for item in all_submissions
        if item.supersedes_submission_id is not None}
    current_submission_ids = {item.id for item in all_submissions if item.id not in superseded_ids}
    evaluations = [item for item in all_evaluations if item.submission_id in current_submission_ids]
    evaluation_ids = [item.id for item in evaluations]
    reviews = list((await db.scalars(select(ProficiencyTestingReview).where(
        ProficiencyTestingReview.evaluation_id.in_(evaluation_ids)))).all()) if evaluation_ids else []
    links = list((await db.scalars(select(ProficiencyTestingNCLink).where(
        ProficiencyTestingNCLink.evaluation_id.in_(evaluation_ids)))).all()) if evaluation_ids else []
    blockers = _ptilc_closure_blockers(evaluations, reviews, links, all_submissions)
    if blockers["unevaluated_current_submission_ids"]:
        raise HTTPException(409, "The current PT/ILC submission version must be evaluated before closure")
    if blockers["unreviewed_evaluation_ids"]:
        raise HTTPException(409, "Every PT/ILC evaluation must have independent technical review before closure")
    if blockers["unsatisfactory_without_nc_ids"]:
        raise HTTPException(409, "Every unsatisfactory PT/ILC result must be linked to a formal NC before closure")
    program.status = "closed"
    db.add(ProficiencyTestingEvent(program_id=program_id, event_type="closed",
        actor_user_id=actor.id, notes=payload.closure_reason,
        event_data={"evaluation_count": len(evaluations), "review_count": len(reviews),
                    "nc_link_count": len(links)}))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.pt_ilc.close",
        entity_type="proficiency_testing_program", entity_id=str(program_id),
        details={"closure_reason": payload.closure_reason, "evaluation_count": len(evaluations)})
    await db.commit()
    return {"program_id": program_id, "status": "closed", "closed_by": actor.id}


@router.get("/{program_id}/events")
async def list_program_events(program_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.pt_ilc.read"))],
    db: Annotated[AsyncSession, Depends(get_db)], limit: int = 100, offset: int = 0):
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(422, "limit must be 1..500 and offset must be non-negative")
    if not await db.scalar(select(ProficiencyTestingProgram.id).where(ProficiencyTestingProgram.id == program_id)):
        raise HTTPException(404, "PT/ILC program not found")
    rows = list((await db.scalars(select(ProficiencyTestingEvent).where(
        ProficiencyTestingEvent.program_id == program_id
    ).order_by(ProficiencyTestingEvent.occurred_at.desc(), ProficiencyTestingEvent.id.desc())
      .offset(offset).limit(limit))).all())
    return {"items": [{"id": item.id, "event_type": item.event_type, "actor_user_id": item.actor_user_id,
        "notes": item.notes, "event_data": item.event_data, "occurred_at": item.occurred_at} for item in rows],
        "limit": limit, "offset": offset, "returned": len(rows)}


@router.get("/{program_id}/evidence-integrity")
async def program_evidence_integrity(program_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.pt_ilc.read"))],
    db: Annotated[AsyncSession, Depends(get_db)]):
    program = await db.scalar(select(ProficiencyTestingProgram).where(ProficiencyTestingProgram.id == program_id))
    if not program:
        raise HTTPException(404, "PT/ILC program not found")
    submissions = list((await db.scalars(select(ProficiencyTestingSubmission).where(
        ProficiencyTestingSubmission.program_id == program_id
    ).order_by(ProficiencyTestingSubmission.id.asc()))).all())
    evaluations = list((await db.scalars(select(ProficiencyTestingEvaluation).where(
        ProficiencyTestingEvaluation.program_id == program_id
    ).order_by(ProficiencyTestingEvaluation.id.asc()))).all())
    evidence_files = list((await db.scalars(select(ProficiencyTestingEvidenceFile).where(
        ProficiencyTestingEvidenceFile.program_id == program_id
    ).order_by(ProficiencyTestingEvidenceFile.id.asc()))).all())
    evaluation_ids = [item.id for item in evaluations]
    reviews = list((await db.scalars(select(ProficiencyTestingReview).where(
        ProficiencyTestingReview.evaluation_id.in_(evaluation_ids)
    ).order_by(ProficiencyTestingReview.id.asc()))).all()) if evaluation_ids else []
    links = list((await db.scalars(select(ProficiencyTestingNCLink).where(
        ProficiencyTestingNCLink.evaluation_id.in_(evaluation_ids)
    ).order_by(ProficiencyTestingNCLink.id.asc()))).all()) if evaluation_ids else []
    events = list((await db.scalars(select(ProficiencyTestingEvent).where(
        ProficiencyTestingEvent.program_id == program_id
    ).order_by(ProficiencyTestingEvent.occurred_at.asc(), ProficiencyTestingEvent.id.asc()))).all())
    return _ptilc_evidence_integrity(program, submissions, evaluations, reviews, events, links, evidence_files)
