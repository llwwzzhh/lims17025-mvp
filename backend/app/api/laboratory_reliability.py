"""Customer-sample reliability testing for an independent semiconductor laboratory."""
from __future__ import annotations

import hashlib
import json
import math
from io import BytesIO
from xml.sax.saxutils import escape
from datetime import datetime, timezone
from pathlib import PurePosixPath
from urllib.parse import quote
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from app.api.laboratory_opto_imports import MAX_FILE_SIZE, _normalize_header, _parse_source_timestamp, _read_export_file
from app.api.personnel import require_current_authorization
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import Contract, ControlledDocument, Equipment, Sample, SampleAliquot, SampleRetentionPlan, SampleCustodyTransfer, SampleDisposition, TestTask, EquipmentCalibrationImpactAssessment
from app.models.identity import User
from app.models.optocoupler import ICOptocouplerSpecification
from app.models.quality import Nonconformity, NonconformityEvent
from app.models.semiconductor import ICProduct
from app.models.laboratory_reliability import (
    LaboratoryReliabilityImportBatch,
    LaboratoryReliabilityObservation,
    LaboratoryReliabilityStudy,
    LaboratoryReliabilityEvent,
    LaboratoryReliabilityReport,
    LaboratoryReliabilityReportDelivery,
    LaboratoryReliabilityReportArtifact,
    LaboratoryReliabilityObservationCorrection,
    LaboratoryReliabilityReportNotice,
)

router = APIRouter(prefix="/api/laboratory/reliability", tags=["independent laboratory reliability testing"])
TEST_TYPES = {"high_temperature_storage", "high_temperature_operating", "temperature_cycle", "thermal_shock", "damp_heat", "humidity_bias", "life_test", "other"}
IMPORT_FIELDS = {"unit_identifier", "observation_time_hours", "result", "measurements", "notes", "observed_at"}
MAX_ROWS = 5000


async def _load_complete_reliability_rows(db: AsyncSession, query, batch_size: int = 500):
    """Read every matching reliability register row without one oversized query."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)


def _reliability_attachment_content_disposition(filename: str) -> str:
    """Keep attachment headers ASCII-safe while preserving the original UTF-8 filename."""
    safe_name = PurePosixPath((filename or "").replace("\\", "/")).name
    safe_name = safe_name.replace("\r", "").replace("\n", "").replace('"', "_")
    suffix = PurePosixPath(safe_name).suffix.casefold()
    fallback = f"reliability-export{suffix}" if suffix in {".xls", ".xlsx", ".csv"} else "reliability-export"
    return f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{quote(safe_name, safe="")}'


def _reliability_import_source_download_audit_details(batch) -> dict[str, Any]:
    """Capture the immutable source-file identity whenever a raw import is downloaded."""
    return {
        "study_id": batch.study_id,
        "original_filename": batch.original_filename,
        "file_format": batch.file_format,
        "file_size": batch.file_size,
        "sha256": batch.sha256,
        "row_count": batch.row_count,
        "valid_count": batch.valid_count,
        "invalid_count": batch.invalid_count,
        "status": batch.status,
    }


def _validate_no_pending_sample_custody_transfer(has_pending_transfer: bool) -> None:
    if has_pending_transfer:
        raise HTTPException(409, "样品正在等待接收人确认交接，不能启动或继续可靠性试验")


def _validate_no_open_ordinary_test_tasks(open_task_count: int) -> None:
    if open_task_count < 0:
        raise HTTPException(409, "Open ordinary test task count is invalid")
    if open_task_count:
        raise HTTPException(409, "Ordinary test tasks are still open for this sample; reliability testing cannot overlap them")


async def _ensure_no_open_ordinary_test_tasks(db: AsyncSession, sample_id: int) -> None:
    open_task_count = int(await db.scalar(select(func.count(TestTask.id)).where(
        TestTask.sample_id == sample_id,
        TestTask.status.in_(["planned", "in_progress"]),
    )) or 0)
    _validate_no_open_ordinary_test_tasks(open_task_count)


async def _ensure_no_pending_sample_custody_transfer(db: AsyncSession, sample_id: int) -> None:
    pending = await db.scalar(select(SampleCustodyTransfer.id).where(
        SampleCustodyTransfer.sample_id == sample_id,
        SampleCustodyTransfer.status == "pending",
    ).limit(1))
    _validate_no_pending_sample_custody_transfer(pending is not None)


async def _ensure_no_open_sample_disposition(
    db: AsyncSession, sample_id: int, aliquot_id: int | None
) -> None:
    query = select(SampleDisposition.id).where(
        SampleDisposition.sample_id == sample_id,
        SampleDisposition.status.in_(["requested", "approved"]),
    )
    if aliquot_id is None:
        query = query.where(SampleDisposition.aliquot_id.is_(None))
    else:
        query = query.where(
            (SampleDisposition.aliquot_id.is_(None))
            | (SampleDisposition.aliquot_id == aliquot_id)
        )
    if await db.scalar(query.limit(1)) is not None:
        raise HTTPException(409, "样品或目标分样已有待处理的退还/销毁申请，不能建立或继续可靠性试验")


def _finite_tree(value: Any, path: str = "measurements") -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{path} 中不能包含 NaN 或无穷大")
        return
    if isinstance(value, dict):
        for key, child in value.items():
            if not isinstance(key, str) or not key.strip():
                raise ValueError(f"{path} 的对象键必须是非空文本")
            _finite_tree(child, f"{path}.{key}")
        return
    if isinstance(value, list):
        for index, child in enumerate(value):
            _finite_tree(child, f"{path}[{index}]")
        return
    raise ValueError(f"{path} 仅支持 JSON 可序列化的数据类型")



class ReliabilityInterruptionRequest(BaseModel):
    reason: str = Field(min_length=10, max_length=4000)

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 10:
            raise ValueError("中断/恢复说明至少填写 10 个字符")
        return value





class ReliabilityReportRevisionRequest(BaseModel):
    reason: str = Field(min_length=10, max_length=4000)

    @field_validator("reason")
    @classmethod
    def clean_revision_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 10:
            raise ValueError("报告修订原因至少填写 10 个字符")
        return value




class ReliabilityObservationCorrectionCreate(BaseModel):
    observation_id: int = Field(gt=0)
    field_name: str = Field(min_length=1, max_length=200)
    proposed_value: Any
    reason: str = Field(min_length=10, max_length=4000)
    evidence_reference: str = Field(min_length=3, max_length=1000)

    @field_validator("field_name", "reason", "evidence_reference")
    @classmethod
    def clean_correction_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("更正字段、原因和证据引用不能为空")
        return value

    @field_validator("reason")
    @classmethod
    def meaningful_correction_reason(cls, value: str) -> str:
        if len(value) < 10:
            raise ValueError("数据更正原因至少填写 10 个字符")
        return value

    @field_validator("evidence_reference")
    @classmethod
    def meaningful_evidence_reference(cls, value: str) -> str:
        if len(value) < 3:
            raise ValueError("必须提供可追溯的更正证据引用")
        return value

    @field_validator("proposed_value")
    @classmethod
    def validate_proposed_json(cls, value: Any) -> Any:
        _finite_tree(value, "proposed_value")
        return value


class ReliabilityObservationCorrectionDecision(BaseModel):
    decision: str
    notes: str = Field(min_length=3, max_length=2000)

    @field_validator("notes")
    @classmethod
    def clean_correction_decision_notes(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("更正审核意见至少填写 3 个字符")
        return value


class ReliabilityCorrectionImpactAssessment(BaseModel):
    decision: str = Field(pattern="^(no_additional_nc|existing_nc_sufficient|follow_up_required|new_nc_required)$")
    notes: str = Field(min_length=10, max_length=4000)
    evidence_reference: str = Field(min_length=3, max_length=1000)

    @field_validator("notes", "evidence_reference")
    @classmethod
    def clean_impact_assessment_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("影响评估说明和证据引用不能为空")
        return value


class ReliabilityReportDecision(BaseModel):
    decision: str
    notes: str = Field(min_length=3, max_length=2000)

    @field_validator("notes")
    @classmethod
    def clean_notes(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("审核意见至少填写 3 个字符")
        return value



class ReliabilityReportDeliveryCreate(BaseModel):
    channel: str
    recipient_name: str = Field(min_length=1, max_length=200)
    recipient_email: str | None = Field(default=None, max_length=320)
    evidence_reference: str = Field(min_length=3, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("channel")
    @classmethod
    def validate_channel(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"email", "portal", "physical"}:
            raise ValueError("交付方式只能是 email、portal 或 physical")
        return value

    @field_validator("recipient_name", "evidence_reference")
    @classmethod
    def clean_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("接收人和交付凭证不能为空")
        return value

    @field_validator("recipient_email")
    @classmethod
    def clean_email(cls, value: str | None) -> str | None:
        value = value.strip() if value else None
        return value or None

    @model_validator(mode="after")
    def require_email_for_email_channel(self):
        if self.channel == "email" and not self.recipient_email:
            raise ValueError("邮件交付必须记录接收邮箱")
        return self




class ReliabilityReportNoticeNotification(BaseModel):
    evidence_reference: str = Field(min_length=3, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("evidence_reference")
    @classmethod
    def clean_notice_evidence(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("必须填写客户通知凭证引用")
        return value


class ReliabilityReportNoticeAcknowledgement(BaseModel):
    acknowledgement_reference: str = Field(min_length=3, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("acknowledgement_reference")
    @classmethod
    def clean_acknowledgement_reference(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("必须填写客户确认凭证引用")
        return value


class ReliabilityStudyCreate(BaseModel):
    study_number: str = Field(min_length=3, max_length=100)
    sample_id: int = Field(gt=0)
    aliquot_id: int | None = Field(default=None, gt=0)
    product_id: int = Field(gt=0)
    sample_quantity: int = Field(gt=0)
    test_standard: str = Field(min_length=2, max_length=120)
    test_type: str = Field(min_length=2, max_length=60)
    stress_conditions: dict[str, Any] = Field(min_length=1)
    planned_duration_hours: float = Field(gt=0, allow_inf_nan=False)
    planned_observation_hours: list[float] = Field(min_length=1, max_length=100)
    specification_revision: str = Field(min_length=1, max_length=40)
    equipment_id: int = Field(gt=0)
    method_document_id: int = Field(gt=0)
    method_version: str = Field(min_length=1, max_length=40)

    @field_validator("study_number", "test_standard", "test_type", "specification_revision", "method_version")
    @classmethod
    def trim_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("字段不能为空")
        return value

    @model_validator(mode="after")
    def validate_plan(self):
        if self.test_type not in TEST_TYPES:
            raise ValueError("不支持的可靠性试验类型")
        if any(not math.isfinite(point) or point < 0 or point > self.planned_duration_hours for point in self.planned_observation_hours):
            raise ValueError("观察时间点必须是计划总时长内的有限非负数")
        if self.planned_observation_hours != sorted(set(self.planned_observation_hours)):
            raise ValueError("观察时间点必须唯一且按升序排列")
        _finite_tree(self.stress_conditions)
        return self


class ReliabilityObservationCreate(BaseModel):
    unit_identifier: str = Field(min_length=1, max_length=120)
    observation_time_hours: float = Field(ge=0, allow_inf_nan=False)
    result: str = Field(pattern="^(pass|fail)$")
    measurements: dict[str, Any] = Field(default_factory=dict)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("unit_identifier")
    @classmethod
    def clean_unit(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("单颗编号不能为空")
        return value

    @field_validator("measurements")
    @classmethod
    def finite_measurements(cls, value: dict[str, Any]) -> dict[str, Any]:
        _finite_tree(value)
        return value


def _match_planned_reliability_timepoint(planned_timepoints: list[float], submitted_timepoint: float) -> float | None:
    """Normalize near-equal imported/manual times to the exact approved plan value."""
    return next(
        (point for point in planned_timepoints if math.isclose(submitted_timepoint, point, rel_tol=0.0, abs_tol=1e-6)),
        None,
    )


def _validate_reliability_specimen_quantity(received_quantity: int, study_quantity: int, required_quantity: int) -> None:
    if required_quantity < 0:
        raise HTTPException(409, "已批准规格中的可靠性试验样品数量要求无效")
    if study_quantity > received_quantity:
        raise HTTPException(409, "可靠性试验样品数量超过客户实际送检数量")
    if required_quantity and study_quantity < required_quantity:
        raise HTTPException(
            409,
            f"可靠性试验计划样品数量（{study_quantity}）低于批准规格要求（{required_quantity}）",
        )


def _validate_reliability_sample_allocation(
    received_quantity: int, reserved_quantity: int, requested_quantity: int
) -> None:
    """Prevent overlapping reliability study reservations."""
    if received_quantity <= 0 or reserved_quantity < 0 or requested_quantity <= 0:
        raise HTTPException(409, "可靠性试验样品数量分配数据无效")
    remaining = received_quantity - reserved_quantity
    if requested_quantity > remaining:
        raise HTTPException(
            409,
            f"可靠性试验样品数量超出可分配余量：送检 {received_quantity} pcs，"
            f"已有可靠性试验已占用 {reserved_quantity} pcs，当前最多可分配 {max(remaining, 0)} pcs",
        )


def _validate_reliability_aliquot_allocation(
    aliquot_quantity: int, reserved_quantity: int, requested_quantity: int
) -> None:
    """Keep reliability reservations within one approved physical aliquot."""
    _validate_reliability_sample_allocation(
        aliquot_quantity, reserved_quantity, requested_quantity
    )


def _validate_reliability_unaliquoted_allocation(
    sample_quantity: int, aliquot_allocated_quantity: int,
    reserved_quantity: int, requested_quantity: int,
) -> None:
    """Reserve only specimens not already assigned to any physical aliquot."""
    if aliquot_allocated_quantity < 0 or aliquot_allocated_quantity > sample_quantity:
        raise HTTPException(409, "母样品分样数量汇总异常，无法分配可靠性试验样品")
    _validate_reliability_sample_allocation(
        sample_quantity - aliquot_allocated_quantity,
        reserved_quantity, requested_quantity,
    )


def _validate_reliability_retention_conflict(
    has_whole_sample_retention: bool, has_target_aliquot_retention: bool
) -> None:
    if has_whole_sample_retention or has_target_aliquot_retention:
        raise HTTPException(409, "样品或目标分样已进入留样流程，不能重复分配给可靠性试验")


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None or value.utcoffset() is None:
        # Legacy database values are interpreted as UTC, never as server-local time.
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _validate_reliability_equipment_readiness(
    *, status: str | None, calibration_due_at: datetime | None,
    maintenance_due_at: datetime | None, now: datetime,
) -> None:
    """Reject equipment at the exact expiry instant, matching all lab interlocks."""
    calibration_due = _as_utc(calibration_due_at)
    maintenance_due = _as_utc(maintenance_due_at)
    current = _as_utc(now)
    if (
        status != "available"
        or calibration_due is None
        or calibration_due <= current
        or (maintenance_due is not None and maintenance_due <= current)
    ):
        raise HTTPException(409, "可靠性试验设备必须可用、校准有效且处于维护周期内")


def _locked_reliability_study_for_sample_query(*, sample_id: int, study_id: int):
    """Lock a reliability study only when it belongs to the already-locked sample."""
    return select(LaboratoryReliabilityStudy).where(
        LaboratoryReliabilityStudy.id == study_id,
        LaboratoryReliabilityStudy.sample_id == sample_id,
    ).with_for_update()


async def _lock_reliability_study_with_sample(db: AsyncSession, study_id: int):
    """Acquire sample then study locks to match all sample lifecycle workflows."""
    snapshot = await db.get(LaboratoryReliabilityStudy, study_id)
    if snapshot is None:
        return None
    sample = await db.scalar(
        select(Sample).where(Sample.id == snapshot.sample_id).with_for_update()
    )
    if sample is None:
        return None
    return await db.scalar(
        _locked_reliability_study_for_sample_query(
            sample_id=sample.id, study_id=study_id
        )
    )


def _locked_reliability_report_query(report_id: int):
    """Serialize reliability report review, approval and submission transitions."""
    return select(LaboratoryReliabilityReport).where(
        LaboratoryReliabilityReport.id == report_id
    ).with_for_update()

async def _lock_reliability_report_quality_context(
    db: AsyncSession, report_id: int,
) -> tuple[LaboratoryReliabilityReport, LaboratoryReliabilityStudy, list[dict[str, Any]]] | None:
    """Lock equipment and impact assessments before report rows for quality decisions.

    Calibration-impact workflows use equipment -> calibration/assessment -> reliability
    evidence ordering. Report decisions must follow the same parent-first order so a
    pending assessment cannot be inserted or reviewed concurrently past the quality gate.
    """
    candidate = await db.get(LaboratoryReliabilityReport, report_id)
    if candidate is None:
        return None
    study = await db.get(LaboratoryReliabilityStudy, candidate.study_id)
    if study is None:
        raise HTTPException(409, "可靠性报告关联的试验不存在")
    equipment = await db.scalar(
        select(Equipment).where(Equipment.id == study.equipment_id).with_for_update()
    )
    if equipment is None:
        raise HTTPException(409, "可靠性报告关联的试验设备不存在")
    assessments = list((await db.scalars(
        select(EquipmentCalibrationImpactAssessment)
        .where(
            EquipmentCalibrationImpactAssessment.equipment_id == equipment.id,
            EquipmentCalibrationImpactAssessment.status.in_(["pending", "reviewed"]),
        )
        .order_by(EquipmentCalibrationImpactAssessment.id)
        .with_for_update()
    )).all())
    evidence = _validate_reliability_calibration_impact_scope(
        study_id=study.id, report_id=report_id, assessments=assessments,
    )
    return candidate, study, evidence



async def _lock_reliability_correction_source(db: AsyncSession, correction: LaboratoryReliabilityObservationCorrection):
    """Lock study before observation, matching report snapshot and import workflows.

    The correction's observation ID is pre-read only to discover its study parent.
    Both relationships are revalidated after acquiring locks to reject stale links.
    """
    candidate = await db.get(LaboratoryReliabilityObservation, correction.observation_id)
    if candidate is None:
        raise HTTPException(409, "更正所引用的原始观察记录已不存在")
    study = await _lock_reliability_study_with_sample(db, candidate.study_id)
    if study is None:
        raise HTTPException(409, "可靠性试验记录不存在，不能评估更正影响")
    observation = await db.scalar(
        select(LaboratoryReliabilityObservation).where(
            LaboratoryReliabilityObservation.id == correction.observation_id
        ).with_for_update()
    )
    if observation is None or observation.study_id != study.id:
        raise HTTPException(409, "原始观察记录与可靠性试验的关联在加锁期间发生变化")
    return study, observation


def _locked_reliability_report_series_query(report_code: str):
    """Serialize all revisions sharing a report code in deterministic version order."""
    return select(LaboratoryReliabilityReport).where(
        LaboratoryReliabilityReport.report_code == report_code
    ).order_by(
        LaboratoryReliabilityReport.version, LaboratoryReliabilityReport.id
    ).with_for_update()


def _locked_reliability_notice_reports_query(report_ids: set[int] | list[int]):
    """Lock both sides of a replacement notice in report-version order."""
    return select(LaboratoryReliabilityReport).where(
        LaboratoryReliabilityReport.id.in_(sorted(set(report_ids)))
    ).order_by(
        LaboratoryReliabilityReport.version, LaboratoryReliabilityReport.id
    ).with_for_update()


def _locked_reliability_specification_query(product_id: int, revision: str):
    """Keep the approved product specification stable while a study gate is checked."""
    return select(ICOptocouplerSpecification).where(
        ICOptocouplerSpecification.product_id == product_id,
        ICOptocouplerSpecification.specification_revision == revision,
    ).with_for_update()


def _locked_reliability_method_query(document_id: int):
    """Serialize method-version checks with controlled-document changes."""
    return select(ControlledDocument).where(
        ControlledDocument.id == document_id
    ).with_for_update()


def _locked_reliability_equipment_query(equipment_id: int):
    """Serialize equipment readiness checks with maintenance/calibration state changes."""
    return select(Equipment).where(
        Equipment.id == equipment_id
    ).with_for_update()


def _validate_reliability_calibration_impact_scope(*, study_id: int, report_id: int | None, assessments: list[Any]) -> list[dict[str, Any]]:
    """Block reliability evidence while a linked calibration impact remains unresolved."""
    evidence: list[dict[str, Any]] = []
    blocked: list[int] = []
    for assessment in assessments:
        study_scope = set(assessment.candidate_reliability_study_ids or [])
        report_scope = set(assessment.affected_reliability_report_ids or [])
        if study_id not in study_scope and (report_id is None or report_id not in report_scope):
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
            "可靠性试验/报告关联的校准影响评估尚未形成可放行的无影响结论："
            + ", ".join(str(item_id) for item_id in sorted(set(blocked))),
        )
    return evidence


async def _ensure_reliability_calibration_impact_clear(
    db: AsyncSession,
    study: LaboratoryReliabilityStudy,
    *,
    report_id: int | None = None,
    block_pending_equipment_wide: bool = False,
) -> list[dict[str, Any]]:
    assessments = list((await db.scalars(
        select(EquipmentCalibrationImpactAssessment)
        .where(
            EquipmentCalibrationImpactAssessment.equipment_id == study.equipment_id,
            EquipmentCalibrationImpactAssessment.status.in_(["pending", "reviewed"]),
        )
        .order_by(EquipmentCalibrationImpactAssessment.id)
    )).all())
    if block_pending_equipment_wide:
        pending_ids = [item.id for item in assessments if item.status == "pending"]
        if pending_ids:
            raise HTTPException(
                409,
                "可靠性试验设备存在待审核的校准影响评估，暂不能启动、恢复或继续记录："
                + ", ".join(str(item_id) for item_id in pending_ids),
            )
    return _validate_reliability_calibration_impact_scope(
        study_id=study.id, report_id=report_id, assessments=assessments,
    )


async def _validate_study_context(db: AsyncSession, study: LaboratoryReliabilityStudy, actor: User, *, authorize: bool = True):
    sample = await db.scalar(select(Sample).where(Sample.id == study.sample_id).with_for_update())
    product = await db.get(ICProduct, study.product_id)
    if sample is None or product is None:
        raise HTTPException(404, "客户样品或实验室产品目录不存在")
    if sample.receipt_status != "accepted" or sample.status not in {"accepted_for_testing", "in_testing"}:
        raise HTTPException(409, "客户样品必须已完成独立验收且允许检测")
    await _ensure_no_pending_sample_custody_transfer(db, sample.id)
    await _ensure_no_open_sample_disposition(db, sample.id, study.aliquot_id)
    await _ensure_no_open_ordinary_test_tasks(db, sample.id)
    whole_sample_retention = await db.scalar(select(SampleRetentionPlan.id).where(
        SampleRetentionPlan.sample_id == sample.id,
        SampleRetentionPlan.aliquot_id.is_(None),
        SampleRetentionPlan.status.in_(["draft", "active"]),
    ).limit(1))
    if whole_sample_retention is not None:
        raise HTTPException(409, "母样品已进入整体留样流程，不能启动或恢复可靠性试验")
    contract = await db.scalar(select(Contract).where(Contract.id == sample.contract_id).with_for_update())
    if contract is None or contract.customer_id != sample.customer_id or contract.review_status != "accepted":
        raise HTTPException(409, "客户合同必须保持已接受状态")
    if "opto" not in product.device_family.casefold() or sample.model.strip().casefold() not in {product.product_code.strip().casefold(), product.product_name.strip().casefold()}:
        raise HTTPException(422, "可靠性试验产品必须与客户送检的光电耦合器型号一致")
    if study.sample_quantity > sample.quantity:
        raise HTTPException(409, "可靠性试验样品数量超过客户实际送检数量")
    whole_sample_retention = await db.scalar(select(SampleRetentionPlan.id).where(
        SampleRetentionPlan.sample_id == sample.id,
        SampleRetentionPlan.aliquot_id.is_(None),
        SampleRetentionPlan.status.in_(["draft", "active"]),
    ).limit(1))
    target_aliquot_retention = None
    if study.aliquot_id is not None:
        target_aliquot_retention = await db.scalar(select(SampleRetentionPlan.id).where(
            SampleRetentionPlan.sample_id == sample.id,
            SampleRetentionPlan.aliquot_id == study.aliquot_id,
            SampleRetentionPlan.status.in_(["draft", "active"]),
        ).limit(1))
    _validate_reliability_retention_conflict(
        whole_sample_retention is not None, target_aliquot_retention is not None
    )
    if study.aliquot_id is not None:
        aliquot = await db.scalar(select(SampleAliquot).where(
            SampleAliquot.id == study.aliquot_id,
            SampleAliquot.sample_id == sample.id,
        ).with_for_update())
        if aliquot is None or aliquot.status != "available":
            raise HTTPException(409, "可靠性试验关联分样已不存在或不再可用")
        retained = await db.scalar(select(SampleRetentionPlan.id).where(
            SampleRetentionPlan.sample_id == sample.id,
            SampleRetentionPlan.aliquot_id == aliquot.id,
            SampleRetentionPlan.status.in_(["draft", "active"]),
        ).limit(1))
        if retained is not None:
            raise HTTPException(409, "可靠性试验关联分样已进入留样流程")
    spec = await db.scalar(_locked_reliability_specification_query(product.id, study.specification_revision))
    if spec is None or spec.status != "approved":
        raise HTTPException(409, "可靠性试验必须引用当前有效的已批准规格版本")
    method = await db.scalar(_locked_reliability_method_query(study.method_document_id))
    if method is None or method.status != "active" or method.current_version != study.method_version:
        raise HTTPException(409, "可靠性试验方法必须是版本完全匹配的有效受控文件")
    equipment = await db.scalar(_locked_reliability_equipment_query(study.equipment_id))
    await _ensure_reliability_calibration_impact_clear(db, study, block_pending_equipment_wide=True)
    now = datetime.now(timezone.utc)
    _validate_reliability_equipment_readiness(
        status=equipment.status if equipment else None,
        calibration_due_at=equipment.calibration_due_at if equipment else None,
        maintenance_due_at=equipment.maintenance_due_at if equipment else None,
        now=now,
    )
    if authorize:
        await require_current_authorization(db, user_id=actor.id, test_type="reliability", method_code=method.document_code)
    return sample, product, method, equipment, spec


def _parse_measurements(value: Any) -> dict[str, Any]:
    if value in (None, ""):
        return {}
    if isinstance(value, dict):
        result = value
    elif isinstance(value, str):
        try:
            result = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError("measurements 列必须是有效 JSON 对象") from exc
    else:
        raise ValueError("measurements 必须是 JSON 对象或 JSON 文本")
    if not isinstance(result, dict):
        raise ValueError("measurements 必须是 JSON 对象")
    _finite_tree(result)
    return result


def _parse_reliability_rows(headers: list[str], rows: list[list[Any]], mapping: dict[str, str]) -> list[dict[str, Any]]:
    normalized_headers = [_normalize_header(header) for header in headers]
    if any(not header for header in normalized_headers):
        raise HTTPException(422, "可靠性导出文件包含空白列名，请先修正原始文件")
    if len(normalized_headers) != len(set(normalized_headers)):
        raise HTTPException(422, "可靠性导出文件包含重复列名，无法安全确定数据来源")
    mapped_headers = [_normalize_header(value) for value in mapping.values()]
    if len(mapped_headers) != len(set(mapped_headers)):
        raise HTTPException(422, "可靠性导入列映射存在重复源列，请为每个字段指定唯一列名")
    header_indexes = {header: index for index, header in enumerate(normalized_headers)}
    indexes: dict[str, int] = {}
    for field in ("unit_identifier", "observation_time_hours", "result"):
        header = mapping.get(field, field)
        index = header_indexes.get(_normalize_header(header))
        if index is None:
            raise HTTPException(422, f"找不到必需列 {field}，请在列映射中指定对应标题")
        indexes[field] = index
    for field in ("measurements", "notes", "observed_at"):
        header = mapping.get(field, field)
        if _normalize_header(header) in header_indexes:
            indexes[field] = header_indexes[_normalize_header(header)]
    parsed = []
    for source_row, values in enumerate(rows, start=2):
        if not any(value not in (None, "") for value in values):
            continue
        raw = {field: values[index] if index < len(values) else None for field, index in indexes.items()}
        item: dict[str, Any] = {"source_row": source_row, "unit_identifier": "", "observation_time_hours": None, "result": None, "measurements": {}, "notes": None, "observed_at": None, "measurement_time_basis": "import_time_fallback", "errors": []}
        try:
            unit = str(raw.get("unit_identifier") or "").strip()
            if not unit:
                raise ValueError("单颗编号不能为空")
            if len(unit) > 120:
                raise ValueError("单颗编号不能超过 120 个字符")
            raw_timepoint = raw.get("observation_time_hours")
            if isinstance(raw_timepoint, bool):
                raise ValueError("观察时间点必须是数值，不能使用布尔值")
            timepoint = float(raw_timepoint)
            if not math.isfinite(timepoint) or timepoint < 0:
                raise ValueError("观察时间点必须是有限非负数")
            result = str(raw.get("result") or "").strip().casefold()
            result = {"passed": "pass", "ok": "pass", "合格": "pass", "通过": "pass", "failed": "fail", "ng": "fail", "不合格": "fail", "失败": "fail"}.get(result, result)
            if result not in {"pass", "fail"}:
                raise ValueError("判定列仅支持 PASS/FAIL、OK/NG、合格/不合格")
            observed_at = _parse_source_timestamp(raw.get("observed_at"))
            item.update({
                "unit_identifier": unit, "observation_time_hours": timepoint,
                "result": result, "measurements": _parse_measurements(raw.get("measurements")),
                "notes": str(raw.get("notes")).strip()[:2000] if raw.get("notes") not in (None, "") else None,
                "observed_at": observed_at,
                "measurement_time_basis": "source_export" if observed_at else "import_time_fallback",
            })
        except Exception as exc:
            item["errors"].append(str(exc))
        parsed.append(item)
    if not parsed:
        raise HTTPException(422, "导出文件没有有效数据行")
    return parsed


def _normalize_and_validate_reliability_import_rows(
    rows: list[dict[str, Any]],
    planned_observation_hours: list[float],
    existing_keys: set[tuple[str, float]],
) -> None:
    """Normalize planned timepoints before checking duplicates across old and new rows."""
    for row in rows:
        matched_timepoint = _match_planned_reliability_timepoint(
            planned_observation_hours, row["observation_time_hours"]
        )
        if matched_timepoint is None:
            raise HTTPException(409, "批次中的观察时间点已不符合当前试验计划")
        row["observation_time_hours"] = matched_timepoint
        key = (row["unit_identifier"], matched_timepoint)
        if key in existing_keys:
            raise HTTPException(409, "预览后该单颗样品时间点已被其他记录占用，请重新预览")
        existing_keys.add(key)


def _validate_reliability_import_preview_integrity(batch: LaboratoryReliabilityImportBatch, planned_observation_hours: list[float]) -> None:
    """Verify that persisted preview rows still match the immutable uploaded source file."""
    raw_data = batch.raw_file_data
    if len(raw_data) != batch.file_size or hashlib.sha256(raw_data).hexdigest() != batch.sha256:
        raise HTTPException(409, "可靠性导入原始文件与预览记录不一致，请重新上传并预览")
    try:
        headers, source_rows = _read_export_file(batch.original_filename, raw_data)
        reparsed = _parse_reliability_rows(headers, source_rows, batch.column_mapping)
    except Exception as exc:
        raise HTTPException(409, "可靠性导入原始文件无法按预览配置重新解析，请重新预览") from exc
    if not reparsed or not batch.parsed_rows or headers != batch.source_headers or len(reparsed) != batch.row_count or len(batch.parsed_rows) != batch.row_count:
        raise HTTPException(409, "可靠性导入批次必须包含至少一条观察数据行，且预览结构必须与原始文件一致")
    invalid_rows = 0
    for stored in batch.parsed_rows:
        if not isinstance(stored, dict) or not isinstance(stored.get("errors"), list):
            raise HTTPException(409, "可靠性导入逐行校验状态缺失或格式异常，请重新预览")
        if any(not isinstance(error, str) or not error.strip() for error in stored["errors"]):
            raise HTTPException(409, "可靠性导入逐行错误信息格式异常，请重新预览")
        if stored["errors"]:
            invalid_rows += 1
    if (
        batch.valid_count != batch.row_count - invalid_rows
        or batch.invalid_count != invalid_rows
        or batch.valid_count + batch.invalid_count != batch.row_count
    ):
        raise HTTPException(409, "可靠性导入批次统计与逐行校验结果不一致，请重新预览")
    for expected, stored in zip(reparsed, batch.parsed_rows):
        matched_timepoint = _match_planned_reliability_timepoint(
            planned_observation_hours, expected["observation_time_hours"]
        ) if not expected["errors"] else None
        if matched_timepoint is not None:
            expected["observation_time_hours"] = matched_timepoint
        expected_source_fields = {key: value for key, value in expected.items() if key != "errors"}
        stored_source_fields = {key: value for key, value in stored.items() if key != "errors"}
        if stored_source_fields != expected_source_fields:
            raise HTTPException(409, "可靠性导入解析数据已偏离原始文件，请重新预览")
        # Contextual preview errors (duplicate timepoints, sample limits and
        # elapsed-time checks) are revalidated at commit. Parser errors, however,
        # must never be removable from the persisted preview by editing its JSON.
        if not set(expected["errors"]).issubset(stored["errors"]):
            raise HTTPException(409, "可靠性导入预览遗漏了原始文件解析错误，请重新预览")


def _reliability_import_commit_audit_details(
    batch: LaboratoryReliabilityImportBatch,
    study: LaboratoryReliabilityStudy,
    observations: list[LaboratoryReliabilityObservation],
    *,
    actor_id: int,
    committed_at: datetime,
) -> dict[str, Any]:
    """Record the exact imported observation set and its source-file provenance."""
    return {
        "study_id": study.id,
        "study_number": study.study_number,
        "original_filename": batch.original_filename,
        "file_format": batch.file_format,
        "file_size": batch.file_size,
        "sha256": batch.sha256,
        "row_count": batch.row_count,
        "valid_count": batch.valid_count,
        "invalid_count": batch.invalid_count,
        "observation_ids": [item.id for item in observations],
        "source_file_rows": [item.source_file_row for item in observations],
        "unit_count": len({item.unit_identifier for item in observations}),
        "failed_observation_ids": [item.id for item in observations if item.result == "fail"],
        "source_export_timestamp_count": sum(
            1 for item in observations if item.measurement_time_basis == "source_export"
        ),
        "import_time_fallback_count": sum(
            1 for item in observations if item.measurement_time_basis == "import_time_fallback"
        ),
        "committed_by": actor_id,
        "committed_at": committed_at.isoformat(),
    }


def _study_view(study: LaboratoryReliabilityStudy) -> dict[str, Any]:
    return {
        "id": study.id, "study_number": study.study_number, "sample_id": study.sample_id,
        "aliquot_id": study.aliquot_id,
        "product_id": study.product_id, "sample_quantity": study.sample_quantity,
        "test_standard": study.test_standard, "test_type": study.test_type,
        "stress_conditions": study.stress_conditions, "planned_duration_hours": study.planned_duration_hours,
        "planned_observation_hours": study.planned_observation_hours,
        "specification_revision": study.specification_revision, "equipment_id": study.equipment_id,
        "method_document_id": study.method_document_id, "method_version": study.method_version,
        "status": study.status, "started_at": study.started_at, "completed_at": study.completed_at,
        "created_by": study.created_by, "created_at": study.created_at,
    }


@router.post("/studies", status_code=201)
async def create_laboratory_reliability_study(
    payload: ReliabilityStudyCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.reliability.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(select(Sample).where(Sample.id == payload.sample_id).with_for_update())
    product = await db.get(ICProduct, payload.product_id)
    if sample is None or product is None:
        raise HTTPException(404, "客户样品或实验室产品目录不存在")
    if sample.receipt_status != "accepted" or sample.status not in {"accepted_for_testing", "in_testing"}:
        raise HTTPException(409, "只有已独立验收的客户样品可以建立可靠性试验")
    await _ensure_no_pending_sample_custody_transfer(db, sample.id)
    await _ensure_no_open_sample_disposition(db, sample.id, payload.aliquot_id)
    await _ensure_no_open_ordinary_test_tasks(db, sample.id)
    whole_sample_retention = await db.scalar(select(SampleRetentionPlan.id).where(
        SampleRetentionPlan.sample_id == sample.id,
        SampleRetentionPlan.aliquot_id.is_(None),
        SampleRetentionPlan.status.in_(["draft", "active"]),
    ).limit(1))
    if whole_sample_retention is not None:
        raise HTTPException(409, "母样品已有整体留样计划，不能再分配给可靠性试验")
    contract = await db.get(Contract, sample.contract_id)
    if contract is None or contract.customer_id != sample.customer_id or contract.review_status != "accepted":
        raise HTTPException(409, "客户样品必须关联有效且已接受的客户合同")
    if "opto" not in product.device_family.casefold() or sample.model.strip().casefold() not in {product.product_code.strip().casefold(), product.product_name.strip().casefold()}:
        raise HTTPException(422, "产品目录与客户送检光电耦合器型号不匹配")
    if payload.sample_quantity > sample.quantity:
        raise HTTPException(422, "试验样品数量不能超过客户实际送检数量")
    if await db.scalar(select(LaboratoryReliabilityStudy.id).where(LaboratoryReliabilityStudy.study_number == payload.study_number)):
        raise HTTPException(409, "可靠性试验编号已存在")
    spec = await db.scalar(select(ICOptocouplerSpecification).where(ICOptocouplerSpecification.product_id == product.id, ICOptocouplerSpecification.specification_revision == payload.specification_revision, ICOptocouplerSpecification.status == "approved").with_for_update())
    if spec is None:
        raise HTTPException(409, "必须选择已批准的光电耦合器规格版本")
    _validate_reliability_specimen_quantity(sample.quantity, payload.sample_quantity, spec.required_sample_quantity)
    open_statuses = ["planned", "in_progress", "paused", "completed"]
    whole_sample_retention = await db.scalar(select(SampleRetentionPlan.id).where(
        SampleRetentionPlan.sample_id == sample.id,
        SampleRetentionPlan.aliquot_id.is_(None),
        SampleRetentionPlan.status.in_(["draft", "active"]),
    ).limit(1))
    target_aliquot_retention = None
    if payload.aliquot_id is not None:
        target_aliquot_retention = await db.scalar(select(SampleRetentionPlan.id).where(
            SampleRetentionPlan.sample_id == sample.id,
            SampleRetentionPlan.aliquot_id == payload.aliquot_id,
            SampleRetentionPlan.status.in_(["draft", "active"]),
        ).limit(1))
    _validate_reliability_retention_conflict(
        whole_sample_retention is not None, target_aliquot_retention is not None
    )
    if payload.aliquot_id is not None:
        aliquot = await db.scalar(
            select(SampleAliquot).where(
                SampleAliquot.id == payload.aliquot_id,
                SampleAliquot.sample_id == sample.id,
            ).with_for_update()
        )
        if aliquot is None or aliquot.status != "available":
            raise HTTPException(409, "可靠性试验必须关联同一母样品下已批准且可用的分样")
        retained = await db.scalar(select(SampleRetentionPlan.id).where(
            SampleRetentionPlan.sample_id == sample.id,
            SampleRetentionPlan.aliquot_id == aliquot.id,
            SampleRetentionPlan.status.in_(["draft", "active"]),
        ).limit(1))
        if retained is not None:
            raise HTTPException(409, "该分样已有留样计划，不可重复分配给可靠性试验")
        reserved_quantity = int(await db.scalar(
            select(func.coalesce(func.sum(LaboratoryReliabilityStudy.sample_quantity), 0)).where(
                LaboratoryReliabilityStudy.aliquot_id == aliquot.id,
                LaboratoryReliabilityStudy.status.in_(open_statuses),
            )
        ) or 0)
        _validate_reliability_aliquot_allocation(
            aliquot.quantity, reserved_quantity, payload.sample_quantity
        )
    else:
        aliquot_allocated_quantity = int(await db.scalar(
            select(func.coalesce(func.sum(SampleAliquot.quantity), 0)).where(
                SampleAliquot.sample_id == sample.id
            )
        ) or 0)
        reserved_quantity = int(await db.scalar(
            select(func.coalesce(func.sum(LaboratoryReliabilityStudy.sample_quantity), 0)).where(
                LaboratoryReliabilityStudy.sample_id == sample.id,
                LaboratoryReliabilityStudy.aliquot_id.is_(None),
                LaboratoryReliabilityStudy.status.in_(open_statuses),
            )
        ) or 0)
        _validate_reliability_unaliquoted_allocation(
            sample.quantity, aliquot_allocated_quantity,
            reserved_quantity, payload.sample_quantity,
        )
    method = await db.scalar(select(ControlledDocument).where(ControlledDocument.id == payload.method_document_id).with_for_update())
    if method is None or method.status != "active" or method.current_version != payload.method_version:
        raise HTTPException(409, "必须选择版本完全匹配的有效受控试验方法")
    await require_current_authorization(db, user_id=actor.id, test_type="reliability", method_code=method.document_code)
    equipment = await db.scalar(select(Equipment).where(Equipment.id == payload.equipment_id).with_for_update())
    now = datetime.now(timezone.utc)
    _validate_reliability_equipment_readiness(
        status=equipment.status if equipment else None,
        calibration_due_at=equipment.calibration_due_at if equipment else None,
        maintenance_due_at=equipment.maintenance_due_at if equipment else None,
        now=now,
    )
    item = LaboratoryReliabilityStudy(**payload.model_dump(), status="planned", created_by=actor.id)
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        # The sample row lock serializes allocations for one sample; the database
        # unique constraint remains the final guard for globally unique study numbers.
        if "uq_laboratory_reliability_study_number" in str(exc) or "study_number" in str(exc).lower():
            raise HTTPException(409, "可靠性试验编号已存在") from exc
        raise
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.study.create", entity_type="laboratory_reliability_study", entity_id=str(item.id), details={"study_number": item.study_number, "sample_id": sample.id, "test_type": item.test_type})
    await db.commit()
    await db.refresh(item)
    return _study_view(item)


@router.get("/samples/{sample_id}/allocations")
async def list_reliability_sample_allocations(
    sample_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.reliability.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.get(Sample, sample_id)
    if sample is None:
        raise HTTPException(404, "客户送检样品不存在")
    reserved_statuses = ["planned", "in_progress", "paused", "completed"]
    aliquots = list((await db.scalars(
        select(SampleAliquot).where(
            SampleAliquot.sample_id == sample.id,
            SampleAliquot.status == "available",
        ).order_by(SampleAliquot.aliquot_code)
    )).all())
    results = []
    for aliquot in aliquots:
        reserved = int(await db.scalar(select(func.coalesce(
            func.sum(LaboratoryReliabilityStudy.sample_quantity), 0
        )).where(
            LaboratoryReliabilityStudy.aliquot_id == aliquot.id,
            LaboratoryReliabilityStudy.status.in_(reserved_statuses),
        )) or 0)
        retained = await db.scalar(select(SampleRetentionPlan.id).where(
            SampleRetentionPlan.sample_id == sample.id,
            SampleRetentionPlan.aliquot_id == aliquot.id,
            SampleRetentionPlan.status.in_(["draft", "active"]),
        ).limit(1))
        available = 0 if retained is not None else max(0, aliquot.quantity - reserved)
        results.append({
            "id": aliquot.id, "aliquot_code": aliquot.aliquot_code,
            "quantity": aliquot.quantity, "available_quantity": available,
            "purpose": aliquot.purpose, "storage_location": aliquot.storage_location,
        })
    allocated = int(await db.scalar(select(func.coalesce(
        func.sum(SampleAliquot.quantity), 0
    )).where(SampleAliquot.sample_id == sample.id)) or 0)
    unaliquoted_reserved = int(await db.scalar(select(func.coalesce(
        func.sum(LaboratoryReliabilityStudy.sample_quantity), 0
    )).where(
        LaboratoryReliabilityStudy.sample_id == sample.id,
        LaboratoryReliabilityStudy.aliquot_id.is_(None),
        LaboratoryReliabilityStudy.status.in_(reserved_statuses),
    )) or 0)
    return {
        "sample_id": sample.id,
        "sample_quantity": sample.quantity,
        "unaliquoted_available_quantity": max(0, sample.quantity - allocated - unaliquoted_reserved),
        "aliquots": results,
    }


@router.get("/studies/paged")
async def list_laboratory_reliability_studies_paged(
    _: Annotated[User, Depends(require_permission("laboratory.reliability.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    sample_id: int | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    filters = []
    if sample_id is not None:
        filters.append(LaboratoryReliabilityStudy.sample_id == sample_id)
    total = await db.scalar(select(func.count(LaboratoryReliabilityStudy.id)).where(*filters))
    rows = list((await db.scalars(select(LaboratoryReliabilityStudy).where(*filters).order_by(
        LaboratoryReliabilityStudy.created_at.desc(), LaboratoryReliabilityStudy.id.desc()
    ).offset(offset).limit(limit))).all())
    return {"items": [_study_view(row) for row in rows], "total": total or 0,
            "limit": limit, "offset": offset, "has_more": offset + len(rows) < (total or 0)}


@router.get("/studies")
async def list_laboratory_reliability_studies(
    _: Annotated[User, Depends(require_permission("laboratory.reliability.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    sample_id: int | None = None,
):
    query = select(LaboratoryReliabilityStudy).order_by(LaboratoryReliabilityStudy.created_at.desc(), LaboratoryReliabilityStudy.id.desc())
    if sample_id is not None:
        query = query.where(LaboratoryReliabilityStudy.sample_id == sample_id)
    return [_study_view(row) for row in await _load_complete_reliability_rows(db, query)]


@router.get("/studies/{study_id}")
async def get_laboratory_reliability_study(
    study_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.reliability.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    study = await db.get(LaboratoryReliabilityStudy, study_id)
    if study is None:
        raise HTTPException(404, "可靠性试验任务不存在")
    observations = list((await db.scalars(select(LaboratoryReliabilityObservation).where(LaboratoryReliabilityObservation.study_id == study.id).order_by(LaboratoryReliabilityObservation.unit_identifier, LaboratoryReliabilityObservation.observation_time_hours))).all())
    batches = list((await db.scalars(select(LaboratoryReliabilityImportBatch).where(LaboratoryReliabilityImportBatch.study_id == study.id).order_by(LaboratoryReliabilityImportBatch.id.desc()))).all())
    events = list((await db.scalars(select(LaboratoryReliabilityEvent).where(LaboratoryReliabilityEvent.study_id == study.id).order_by(LaboratoryReliabilityEvent.created_at, LaboratoryReliabilityEvent.id))).all())
    return {
        "study": {**_study_view(study), "started_at": study.started_at.isoformat() if study.started_at else None, "completed_at": study.completed_at.isoformat() if study.completed_at else None, "created_at": study.created_at.isoformat() if study.created_at else None},
        "events": [{
            "id": event.id, "event_type": event.event_type, "reason": event.reason,
            "event_data": event.event_data, "actor_user_id": event.actor_user_id,
            "created_at": event.created_at,
        } for event in events],
        "observations": [{
            "id": row.id, "unit_identifier": row.unit_identifier, "observation_time_hours": row.observation_time_hours,
            "result": row.result, "measurements": row.measurements, "notes": row.notes,
            "observed_at": row.observed_at, "measurement_time_basis": row.measurement_time_basis,
            "import_batch_id": row.import_batch_id, "source_file_row": row.source_file_row, "recorded_by": row.recorded_by,
        } for row in observations],
        "import_batches": [{
            "id": row.id, "original_filename": row.original_filename, "sha256": row.sha256,
            "row_count": row.row_count, "valid_count": row.valid_count, "invalid_count": row.invalid_count,
            "status": row.status, "imported_at": row.imported_at, "committed_at": row.committed_at,
        } for row in batches],
    }


@router.post("/studies/{study_id}/start")
async def start_laboratory_reliability_study(
    study_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.reliability.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    study = await _lock_reliability_study_with_sample(db, study_id)
    if study is None or study.status != "planned":
        raise HTTPException(409, "只有计划状态的可靠性试验可以启动")
    await _validate_study_context(db, study, actor)
    study.status, study.started_at = "in_progress", datetime.now(timezone.utc)
    db.add(LaboratoryReliabilityEvent(study_id=study.id, event_type="started", actor_user_id=actor.id, event_data={"status_from": "planned", "status_to": "in_progress"}))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.study.start", entity_type="laboratory_reliability_study", entity_id=str(study.id))
    await db.commit()
    await db.refresh(study)
    return _study_view(study)



@router.post("/studies/{study_id}/pause")
async def pause_laboratory_reliability_study(
    study_id: int,
    payload: ReliabilityInterruptionRequest,
    actor: Annotated[User, Depends(require_permission("laboratory.reliability.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    study = await _lock_reliability_study_with_sample(db, study_id)
    if study is None or study.status != "in_progress":
        raise HTTPException(409, "只有进行中的可靠性试验可以登记中断并暂停")
    study.status = "paused"
    db.add(LaboratoryReliabilityEvent(
        study_id=study.id, event_type="paused", reason=payload.reason,
        event_data={"status_from": "in_progress", "status_to": "paused"},
        actor_user_id=actor.id,
    ))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.study.pause", entity_type="laboratory_reliability_study", entity_id=str(study.id), details={"reason": payload.reason})
    await db.commit()
    await db.refresh(study)
    return _study_view(study)


@router.post("/studies/{study_id}/resume")
async def resume_laboratory_reliability_study(
    study_id: int,
    payload: ReliabilityInterruptionRequest,
    actor: Annotated[User, Depends(require_permission("laboratory.reliability.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    study = await _lock_reliability_study_with_sample(db, study_id)
    if study is None or study.status != "paused":
        raise HTTPException(409, "只有已暂停的可靠性试验可以恢复")
    await _validate_study_context(db, study, actor)
    study.status = "in_progress"
    db.add(LaboratoryReliabilityEvent(
        study_id=study.id, event_type="resumed", reason=payload.reason,
        event_data={"status_from": "paused", "status_to": "in_progress", "equipment_id": study.equipment_id, "method_document_id": study.method_document_id, "method_version": study.method_version},
        actor_user_id=actor.id,
    ))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.study.resume", entity_type="laboratory_reliability_study", entity_id=str(study.id), details={"reason": payload.reason})
    await db.commit()
    await db.refresh(study)
    return _study_view(study)


@router.get("/studies/{study_id}/schedule")
async def get_laboratory_reliability_schedule(
    study_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.reliability.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    study = await db.get(LaboratoryReliabilityStudy, study_id)
    if study is None:
        raise HTTPException(404, "可靠性试验任务不存在")
    rows = list((await db.scalars(select(LaboratoryReliabilityObservation).where(LaboratoryReliabilityObservation.study_id == study.id).order_by(LaboratoryReliabilityObservation.unit_identifier, LaboratoryReliabilityObservation.observation_time_hours))).all())
    units = sorted({row.unit_identifier for row in rows})
    recorded = {(row.unit_identifier, row.observation_time_hours): row for row in rows}
    started = _as_utc(study.started_at)
    elapsed = max(0.0, (datetime.now(timezone.utc) - started).total_seconds() / 3600) if started else 0.0
    checkpoints = []
    for unit in units:
        for point in study.planned_observation_hours:
            row = recorded.get((unit, point))
            checkpoints.append({
                "unit_identifier": unit, "observation_time_hours": point,
                "status": "recorded" if row else ("due" if elapsed >= point else "upcoming"),
                "result": row.result if row else None, "observation_id": row.id if row else None,
            })
    return {
        "study_id": study.id, "status": study.status, "elapsed_hours": round(elapsed, 3),
        "sample_quantity": study.sample_quantity, "observed_unit_count": len(units),
        "unassigned_sample_count": max(0, study.sample_quantity - len(units)),
        "planned_observation_hours": study.planned_observation_hours,
        "checkpoints": checkpoints,
        "missing_due_count": sum(1 for item in checkpoints if item["status"] == "due"),
    }


async def _find_reliability_observation_nonconformity(
    db: AsyncSession,
    observation: LaboratoryReliabilityObservation,
    actor_user_id: int | None = None,
) -> Nonconformity | None:
    nc = await db.scalar(select(Nonconformity).where(
        Nonconformity.laboratory_reliability_observation_id == observation.id
    ).with_for_update())
    if nc is not None:
        return nc
    # Backfill the deterministic key used by earlier releases, which created an NC
    # but did not persist a foreign-key link to the independent-lab observation.
    legacy_code = f"LAB-REL-NC-{observation.id:08d}"
    nc = await db.scalar(select(Nonconformity).where(Nonconformity.nc_code == legacy_code).with_for_update())
    if nc is not None:
        nc.laboratory_reliability_observation_id = observation.id
        await db.flush()
        if actor_user_id is not None:
            await write_audit(
                db, actor_user_id=actor_user_id,
                action="laboratory.reliability.nonconformity.legacy_link",
                entity_type="nonconformity", entity_id=str(nc.id),
                details={"observation_id": observation.id, "nc_code": nc.nc_code},
            )
        return nc
    return None


def _validate_reliability_nonconformity_sample_link(
    *, nc_sample_id: int | None, study_sample_id: int, observation_id: int,
    linked_observation_id: int | None,
) -> None:
    """Prevent a legacy/deterministic NC key from linking an unrelated customer sample."""
    if nc_sample_id is not None and nc_sample_id != study_sample_id:
        raise HTTPException(409, "可靠性观察记录命中的不符合项属于其他客户样品，已阻止错误关联")
    if linked_observation_id not in (None, observation_id):
        raise HTTPException(409, "不符合项已关联其他可靠性观察记录，不能重复绑定")


def _validate_reliability_correction_nonconformity_link(
    correction: LaboratoryReliabilityObservationCorrection,
    linked_nc: Nonconformity | None,
) -> None:
    """Prevent a correction from retaining a stale or cross-linked NC reference."""
    if correction.nonconformity_id is None:
        return
    if linked_nc is None or linked_nc.id != correction.nonconformity_id:
        raise HTTPException(409, "更正申请保存的不符合项编号与当前观察记录关联的不符合项不一致")


def _validate_reliability_nonconformity_for_observation(
    nc: Nonconformity,
    study: LaboratoryReliabilityStudy,
    observation: LaboratoryReliabilityObservation,
) -> None:
    """Validate both sample ownership and the exact observation FK for every reuse path."""
    _validate_reliability_nonconformity_sample_link(
        nc_sample_id=nc.sample_id,
        study_sample_id=study.sample_id,
        observation_id=observation.id,
        linked_observation_id=nc.laboratory_reliability_observation_id,
    )


async def _get_or_create_reliability_observation_nonconformity(
    db: AsyncSession,
    study: LaboratoryReliabilityStudy,
    observation: LaboratoryReliabilityObservation,
    actor: User,
    *,
    source: str = "laboratory_reliability_observation",
    detail: str | None = None,
) -> Nonconformity:
    existing = await _find_reliability_observation_nonconformity(db, observation, actor.id)
    if existing is not None:
        _validate_reliability_nonconformity_for_observation(existing, study, observation)
        return existing
    description = (
        f"独立实验室可靠性试验观察记录 #{observation.id}，单颗样品 {observation.unit_identifier}，"
        f"时间点 {observation.observation_time_hours} h。客户样品 ID={study.sample_id}，"
        f"试验类型={study.test_type}，标准={study.test_standard}，原始观察判定={observation.result}，"
        f"测量数据={observation.measurements}。请按实验室不符合工作流程评估影响并处置。"
    )
    if detail:
        description += f" 关联更正/评估：{detail}"
    nc = Nonconformity(
        nc_code=f"LAB-REL-NC-{observation.id:08d}",
        title=f"客户样品可靠性试验不符合项：{study.study_number}/{observation.unit_identifier}",
        description=description,
        source=source,
        sample_id=study.sample_id,
        laboratory_reliability_observation_id=observation.id,
        risk_level="medium",
        created_by=actor.id,
    )
    db.add(nc)
    await db.flush()
    db.add(NonconformityEvent(nonconformity_id=nc.id, event_type="created", actor_id=actor.id, details={"nc_code": nc.nc_code}))
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="laboratory.reliability.nonconformity.create",
        entity_type="nonconformity", entity_id=str(nc.id),
        details={"observation_id": observation.id, "study_id": study.id, "nc_code": nc.nc_code, "source": source, "detail": detail},
    )
    return nc


async def _record_failure_nonconformity(db: AsyncSession, study: LaboratoryReliabilityStudy, observation: LaboratoryReliabilityObservation, actor: User):
    return await _get_or_create_reliability_observation_nonconformity(db, study, observation, actor)


@router.post("/studies/{study_id}/observations", status_code=201)
async def add_laboratory_reliability_observation(
    study_id: int,
    payload: ReliabilityObservationCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.reliability.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    study = await _lock_reliability_study_with_sample(db, study_id)
    if study is None or study.status != "in_progress":
        raise HTTPException(409, "只有进行中的可靠性试验可以记录观察结果")
    await _validate_study_context(db, study, actor)
    matched_timepoint = _match_planned_reliability_timepoint(study.planned_observation_hours, payload.observation_time_hours)
    if matched_timepoint is None:
        raise HTTPException(422, "观察时间点不在批准的试验计划中")
    existing_units = set((await db.scalars(select(LaboratoryReliabilityObservation.unit_identifier).where(LaboratoryReliabilityObservation.study_id == study.id))).all())
    if payload.unit_identifier not in existing_units and len(existing_units) >= study.sample_quantity:
        raise HTTPException(409, "已记录的单颗样品数量不能超过试验计划数量")
    existing = await db.scalar(select(LaboratoryReliabilityObservation.id).where(LaboratoryReliabilityObservation.study_id == study.id, LaboratoryReliabilityObservation.unit_identifier == payload.unit_identifier, LaboratoryReliabilityObservation.observation_time_hours == matched_timepoint))
    if existing is not None:
        raise HTTPException(409, "该单颗样品在此时间点已有记录；原始记录不可覆盖")
    observed = LaboratoryReliabilityObservation(
        study_id=study.id, recorded_by=actor.id, observed_at=datetime.now(timezone.utc),
        measurement_time_basis="manual_entry", **{**payload.model_dump(), "observation_time_hours": matched_timepoint},
    )
    db.add(observed)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.observation.create", entity_type="laboratory_reliability_observation", entity_id=str(observed.id), details={"study_id": study.id, "unit_identifier": observed.unit_identifier, "timepoint": observed.observation_time_hours, "result": observed.result})
    if observed.result == "fail":
        await _record_failure_nonconformity(db, study, observed, actor)
    await db.commit()
    await db.refresh(observed)
    return {"id": observed.id, "study_id": observed.study_id, "unit_identifier": observed.unit_identifier, "observation_time_hours": observed.observation_time_hours, "result": observed.result, "measurements": observed.measurements, "observed_at": observed.observed_at}


@router.post("/studies/{study_id}/imports/preview", status_code=201)
async def preview_laboratory_reliability_export(
    study_id: int,
    file: Annotated[UploadFile, File()],
    actor: Annotated[User, Depends(require_permission("laboratory.reliability.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    column_mapping: Annotated[str, Form()] = "{}",
):
    study = await _lock_reliability_study_with_sample(db, study_id)
    if study is None or study.status != "in_progress":
        raise HTTPException(409, "只有进行中的可靠性试验可以导入测试系统数据")
    await _validate_study_context(db, study, actor)
    try:
        mapping = json.loads(column_mapping or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "column_mapping 必须是 JSON 对象") from exc
    if not isinstance(mapping, dict) or set(mapping) - IMPORT_FIELDS or any(not isinstance(value, str) or not value.strip() or len(value.strip()) > 128 for value in mapping.values()):
        raise HTTPException(422, "可靠性导入列映射包含不支持或空字段")
    data = await file.read(MAX_FILE_SIZE + 1)
    if not data or len(data) > MAX_FILE_SIZE:
        raise HTTPException(413, "导入文件必须非空且不超过 20 MiB")
    filename = PurePosixPath((file.filename or "").replace("\\", "/")).name[:255].replace(chr(13), "").replace(chr(10), "").replace('"', "_")
    headers, source_rows = _read_export_file(filename, data)
    parsed = _parse_reliability_rows(headers, source_rows, mapping)
    if not parsed:
        raise HTTPException(422, "可靠性导入文件必须至少包含一条观察数据行")
    seen = set()
    existing_observations = list((await db.scalars(select(LaboratoryReliabilityObservation).where(LaboratoryReliabilityObservation.study_id == study.id))).all())
    existing_units = {item.unit_identifier for item in existing_observations}
    existing_keys = {(item.unit_identifier, item.observation_time_hours) for item in existing_observations}
    started_at = _as_utc(study.started_at)
    for row in parsed:
        if row["errors"]:
            continue
        key = (row["unit_identifier"], row["observation_time_hours"])
        matching_timepoint = _match_planned_reliability_timepoint(study.planned_observation_hours, row["observation_time_hours"])
        if matching_timepoint is None:
            row["errors"].append("观察时间点不在批准的试验计划中")
        else:
            row["observation_time_hours"] = matching_timepoint
        key = (row["unit_identifier"], row["observation_time_hours"])
        if key in seen:
            row["errors"].append("文件内存在重复的单颗编号与观察时间点")
        seen.add(key)
        if key in existing_keys:
            row["errors"].append("数据库中已存在该单颗样品的该时间点记录")
        if row.get("observed_at") and started_at is not None:
            source_time = _as_utc(datetime.fromisoformat(row["observed_at"]))
            if source_time < started_at:
                row["errors"].append("源文件观察时间不能早于可靠性试验启动时间")
    new_units = existing_units | {row["unit_identifier"] for row in parsed if not row["errors"]}
    if len(new_units) > study.sample_quantity:
        for row in parsed:
            if row["unit_identifier"] not in existing_units:
                row["errors"].append("导入后单颗样品数量将超过试验计划数量")
    sha = hashlib.sha256(data).hexdigest()
    prior = await db.scalar(select(LaboratoryReliabilityImportBatch.id).where(LaboratoryReliabilityImportBatch.study_id == study.id, LaboratoryReliabilityImportBatch.sha256 == sha, LaboratoryReliabilityImportBatch.status == "committed"))
    if prior is not None:
        raise HTTPException(409, "该原始导出文件已成功导入此可靠性试验")
    valid = sum(1 for row in parsed if not row["errors"])
    batch = LaboratoryReliabilityImportBatch(
        study_id=study.id, original_filename=filename, file_format=PurePosixPath(filename).suffix.casefold().lstrip("."),
        content_type=file.content_type, file_size=len(data), sha256=sha, raw_file_data=data,
        source_headers=headers, column_mapping=mapping, parsed_rows=parsed, row_count=len(parsed),
        valid_count=valid, invalid_count=len(parsed)-valid, status="previewed", imported_by=actor.id,
    )
    db.add(batch)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.import.preview", entity_type="laboratory_reliability_import_batch", entity_id=str(batch.id), details={"study_id": study.id, "sha256": sha, "rows": len(parsed), "valid": valid})
    await db.commit()
    return {"id": batch.id, "study_id": study.id, "original_filename": filename, "sha256": sha, "row_count": batch.row_count, "valid_count": batch.valid_count, "invalid_count": batch.invalid_count, "status": batch.status, "rows": batch.parsed_rows}


@router.get("/imports/{batch_id}/source")
async def download_laboratory_reliability_import_source(
    batch_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.reliability.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    batch = await db.get(LaboratoryReliabilityImportBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "可靠性导入批次不存在")
    if hashlib.sha256(batch.raw_file_data).hexdigest() != batch.sha256:
        raise HTTPException(500, "可靠性原始文件完整性校验失败，请联系系统管理员")
    await write_audit(
        db,
        actor_user_id=actor.id,
        action="laboratory.reliability.import_source.download",
        entity_type="laboratory_reliability_import_batch",
        entity_id=str(batch.id),
        details=_reliability_import_source_download_audit_details(batch),
    )
    await db.commit()
    return Response(
        content=batch.raw_file_data,
        media_type=batch.content_type or "application/octet-stream",
        headers={"Content-Disposition": _reliability_attachment_content_disposition(batch.original_filename), "X-Content-SHA256": batch.sha256},
    )


@router.post("/imports/{batch_id}/commit")
async def commit_laboratory_reliability_import(
    batch_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.reliability.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    batch_snapshot = await db.get(LaboratoryReliabilityImportBatch, batch_id)
    if batch_snapshot is None:
        raise HTTPException(404, "可靠性导入批次不存在")
    study_snapshot = await db.get(LaboratoryReliabilityStudy, batch_snapshot.study_id)
    if study_snapshot is None:
        raise HTTPException(409, "可靠性试验记录不存在，不能提交导入批次")
    sample = await db.scalar(
        select(Sample).where(Sample.id == study_snapshot.sample_id).with_for_update()
    )
    if sample is None:
        raise HTTPException(404, "可靠性试验关联的客户样品不存在")
    batch = await db.scalar(select(LaboratoryReliabilityImportBatch).where(
        LaboratoryReliabilityImportBatch.id == batch_id,
        LaboratoryReliabilityImportBatch.study_id == study_snapshot.id,
    ).with_for_update())
    if batch is None:
        raise HTTPException(404, "可靠性导入批次不存在")
    if batch.status != "previewed":
        raise HTTPException(409, "只有待确认的可靠性导入批次可以提交")
    study = await db.scalar(_locked_reliability_study_for_sample_query(
        sample_id=sample.id, study_id=study_snapshot.id,
    ))
    if study is None or study.status != "in_progress":
        raise HTTPException(409, "可靠性试验已不处于进行中状态")
    await _validate_study_context(db, study, actor)
    _validate_reliability_import_preview_integrity(batch, study.planned_observation_hours)
    if batch.invalid_count or batch.valid_count != batch.row_count:
        raise HTTPException(422, "导入批次存在校验错误，不能部分写入；请修正导出文件后重新预览")
    prior = await db.scalar(select(LaboratoryReliabilityImportBatch.id).where(LaboratoryReliabilityImportBatch.study_id == study.id, LaboratoryReliabilityImportBatch.sha256 == batch.sha256, LaboratoryReliabilityImportBatch.status == "committed", LaboratoryReliabilityImportBatch.id != batch.id))
    if prior is not None:
        raise HTTPException(409, "相同原始文件已成功导入，禁止重复提交")
    existing_units = set((await db.scalars(select(LaboratoryReliabilityObservation.unit_identifier).where(LaboratoryReliabilityObservation.study_id == study.id))).all())
    new_units = existing_units | {row["unit_identifier"] for row in batch.parsed_rows}
    if len(new_units) > study.sample_quantity:
        raise HTTPException(409, "提交后单颗样品数量将超过试验计划数量")
    existing_keys = {
        (row[0], row[1]) for row in (await db.execute(select(
            LaboratoryReliabilityObservation.unit_identifier,
            LaboratoryReliabilityObservation.observation_time_hours,
        ).where(LaboratoryReliabilityObservation.study_id == study.id))).all()
    }
    _normalize_and_validate_reliability_import_rows(
        batch.parsed_rows, study.planned_observation_hours, existing_keys
    )
    now = datetime.now(timezone.utc)
    # Mark the batch committed inside this transaction before inserting observations.
    # The database insert guard only accepts source rows from committed batches;
    # any later failure rolls this state transition and all inserted rows back together.
    batch.status, batch.committed_by, batch.committed_at = "committed", actor.id, now
    await db.flush()
    imported_observations = []
    for row in batch.parsed_rows:
        observed_at = datetime.fromisoformat(row["observed_at"]) if row.get("observed_at") else now
        observation = LaboratoryReliabilityObservation(
            study_id=study.id, unit_identifier=row["unit_identifier"],
            observation_time_hours=row["observation_time_hours"], result=row["result"],
            measurements=row["measurements"], notes=row.get("notes"), observed_at=observed_at,
            measurement_time_basis=row["measurement_time_basis"], import_batch_id=batch.id,
            source_file_row=row["source_row"], recorded_by=actor.id,
        )
        db.add(observation)
        await db.flush()
        imported_observations.append(observation)
        if observation.result == "fail":
            await _record_failure_nonconformity(db, study, observation, actor)
    await write_audit(
        db, actor_user_id=actor.id, action="laboratory.reliability.import.commit",
        entity_type="laboratory_reliability_import_batch", entity_id=str(batch.id),
        details=_reliability_import_commit_audit_details(
            batch, study, imported_observations, actor_id=actor.id, committed_at=now,
        ),
    )
    await db.commit()
    return {"id": batch.id, "study_id": study.id, "status": batch.status, "imported_count": batch.row_count, "sha256": batch.sha256}



def _validate_reliability_failure_nc_coverage(
    observations: list[Any], linked_observation_ids: set[int]
) -> None:
    """Every failed reliability observation must remain traceable to a quality NC."""
    if any(isinstance(value, bool) or not isinstance(value, int) or value <= 0 for value in linked_observation_ids):
        raise HTTPException(409, "可靠性不符合项关联记录包含无效观察记录 ID")
    failed_ids = {
        row.id for row in observations
        if getattr(row, "result", None) == "fail"
    }
    if not failed_ids.issubset(linked_observation_ids):
        missing = sorted(failed_ids - linked_observation_ids)
        raise HTTPException(
            409,
            f"以下 FAIL 观察记录尚未关联实验室不符合项，不能完成可靠性试验：{missing}",
        )


async def _ensure_reliability_failure_nonconformities(
    db: AsyncSession,
    study: LaboratoryReliabilityStudy,
    observations: list[Any],
    actor: User,
) -> list[int]:
    """Backfill legacy links or create missing NCs before a study is completed."""
    linked_ids: set[int] = set()
    nonconformity_ids: list[int] = []
    for observation in observations:
        if observation.result != "fail":
            continue
        nc = await _find_reliability_observation_nonconformity(db, observation, actor.id)
        if nc is None:
            nc = await _record_failure_nonconformity(db, study, observation, actor)
        # Completion also validates pre-existing direct-FK and legacy-code links;
        # never count a failed observation as covered by an NC for another sample.
        _validate_reliability_nonconformity_for_observation(nc, study, observation)
        linked_ids.add(observation.id)
        nonconformity_ids.append(nc.id)
    _validate_reliability_failure_nc_coverage(observations, linked_ids)
    return nonconformity_ids


def _validate_reliability_completion_observations(
    observations: list[Any],
    sample_quantity: int,
    planned_observation_hours: list[float],
) -> None:
    """Require exactly the planned unit/timepoint matrix before closing a study."""
    if sample_quantity <= 0 or not planned_observation_hours:
        raise HTTPException(409, "可靠性试验样品数量或观察计划无效，不能完成试验")
    if (
        any(not isinstance(point, (int, float)) or isinstance(point, bool) or not math.isfinite(point) or point < 0 for point in planned_observation_hours)
        or planned_observation_hours != sorted(set(planned_observation_hours))
    ):
        raise HTTPException(409, "可靠性试验批准观察计划存在无效、重复或未排序的时间点")
    for row in observations:
        if (
            not isinstance(row.unit_identifier, str)
            or not row.unit_identifier.strip()
            or not isinstance(row.observation_time_hours, (int, float))
            or isinstance(row.observation_time_hours, bool)
            or not math.isfinite(row.observation_time_hours)
            or row.result not in {"pass", "fail"}
        ):
            raise HTTPException(409, "可靠性观察记录存在无效样品编号、时间点或试验结论")
    units = {row.unit_identifier.strip() for row in observations}
    if len(units) != sample_quantity:
        raise HTTPException(409, f"已观察 {len(units)} 颗样品，计划要求 {sample_quantity} 颗")
    expected = {(unit, point) for unit in units for point in planned_observation_hours}
    recorded = {(row.unit_identifier.strip(), row.observation_time_hours) for row in observations}
    missing = expected - recorded
    if missing:
        raise HTTPException(409, f"尚有 {len(missing)} 个计划观察时间点未记录")
    unexpected = recorded - expected
    if unexpected or len(recorded) != len(observations):
        raise HTTPException(409, "存在不属于批准计划的观察时间点或重复观察记录，不能完成试验")


@router.post("/studies/{study_id}/complete")
async def complete_laboratory_reliability_study(
    study_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.reliability.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    study = await _lock_reliability_study_with_sample(db, study_id)
    if study is None or study.status != "in_progress":
        raise HTTPException(409, "只有进行中的可靠性试验可以完成")
    await _validate_study_context(db, study, actor)
    observations = list((await db.scalars(select(LaboratoryReliabilityObservation).where(LaboratoryReliabilityObservation.study_id == study.id))).all())
    _validate_reliability_completion_observations(
        observations, study.sample_quantity, study.planned_observation_hours
    )
    failure_nonconformity_ids = await _ensure_reliability_failure_nonconformities(
        db, study, observations, actor
    )
    study.status, study.completed_at = "completed", datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.study.complete", entity_type="laboratory_reliability_study", entity_id=str(study.id), details={"observation_count": len(observations), "fail_count": sum(1 for row in observations if row.result == "fail"), "failure_nonconformity_ids": failure_nonconformity_ids})
    await db.commit()
    await db.refresh(study)
    return _study_view(study)




def _build_reliability_revision_content(original_content: dict[str, Any], original_report: LaboratoryReliabilityReport, reason: str, created_at: datetime) -> dict[str, Any]:
    content = dict(original_content)
    content["revision"] = {
        "reason": reason,
        "report_code": original_report.report_code,
        "version": original_report.version,
        "report_id": original_report.id,
        "created_at": created_at.isoformat(),
        "revision_scope": "report_metadata_only",
        "observation_data_changed": False,
    }
    return content



def _correction_field_value(observation: dict[str, Any], field_name: str) -> Any:
    if field_name in {"result", "notes"}:
        return observation.get(field_name)
    if field_name.startswith("measurements."):
        key = field_name[len("measurements."):]
        if not key or "." in key:
            raise HTTPException(422, "测量数据更正字段仅允许 measurements 下的单层键")
        return (observation.get("measurements") or {}).get(key)
    raise HTTPException(422, "仅允许更正 result、notes 或 measurements.<单层字段>")


def _initial_correction_impact_status(field_name: str) -> str:
    # A note-only change does not change the technical conformity decision.
    return "not_required" if field_name == "notes" else "pending_assessment"


def _validate_correction_impact_decision(*, decision: str, has_nonconformity: bool) -> None:
    allowed = {"no_additional_nc", "existing_nc_sufficient", "follow_up_required", "new_nc_required"}
    if decision not in allowed:
        raise HTTPException(422, "无效的更正影响评估结论")
    if decision == "no_additional_nc" and has_nonconformity:
        raise HTTPException(409, "已关联不符合项，不能选择无需新增不符合项；请评估现有不符合项或后续跟进")
    if decision in {"existing_nc_sufficient", "follow_up_required"} and not has_nonconformity:
        raise HTTPException(409, "当前没有关联不符合项，请选择无需新增或新建不符合项")
    if decision == "new_nc_required" and has_nonconformity:
        raise HTTPException(409, "该观察记录已关联不符合项，不得重复新建")


def _apply_approved_reliability_corrections(
    original_content: dict[str, Any],
    corrections: list[LaboratoryReliabilityObservationCorrection],
    original_report: LaboratoryReliabilityReport,
    reason: str,
    created_at: datetime,
) -> dict[str, Any]:
    content = json.loads(json.dumps(original_content, ensure_ascii=False))
    observations = {row.get("id"): row for row in content.get("observations", [])}
    applied = []
    for correction in corrections:
        observation = observations.get(correction.observation_id)
        if observation is None:
            raise HTTPException(409, "更正记录所引用的观察不在原报告快照中")
        field_name = correction.field_name
        current = _correction_field_value(observation, field_name)
        if current != correction.original_value:
            raise HTTPException(409, "更正原值与当前报告快照不一致，必须重新核对")
        if field_name == "result" and correction.proposed_value not in ("pass", "fail"):
            raise HTTPException(422, "result 更正值只能是 pass 或 fail")
        if field_name == "notes" and correction.proposed_value is not None and not isinstance(correction.proposed_value, str):
            raise HTTPException(422, "notes 更正值必须是文本或 null")
        if field_name.startswith("measurements.") and correction.proposed_value is not None:
            _finite_tree(correction.proposed_value, "proposed_value")
        if field_name == "result" or field_name == "notes":
            observation[field_name] = correction.proposed_value
        else:
            key = field_name[len("measurements."):]
            observation.setdefault("measurements", {})[key] = correction.proposed_value
        applied.append({
            "correction_id": correction.id,
            "observation_id": correction.observation_id,
            "field_name": field_name,
            "original_value": correction.original_value,
            "approved_value": correction.proposed_value,
            "reason": correction.reason,
            "evidence_reference": correction.evidence_reference,
            "requested_by": correction.requested_by,
            "reviewed_by": correction.reviewed_by,
            "approved_by": correction.approved_by,
            "nonconformity_id": correction.nonconformity_id,
            "impact_assessment_status": correction.impact_assessment_status,
            "impact_assessment_decision": correction.impact_assessment_decision,
            "impact_assessment_notes": correction.impact_assessment_notes,
            "impact_assessment_evidence_reference": correction.impact_assessment_evidence_reference,
            "impact_assessed_by": correction.impact_assessed_by,
            "impact_assessed_at": correction.impact_assessed_at.isoformat() if correction.impact_assessed_at else None,
        })
    content["pass_count"] = sum(row.get("result") == "pass" for row in observations.values())
    content["fail_count"] = sum(row.get("result") == "fail" for row in observations.values())
    content["applied_data_corrections"] = applied
    content["revision"] = {
        "reason": reason,
        "report_code": original_report.report_code,
        "version": original_report.version,
        "report_id": original_report.id,
        "created_at": created_at.isoformat(),
        "revision_scope": "controlled_data_correction" if applied else "report_metadata_only",
        "observation_data_changed": bool(applied),
        "applied_correction_ids": [row["correction_id"] for row in applied],
    }
    return content


def _reliability_report_revision_audit_details(
    predecessor: LaboratoryReliabilityReport,
    revised: LaboratoryReliabilityReport,
    reason: str,
) -> dict[str, Any]:
    """Record the complete immutable version transition and applied correction references."""
    revision = revised.content.get("revision", {}) if isinstance(revised.content, dict) else {}
    applied = revised.content.get("applied_data_corrections", []) if isinstance(revised.content, dict) else []
    return {
        "predecessor_report_id": predecessor.id,
        "predecessor_report_code": predecessor.report_code,
        "predecessor_version": predecessor.version,
        "predecessor_snapshot_sha256": predecessor.snapshot_sha256,
        "revised_report_id": revised.id,
        "revised_report_code": revised.report_code,
        "revised_version": revised.version,
        "revised_snapshot_sha256": revised.snapshot_sha256,
        "study_id": revised.study_id,
        "reason": reason,
        "revision_scope": revision.get("revision_scope"),
        "observation_data_changed": revision.get("observation_data_changed"),
        "applied_correction_ids": revision.get("applied_correction_ids", []),
        "applied_data_corrections": applied,
    }


def _reliability_correction_impact_audit_details(
    correction: LaboratoryReliabilityObservationCorrection,
    *,
    study: LaboratoryReliabilityStudy,
    report: LaboratoryReliabilityReport,
    observation: LaboratoryReliabilityObservation,
    previous_status: str,
    decision: str,
) -> dict[str, Any]:
    """Capture the correction, source, report version and NC decision as one audit snapshot."""
    return {
        "correction_id": correction.id,
        "previous_impact_assessment_status": previous_status,
        "impact_assessment_status": correction.impact_assessment_status,
        "decision": decision,
        "report": {
            "id": report.id, "report_code": report.report_code,
            "version": report.version, "snapshot_sha256": report.snapshot_sha256,
        },
        "study_id": study.id,
        "observation": {
            "id": observation.id, "study_id": observation.study_id,
            "unit_identifier": observation.unit_identifier,
            "observation_time_hours": observation.observation_time_hours,
            "result": observation.result,
        },
        "field_name": correction.field_name,
        "original_value": correction.original_value,
        "proposed_value": correction.proposed_value,
        "reason": correction.reason,
        "evidence_reference": correction.evidence_reference,
        "requested_by": correction.requested_by,
        "requested_at": correction.requested_at.isoformat() if correction.requested_at else None,
        "reviewed_by": correction.reviewed_by,
        "reviewed_at": correction.reviewed_at.isoformat() if correction.reviewed_at else None,
        "approved_by": correction.approved_by,
        "approved_at": correction.approved_at.isoformat() if correction.approved_at else None,
        "nonconformity_id": correction.nonconformity_id,
        "notes": correction.impact_assessment_notes,
        "impact_assessment_evidence_reference": correction.impact_assessment_evidence_reference,
        "impact_assessed_by": correction.impact_assessed_by,
        "impact_assessed_at": correction.impact_assessed_at.isoformat() if correction.impact_assessed_at else None,
        "source_observation_unchanged": True,
    }


def _reliability_correction_review_audit_details(
    correction: LaboratoryReliabilityObservationCorrection,
    decision: str,
    *,
    report: LaboratoryReliabilityReport | None = None,
    observation_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Capture the exact proposal, evidence and controlled source reviewed."""
    details = {
        "decision": decision,
        "status": correction.status,
        "report_id": correction.report_id,
        "observation_id": correction.observation_id,
        "field_name": correction.field_name,
        "original_value": correction.original_value,
        "proposed_value": correction.proposed_value,
        "reason": correction.reason,
        "evidence_reference": correction.evidence_reference,
        "requested_by": correction.requested_by,
        "requested_at": correction.requested_at.isoformat() if correction.requested_at else None,
        "reviewed_by": correction.reviewed_by,
        "reviewed_at": correction.reviewed_at.isoformat() if correction.reviewed_at else None,
        "review_notes": correction.review_notes,
    }
    if report is not None:
        study_snapshot = report.content.get("study", {}) if isinstance(report.content, dict) else {}
        details["report"] = {
            "id": report.id, "report_code": report.report_code,
            "version": report.version, "study_id": report.study_id,
            "snapshot_sha256": report.snapshot_sha256,
        }
        details["sample"] = {
            "sample_id": study_snapshot.get("sample_id"),
            "sample_code": study_snapshot.get("sample_code"),
        }
    if observation_snapshot is not None:
        details["source_observation"] = observation_snapshot
    return details


def _reliability_correction_approval_audit_details(correction: LaboratoryReliabilityObservationCorrection) -> dict[str, Any]:
    """Preserve the complete approved correction provenance in the immutable audit event."""
    return {
        "report_id": correction.report_id,
        "observation_id": correction.observation_id,
        "field_name": correction.field_name,
        "original_value": correction.original_value,
        "proposed_value": correction.proposed_value,
        "reason": correction.reason,
        "evidence_reference": correction.evidence_reference,
        "requested_by": correction.requested_by,
        "reviewed_by": correction.reviewed_by,
        "reviewed_at": correction.reviewed_at.isoformat() if correction.reviewed_at else None,
        "review_notes": correction.review_notes,
        "approved_by": correction.approved_by,
        "approved_at": correction.approved_at.isoformat() if correction.approved_at else None,
        "approval_notes": correction.approval_notes,
        "nonconformity_id": correction.nonconformity_id,
        "impact_assessment_status": correction.impact_assessment_status,
    }


def _validate_reliability_correction_source_snapshot(
    report: LaboratoryReliabilityReport,
    study: LaboratoryReliabilityStudy,
    source_observation: LaboratoryReliabilityObservation,
    observation_snapshot: dict[str, Any],
) -> None:
    """Ensure a correction targets the exact immutable observation and sample in its report."""
    study_snapshot = report.content.get("study", {}) if isinstance(report.content, dict) else {}
    if report.study_id != study.id or study_snapshot.get("id") != study.id:
        raise HTTPException(409, "更正报告与可靠性试验关联不一致")
    if study_snapshot.get("sample_id") != study.sample_id:
        raise HTTPException(409, "更正报告中的样品与可靠性试验当前样品关联不一致")
    if source_observation.study_id != study.id:
        raise HTTPException(409, "更正所引用的原始观察记录不属于报告关联的可靠性试验")
    if observation_snapshot.get("id") != source_observation.id:
        raise HTTPException(409, "报告快照观察记录与数据库原始观察记录 ID 不一致")
    source_fields = {
        "unit_identifier": source_observation.unit_identifier,
        "observation_time_hours": source_observation.observation_time_hours,
        "result": source_observation.result,
        "measurements": source_observation.measurements or {},
        "notes": source_observation.notes,
    }
    if any(observation_snapshot.get(key) != value for key, value in source_fields.items()):
        raise HTTPException(409, "报告快照观察数据与不可变原始观察记录不一致，禁止申请更正")


def _reliability_correction_request_audit_details(
    correction: LaboratoryReliabilityObservationCorrection,
    *,
    report: LaboratoryReliabilityReport,
    observation_snapshot: dict[str, Any],
) -> dict[str, Any]:
    """Preserve the submitted proposal together with its immutable report source."""
    study_snapshot = report.content.get("study", {}) if isinstance(report.content, dict) else {}
    return {
        "correction_id": correction.id,
        "status": correction.status,
        "report": {
            "id": report.id, "report_code": report.report_code,
            "version": report.version, "study_id": report.study_id,
            "snapshot_sha256": report.snapshot_sha256,
        },
        "study": {
            "id": report.study_id,
            "sample_id": study_snapshot.get("sample_id"),
            "sample_code": study_snapshot.get("sample_code"),
        },
        "source_observation": observation_snapshot,
        "observation_id": correction.observation_id,
        "field_name": correction.field_name,
        "original_value": correction.original_value,
        "proposed_value": correction.proposed_value,
        "reason": correction.reason,
        "evidence_reference": correction.evidence_reference,
        "requested_by": correction.requested_by,
        "requested_at": correction.requested_at.isoformat() if correction.requested_at else None,
    }


def _reliability_observation_correction_view(row: LaboratoryReliabilityObservationCorrection) -> dict[str, Any]:
    return {
        "id": row.id, "report_id": row.report_id, "observation_id": row.observation_id,
        "field_name": row.field_name, "original_value": row.original_value,
        "proposed_value": row.proposed_value, "reason": row.reason,
        "evidence_reference": row.evidence_reference, "status": row.status,
        "requested_by": row.requested_by, "requested_at": row.requested_at,
        "reviewed_by": row.reviewed_by, "reviewed_at": row.reviewed_at,
        "review_notes": row.review_notes, "approved_by": row.approved_by,
        "approved_at": row.approved_at, "approval_notes": row.approval_notes,
        "nonconformity_id": row.nonconformity_id,
        "impact_assessment_status": row.impact_assessment_status,
        "impact_assessment_decision": row.impact_assessment_decision,
        "impact_assessment_notes": row.impact_assessment_notes,
        "impact_assessment_evidence_reference": row.impact_assessment_evidence_reference,
        "impact_assessed_by": row.impact_assessed_by, "impact_assessed_at": row.impact_assessed_at,
        "created_at": row.created_at,
    }


def _reliability_report_view(report: LaboratoryReliabilityReport) -> dict[str, Any]:
    return {
        "id": report.id, "report_code": report.report_code, "version": report.version,
        "study_id": report.study_id, "status": report.status, "content": report.content,
        "snapshot_sha256": report.snapshot_sha256, "revision_reason": report.revision_reason,
        "supersedes_report_id": report.supersedes_report_id,
        "created_by": report.created_by, "technical_reviewed_by": report.technical_reviewed_by,
        "technical_reviewed_at": report.technical_reviewed_at, "approved_by": report.approved_by,
        "approved_at": report.approved_at, "created_at": report.created_at,
    }


def _validate_reliability_report_snapshot(report: LaboratoryReliabilityReport) -> str:
    """Reject inconsistent or tampered reliability report content before controlled review."""
    content = report.content
    if not isinstance(content, dict):
        raise HTTPException(409, "可靠性报告快照结构无效")
    canonical = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(canonical).hexdigest()
    if digest != report.snapshot_sha256:
        raise HTTPException(409, "可靠性报告快照完整性校验失败，禁止审核或批准")
    study = content.get("study")
    observations = content.get("observations")
    events = content.get("events")
    if not isinstance(study, dict) or study.get("id") != report.study_id:
        raise HTTPException(409, "报告快照中的试验身份与报告关联不一致")
    if not isinstance(observations, list) or not isinstance(events, list):
        raise HTTPException(409, "报告快照缺少观察记录或事件记录清单")
    if not observations:
        raise HTTPException(409, "可靠性报告快照至少需要一条有效观察记录")
    observation_ids: set[int] = set()
    imported_source_rows: set[tuple[int, int]] = set()
    import_batch_sources: dict[int, tuple[str, str]] = {}
    pass_count = fail_count = 0
    for row in observations:
        if not isinstance(row, dict):
            raise HTTPException(409, "报告快照包含无效观察记录")
        row_id = row.get("id")
        if isinstance(row_id, bool) or not isinstance(row_id, int) or row_id <= 0 or row_id in observation_ids:
            raise HTTPException(409, "报告快照观察记录 ID 缺失、无效或重复")
        observation_ids.add(row_id)
        if not isinstance(row.get("unit_identifier"), str) or not row["unit_identifier"].strip():
            raise HTTPException(409, "报告快照观察记录缺少样品单元编号")
        timepoint = row.get("observation_time_hours")
        if isinstance(timepoint, bool) or not isinstance(timepoint, (int, float)) or not math.isfinite(timepoint) or timepoint < 0:
            raise HTTPException(409, "报告快照观察时间点无效")
        if row.get("result") not in {"pass", "fail"}:
            raise HTTPException(409, "报告快照观察判定无效")
        if row.get("measurement_time_basis") not in {
            "source_export", "import_time_fallback", "manual_entry", "recorded_at_import",
        }:
            raise HTTPException(409, "报告快照测量时间依据缺失或无效")
        if not isinstance(row.get("measurements"), dict):
            raise HTTPException(409, "报告快照测量数据结构无效")
        try:
            _finite_tree(row["measurements"])
        except ValueError as exc:
            raise HTTPException(409, "报告快照测量数据包含非有限值或不支持的数据类型") from exc
        batch_id, source_row = row.get("import_batch_id"), row.get("source_file_row")
        if (batch_id is None) != (source_row is None):
            raise HTTPException(409, "报告快照导入批次与原始文件行号追溯信息不完整")
        if batch_id is not None and (
            isinstance(batch_id, bool) or not isinstance(batch_id, int) or batch_id <= 0
            or isinstance(source_row, bool) or not isinstance(source_row, int) or source_row < 2
            or not isinstance(row.get("source_filename"), str) or not row["source_filename"].strip()
            or not isinstance(row.get("source_file_sha256"), str) or len(row["source_file_sha256"]) != 64
            or any(char not in "0123456789abcdefABCDEF" for char in row["source_file_sha256"])
        ):
            raise HTTPException(409, "报告快照原始文件追溯字段无效")
        if batch_id is not None:
            source_key = (batch_id, source_row)
            if source_key in imported_source_rows:
                raise HTTPException(409, "报告快照重复引用同一导入批次的原始文件行")
            imported_source_rows.add(source_key)
            batch_source = (row["source_filename"], row["source_file_sha256"].lower())
            previous_source = import_batch_sources.setdefault(batch_id, batch_source)
            if previous_source != batch_source:
                raise HTTPException(409, "同一导入批次的报告快照原始文件名称或哈希不一致")
        pass_count += row["result"] == "pass"
        fail_count += row["result"] == "fail"
    if content.get("pass_count") != pass_count or content.get("fail_count") != fail_count:
        raise HTTPException(409, "报告快照 PASS/FAIL 汇总与观察记录不一致")
    event_ids: set[int] = set()
    for event in events:
        if not isinstance(event, dict):
            raise HTTPException(409, "报告快照包含无效试验事件")
        event_id = event.get("id")
        if isinstance(event_id, bool) or not isinstance(event_id, int) or event_id <= 0 or event_id in event_ids:
            raise HTTPException(409, "报告快照试验事件 ID 缺失、无效或重复")
        event_ids.add(event_id)
    return digest


def _verify_reliability_delivery_artifact(
    artifact: LaboratoryReliabilityReportArtifact,
    report: LaboratoryReliabilityReport,
    delivery: LaboratoryReliabilityReportDelivery,
    snapshot_digest: str,
) -> str:
    actual_pdf_digest = hashlib.sha256(artifact.pdf_content).hexdigest()
    if (
        artifact.report_id != report.id
        or artifact.delivery_id != delivery.id
        or artifact.snapshot_sha256 != snapshot_digest
        or artifact.pdf_sha256 != actual_pdf_digest
    ):
        raise HTTPException(409, "交付 PDF 与报告快照或文件哈希不一致，已阻止下载")
    return actual_pdf_digest


def _validate_reliability_notice_state(notice: LaboratoryReliabilityReportNotice) -> None:
    """Require persisted evidence fields to agree with the notice lifecycle state."""
    notified_fields = (
        notice.notified_at,
        notice.notification_evidence_reference,
        notice.notified_by,
    )
    acknowledged_fields = (
        notice.acknowledged_at,
        notice.acknowledgement_reference,
        notice.acknowledged_by,
    )
    if notice.status == "pending_notification":
        if any(value is not None for value in (*notified_fields, *acknowledged_fields)):
            raise HTTPException(409, "待通知记录包含不应存在的通知或客户确认信息")
        if notice.replacement_delivery_id is not None:
            raise HTTPException(409, "尚未通知客户的记录不能关联替代报告交付")
        return
    if notice.status not in {"notified", "acknowledged"}:
        raise HTTPException(409, "客户替代通知状态无效")
    if (
        notice.notified_at is None
        or not isinstance(notice.notification_evidence_reference, str)
        or not notice.notification_evidence_reference.strip()
        or notice.notified_by is None
    ):
        raise HTTPException(409, "已通知记录缺少通知时间、凭证或操作人")
    if notice.status == "notified" and any(value is not None for value in acknowledged_fields):
        raise HTTPException(409, "尚未确认的通知记录包含客户确认信息")
    if notice.status == "acknowledged" and (
        notice.acknowledged_at is None
        or not isinstance(notice.acknowledgement_reference, str)
        or not notice.acknowledgement_reference.strip()
        or notice.acknowledged_by is None
    ):
        raise HTTPException(409, "客户已确认状态缺少确认时间、凭证或操作人")


def _validate_reliability_notice_linkage(
    notice: LaboratoryReliabilityReportNotice,
    original: LaboratoryReliabilityReport,
    replacement: LaboratoryReliabilityReport,
    original_delivery: LaboratoryReliabilityReportDelivery,
    replacement_delivery: LaboratoryReliabilityReportDelivery | None = None,
) -> None:
    """Fail closed if notice, predecessor, replacement or customer delivery drift apart."""
    _validate_reliability_notice_state(notice)
    if (
        notice.original_report_id != original.id
        or notice.replacement_report_id != replacement.id
        or notice.original_delivery_id != original_delivery.id
        or original_delivery.report_id != original.id
        or original.status != "superseded"
        or replacement.status != "approved"
    ):
        raise HTTPException(409, "客户替代通知与原报告、原交付或替代报告关联不一致")
    _validate_reliability_revision_link(replacement, original)
    if notice.replacement_delivery_id is not None:
        if (
            replacement_delivery is None
            or replacement_delivery.id != notice.replacement_delivery_id
            or replacement_delivery.report_id != replacement.id
        ):
            raise HTTPException(409, "客户替代通知关联的新版交付记录与替代报告不一致")
        try:
            _validate_reliability_replacement_delivery(
                original_channel=original_delivery.channel,
                original_recipient_name=original_delivery.recipient_name,
                original_recipient_email=original_delivery.recipient_email,
                replacement_channel=replacement_delivery.channel,
                replacement_recipient_name=replacement_delivery.recipient_name,
                replacement_recipient_email=replacement_delivery.recipient_email,
            )
        except HTTPException as exc:
            raise HTTPException(409, "新版交付记录的渠道或接收人已偏离原始客户交付") from exc
    elif replacement_delivery is not None:
        raise HTTPException(409, "尚未登记的新版交付记录不能作为客户通知关联凭证")
    try:
        _validate_reliability_replacement_delivery(
            original_channel=original_delivery.channel,
            original_recipient_name=original_delivery.recipient_name,
            original_recipient_email=original_delivery.recipient_email,
            replacement_channel=notice.channel,
            replacement_recipient_name=notice.recipient_name,
            replacement_recipient_email=notice.recipient_email,
        )
    except HTTPException as exc:
        raise HTTPException(409, "客户替代通知中的接收渠道或客户信息与原始交付记录不一致") from exc


def _validate_reliability_replacement_delivery(
    *,
    original_channel: str,
    original_recipient_name: str,
    original_recipient_email: str | None,
    replacement_channel: str,
    replacement_recipient_name: str,
    replacement_recipient_email: str | None,
) -> None:
    """Keep a replacement report delivery bound to the original customer contact."""
    if replacement_channel != original_channel:
        raise HTTPException(422, "新版报告交付方式必须与原报告交付记录一致")
    if replacement_recipient_name.strip().casefold() != original_recipient_name.strip().casefold():
        raise HTTPException(422, "新版报告接收人必须与原报告交付接收人一致")
    old_email = original_recipient_email.strip().casefold() if original_recipient_email else None
    new_email = replacement_recipient_email.strip().casefold() if replacement_recipient_email else None
    if old_email != new_email:
        raise HTTPException(422, "新版报告接收邮箱必须与原报告交付邮箱完全一致")


def _validate_reliability_revision_link(
    report: LaboratoryReliabilityReport,
    predecessor: LaboratoryReliabilityReport,
) -> None:
    """Bind a revised report to the exact approved predecessor snapshot."""
    revision = (report.content or {}).get("revision")
    if not isinstance(revision, dict):
        raise HTTPException(409, "修订报告缺少版本来源信息")
    if (
        report.supersedes_report_id != predecessor.id
        or report.report_code != predecessor.report_code
        or report.study_id != predecessor.study_id
        or report.version != predecessor.version + 1
        or revision.get("report_id") != predecessor.id
        or revision.get("report_code") != predecessor.report_code
        or revision.get("version") != predecessor.version
        or revision.get("previous_snapshot_sha256") != predecessor.snapshot_sha256
    ):
        raise HTTPException(409, "修订报告与前一版本的报告编号、试验、版本或快照哈希关联不一致")


async def _validate_reliability_report_predecessor_snapshot(
    db: AsyncSession,
    report: LaboratoryReliabilityReport,
) -> None:
    """Re-check the immutable predecessor link whenever a revision is exported or delivered."""
    if report.supersedes_report_id is None:
        if (report.content or {}).get("revision") is not None:
            raise HTTPException(409, "报告快照包含修订来源，但数据库未登记前序报告")
        return
    predecessor = await db.get(LaboratoryReliabilityReport, report.supersedes_report_id)
    if predecessor is None:
        raise HTTPException(409, "修订报告的前序报告不存在")
    if predecessor.status != "superseded":
        raise HTTPException(409, "修订报告的前序报告未处于已替代状态")
    _validate_reliability_report_snapshot(predecessor)
    _validate_reliability_revision_link(report, predecessor)



def _reliability_report_lineage_integrity(reports: list[Any]) -> dict[str, Any]:
    """Audit the full predecessor graph and immutable snapshot digests for a report series."""
    by_id = {row.id: row for row in reports}
    warnings: list[dict[str, Any]] = []
    children: dict[int, list[int]] = {}

    for row in reports:
        canonical = json.dumps(
            row.content or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        ).encode("utf-8")
        actual_digest = hashlib.sha256(canonical).hexdigest()
        if actual_digest != row.snapshot_sha256:
            warnings.append({
                "code": "snapshot_digest_mismatch",
                "report_id": row.id,
                "expected_sha256": row.snapshot_sha256,
                "actual_sha256": actual_digest,
            })

        predecessor_id = row.supersedes_report_id
        if predecessor_id is None:
            continue
        predecessor = by_id.get(predecessor_id)
        if predecessor is None:
            warnings.append({
                "code": "missing_predecessor",
                "report_id": row.id,
                "related_report_id": predecessor_id,
            })
            continue
        if predecessor.report_code != row.report_code:
            warnings.append({
                "code": "cross_series_predecessor",
                "report_id": row.id,
                "related_report_id": predecessor_id,
            })
        if predecessor.study_id != row.study_id:
            warnings.append({
                "code": "cross_study_predecessor",
                "report_id": row.id,
                "related_report_id": predecessor_id,
            })
        if predecessor.version >= row.version:
            warnings.append({
                "code": "non_increasing_version",
                "report_id": row.id,
                "related_report_id": predecessor_id,
            })
        elif row.version != predecessor.version + 1:
            warnings.append({
                "code": "non_consecutive_version",
                "report_id": row.id,
                "related_report_id": predecessor_id,
                "predecessor_version": predecessor.version,
                "report_version": row.version,
            })
        if predecessor.status != "superseded":
            warnings.append({
                "code": "predecessor_not_superseded",
                "report_id": row.id,
                "related_report_id": predecessor_id,
                "predecessor_status": predecessor.status,
            })
        children.setdefault(predecessor_id, []).append(row.id)

    for predecessor_id, child_ids in children.items():
        if len(child_ids) > 1:
            warnings.append({
                "code": "branching_replacement_lineage",
                "report_id": predecessor_id,
                "related_report_ids": sorted(child_ids),
            })

    for row in reports:
        seen: set[int] = set()
        current = row
        while current.supersedes_report_id is not None:
            if current.id in seen:
                warnings.append({"code": "replacement_cycle", "report_id": row.id})
                break
            seen.add(current.id)
            current = by_id.get(current.supersedes_report_id)
            if current is None:
                break

    ordered = sorted(reports, key=lambda item: (item.version, item.id))
    return {
        "reports": [{
            "report_id": row.id,
            "report_code": row.report_code,
            "version": row.version,
            "study_id": row.study_id,
            "status": row.status,
            "supersedes_report_id": row.supersedes_report_id,
            "snapshot_sha256": row.snapshot_sha256,
            "created_at": row.created_at,
        } for row in ordered],
        "warnings": warnings,
        "integrity_status": "consistent" if not warnings else "attention_required",
    }


@router.get("/reports/{report_id}/lineage-integrity")
async def get_reliability_report_lineage_integrity(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    report = await db.get(LaboratoryReliabilityReport, report_id)
    if report is None:
        raise HTTPException(404, "可靠性报告不存在")

    series = list((await db.scalars(
        select(LaboratoryReliabilityReport)
        .where(LaboratoryReliabilityReport.report_code == report.report_code)
        .order_by(LaboratoryReliabilityReport.version, LaboratoryReliabilityReport.id)
    )).all())
    lineage_rows = {item.id: item for item in series}
    pending_ids = {
        item.supersedes_report_id for item in series
        if item.supersedes_report_id is not None
    }
    while pending_ids - lineage_rows.keys():
        batch_ids = pending_ids - lineage_rows.keys()
        parents = list((await db.scalars(
            select(LaboratoryReliabilityReport)
            .where(LaboratoryReliabilityReport.id.in_(batch_ids))
            .order_by(LaboratoryReliabilityReport.id)
        )).all())
        for parent in parents:
            lineage_rows[parent.id] = parent
        pending_ids = {
            parent.supersedes_report_id for parent in parents
            if parent.supersedes_report_id is not None
        }
    return _reliability_report_lineage_integrity(list(lineage_rows.values()))


def _build_reliability_report_pdf(report: LaboratoryReliabilityReport) -> bytes:
    if report.status not in {"approved", "superseded"}:
        raise HTTPException(409, "只有已批准的可靠性报告可以导出正式 PDF")
    _validate_reliability_report_snapshot(report)
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    buffer = BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=landscape(A4), rightMargin=12*mm, leftMargin=12*mm, topMargin=12*mm, bottomMargin=12*mm, title=report.report_code, author="Independent Laboratory LIMS")
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("ReliabilityTitle", parent=styles["Title"], fontName="STSong-Light", fontSize=17, leading=22, alignment=TA_CENTER)
    body = ParagraphStyle("ReliabilityBody", parent=styles["BodyText"], fontName="STSong-Light", fontSize=8, leading=11)
    heading = ParagraphStyle("ReliabilityHeading", parent=styles["Heading2"], fontName="STSong-Light", fontSize=10, leading=14)
    c = report.content
    study = c.get("study", {})
    summary = [
        ["报告编号", f"{report.report_code} / v{report.version}", "试验编号", study.get("study_number", "")],
        ["样品 ID", study.get("sample_id", ""), "实物分样 ID", study.get("aliquot_id") or "母样品未分样部分"],
        ["试验类型", study.get("test_type", ""), "试验标准", study.get("test_standard", "")],
        ["规格版本", study.get("specification_revision", ""), "方法版本", study.get("method_version", "")],
        ["计划数量", study.get("sample_quantity", ""), "观察记录", len(c.get("observations", []))],
        ["PASS / FAIL", f'{c.get("pass_count", 0)} / {c.get("fail_count", 0)}', "快照 SHA-256", report.snapshot_sha256],
    ]
    table = Table([[Paragraph(escape(str(v)), body) for v in row] for row in summary], colWidths=[25*mm, 90*mm, 25*mm, 105*mm])
    table.setStyle(TableStyle([("FONTNAME",(0,0),(-1,-1),"STSong-Light"),("BACKGROUND",(0,0),(0,-1),colors.whitesmoke),("BACKGROUND",(2,0),(2,-1),colors.whitesmoke),("GRID",(0,0),(-1,-1),0.4,colors.grey),("VALIGN",(0,0),(-1,-1),"MIDDLE")]))
    story = [Paragraph("独立实验室可靠性试验报告", title_style), Spacer(1,5*mm), table]
    revision_info = c.get("revision")
    if report.status == "superseded":
        story.extend([Paragraph("历史版本提示：本报告已被后续批准版本替代，请勿作为当前有效报告使用。", heading), Spacer(1,3*mm)])
    if revision_info:
        story.extend([Paragraph("报告修订说明", heading), Paragraph(escape(f"本版本为修订版；替代报告 {revision_info.get('report_code')} v{revision_info.get('version')}。修订原因：{revision_info.get('reason')}"), body), Paragraph("本版本已将经独立审核批准的数据更正应用于本报告快照；原始观察记录及历史报告快照均保持不变。", body) if revision_info.get("observation_data_changed") else Paragraph("本次版本修订未修改原始观察数据。", body), Spacer(1,4*mm)])
    if c.get("applied_data_corrections"):
        story.extend([Paragraph("经批准的数据更正明细", heading)])
        correction_headers = ["更正 ID", "观察 ID", "字段", "原值", "批准值", "原因 / 证据"]
        correction_rows = [[Paragraph(escape(x), body) for x in correction_headers]]
        for item in c.get("applied_data_corrections", []):
            detail_text = (
                f'{item.get("reason", "")}；更正证据：{item.get("evidence_reference", "")}；'
                f'影响评估：{item.get("impact_assessment_decision") or item.get("impact_assessment_status")}；'
                f'评估说明：{item.get("impact_assessment_notes") or "—"}；'
                f'评估证据：{item.get("impact_assessment_evidence_reference") or "—"}；'
                f'关联不符合项：{item.get("nonconformity_id") or "无"}'
            )
            vals = [item.get("correction_id"), item.get("observation_id"), item.get("field_name"),
                    json.dumps(item.get("original_value"), ensure_ascii=False),
                    json.dumps(item.get("approved_value"), ensure_ascii=False), detail_text]
            correction_rows.append([Paragraph(escape(str(v if v is not None else "—")), body) for v in vals])
        correction_table = Table(correction_rows, repeatRows=1, colWidths=[18*mm,18*mm,34*mm,35*mm,35*mm,118*mm])
        correction_table.setStyle(TableStyle([("FONTNAME",(0,0),(-1,-1),"STSong-Light"),("BACKGROUND",(0,0),(-1,0),colors.lightgrey),("GRID",(0,0),(-1,-1),0.35,colors.grey),("VALIGN",(0,0),(-1,-1),"TOP")]))
        story.extend([correction_table, Spacer(1,4*mm)])
    story.extend([Paragraph("可靠性试验观察结果", heading)])
    headers = ["样品单元", "时间点(h)", "判定", "测量数据", "观察时间", "时间依据", "导入批次", "源文件行"]
    rows = [[Paragraph(escape(x), body) for x in headers]]
    for row in c.get("observations", []):
        vals = [row.get("unit_identifier"), row.get("observation_time_hours"), str(row.get("result", "")).upper(), json.dumps(row.get("measurements") or {}, ensure_ascii=False, sort_keys=True), row.get("observed_at"), row.get("measurement_time_basis"), row.get("import_batch_id") or "人工录入", row.get("source_file_row") or "—"]
        rows.append([Paragraph(escape(str(v if v is not None else "—")), body) for v in vals])
    detail = Table(rows, repeatRows=1, colWidths=[28*mm,18*mm,15*mm,65*mm,36*mm,28*mm,22*mm,18*mm])
    detail.setStyle(TableStyle([("FONTNAME",(0,0),(-1,-1),"STSong-Light"),("BACKGROUND",(0,0),(-1,0),colors.lightgrey),("GRID",(0,0),(-1,-1),0.35,colors.grey),("VALIGN",(0,0),(-1,-1),"MIDDLE")]))
    story.extend([detail, Spacer(1,4*mm), Paragraph("试验中断及恢复记录", heading)])
    event_rows = [[Paragraph(escape(x), body) for x in ["时间", "事件", "原因 / 恢复依据", "操作人"]]]
    for event in c.get("events", []):
        event_rows.append([Paragraph(escape(str(v or "—")), body) for v in [event.get("created_at"), event.get("event_type"), event.get("reason"), event.get("actor_user_id")]])
    event_table = Table(event_rows, repeatRows=1, colWidths=[42*mm,35*mm,145*mm,20*mm])
    event_table.setStyle(TableStyle([("FONTNAME",(0,0),(-1,-1),"STSong-Light"),("BACKGROUND",(0,0),(-1,0),colors.lightgrey),("GRID",(0,0),(-1,-1),0.35,colors.grey),("VALIGN",(0,0),(-1,-1),"TOP")]))
    story.extend([event_table, Spacer(1,4*mm), Paragraph("本报告仅对本次委托接收并实际测试的客户样品及所列单元负责，不自动代表未测试样品或整个生产批次。", body)])
    doc.build(story)
    return buffer.getvalue()


@router.post("/studies/{study_id}/reports", status_code=201)
async def create_reliability_report(
    study_id: int,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    study = await _lock_reliability_study_with_sample(db, study_id)
    if study is None:
        raise HTTPException(404, "可靠性试验不存在")
    if study.status != "completed":
        raise HTTPException(409, "只有已完成的可靠性试验可以生成正式报告快照")
    existing = await db.scalar(select(LaboratoryReliabilityReport.id).where(LaboratoryReliabilityReport.study_id == study.id))
    if existing is not None:
        raise HTTPException(409, "该试验已生成报告；请通过受控修订流程处理，不得覆盖原快照")
    calibration_impact_evidence = await _ensure_reliability_calibration_impact_clear(db, study)
    observations = list((await db.scalars(select(LaboratoryReliabilityObservation).where(LaboratoryReliabilityObservation.study_id == study.id).order_by(LaboratoryReliabilityObservation.observation_time_hours, LaboratoryReliabilityObservation.unit_identifier).with_for_update())).all())
    events = list((await db.scalars(select(LaboratoryReliabilityEvent).where(LaboratoryReliabilityEvent.study_id == study.id).order_by(LaboratoryReliabilityEvent.created_at, LaboratoryReliabilityEvent.id).with_for_update())).all())
    batches = {row.id: row for row in (await db.scalars(select(LaboratoryReliabilityImportBatch).where(LaboratoryReliabilityImportBatch.study_id == study.id).with_for_update())).all()}
    content = {
        "calibration_impact_assessments": calibration_impact_evidence,
        "study": {**_study_view(study), "started_at": study.started_at.isoformat() if study.started_at else None, "completed_at": study.completed_at.isoformat() if study.completed_at else None, "created_at": study.created_at.isoformat() if study.created_at else None},
        "pass_count": sum(row.result == "pass" for row in observations),
        "fail_count": sum(row.result == "fail" for row in observations),
        "observations": [{
            "id": row.id, "unit_identifier": row.unit_identifier, "observation_time_hours": row.observation_time_hours,
            "result": row.result, "measurements": row.measurements, "notes": row.notes,
            "observed_at": row.observed_at.isoformat() if row.observed_at else None,
            "measurement_time_basis": row.measurement_time_basis, "import_batch_id": row.import_batch_id,
            "source_file_row": row.source_file_row, "recorded_by": row.recorded_by,
            "source_filename": batches[row.import_batch_id].original_filename if row.import_batch_id in batches else None,
            "source_file_sha256": batches[row.import_batch_id].sha256 if row.import_batch_id in batches else None,
        } for row in observations],
        "events": [{
            "id": e.id, "event_type": e.event_type, "reason": e.reason,
            "event_data": e.event_data, "actor_user_id": e.actor_user_id,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        } for e in events],
        "disclaimer": "本报告仅对本次委托接收并实际测试的客户样品及所列单元负责。",
    }
    canonical = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    report = LaboratoryReliabilityReport(
        report_code=f"{study.study_number[:96]}-RPT", version=1, study_id=study.id,
        status="draft", content=content, snapshot_sha256=hashlib.sha256(canonical).hexdigest(),
        created_by=actor.id,
    )
    # Validate the complete immutable snapshot before persisting a draft. This
    # prevents malformed source-file provenance from creating an unusable report.
    _validate_reliability_report_snapshot(report)
    db.add(report)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.report.create", entity_type="laboratory_reliability_report", entity_id=str(report.id), details={"study_id": study.id, "report_code": report.report_code, "snapshot_sha256": report.snapshot_sha256})
    await db.commit()
    await db.refresh(report)
    return _reliability_report_view(report)




@router.post("/reports/{report_id}/revisions", status_code=201)
async def create_reliability_report_revision(
    report_id: int,
    payload: ReliabilityReportRevisionRequest,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    quality_context = await _lock_reliability_report_quality_context(db, report_id)
    if quality_context is None:
        raise HTTPException(404, "原可靠性报告不存在")
    candidate, revision_study, _ = quality_context
    series = list((await db.scalars(
        _locked_reliability_report_series_query(candidate.report_code)
    )).all())
    original = next((row for row in series if row.id == report_id), None)
    latest = series[-1] if series else None
    if original is None:
        raise HTTPException(404, "原可靠性报告不存在")
    if original.status != "approved":
        raise HTTPException(409, "只有当前有效且已批准的报告可以发起修订")
    if original.study_id != revision_study.id:
        raise HTTPException(409, "可靠性报告关联关系在加锁期间发生变化")
    if latest is None or latest.id != original.id:
        raise HTTPException(409, "该报告已有更新版本，不得从旧版本再次发起修订")
    canonical = json.dumps(original.content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(canonical).hexdigest() != original.snapshot_sha256:
        raise HTTPException(409, "原报告快照完整性校验失败，禁止修订")
    all_corrections = list((await db.scalars(select(LaboratoryReliabilityObservationCorrection).where(
        LaboratoryReliabilityObservationCorrection.report_id == original.id,
    ).order_by(LaboratoryReliabilityObservationCorrection.id).with_for_update())).all())
    unresolved = [
        row.id for row in all_corrections
        if row.status in {"pending_review", "reviewed"}
    ]
    if unresolved:
        raise HTTPException(409, f"以下数据更正尚未完成审核，暂不能修订报告：{unresolved}")
    approved_corrections = [row for row in all_corrections if row.status == "approved"]
    resolved_impact_states = {
        "not_required", "assessed_no_additional_nc", "assessed_existing_nc",
        "follow_up_required", "nc_created",
    }
    unassessed = [
        row.id for row in approved_corrections
        if row.impact_assessment_status not in resolved_impact_states
    ]
    if unassessed:
        raise HTTPException(409, f"以下已批准数据更正尚未完成影响评估，暂不能形成修订报告：{unassessed}")
    content = _apply_approved_reliability_corrections(original.content, approved_corrections, original, payload.reason, datetime.now(timezone.utc))
    content["revision"]["previous_snapshot_sha256"] = original.snapshot_sha256
    revised_canonical = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    revised = LaboratoryReliabilityReport(
        report_code=original.report_code,
        version=original.version + 1,
        study_id=original.study_id,
        status="draft",
        content=content,
        snapshot_sha256=hashlib.sha256(revised_canonical).hexdigest(),
        revision_reason=payload.reason,
        supersedes_report_id=original.id,
        created_by=actor.id,
    )
    db.add(revised)
    try:
        # The series row lock serializes normal revision requests, while the
        # unique successor/version constraints are the final defense against
        # a concurrent transaction whose statement snapshot predates a commit.
        await db.flush()
        await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.report.revision.create", entity_type="laboratory_reliability_report", entity_id=str(revised.id), details=_reliability_report_revision_audit_details(original, revised, payload.reason))
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "该报告版本已被另一项并发修订占用，请刷新报告后重新发起修订") from exc
    await db.refresh(revised)
    return _reliability_report_view(revised)




@router.post("/reports/{report_id}/corrections", status_code=201)
async def request_reliability_observation_correction(
    report_id: int,
    payload: ReliabilityObservationCorrectionCreate,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    report = await db.scalar(select(LaboratoryReliabilityReport).where(LaboratoryReliabilityReport.id == report_id).with_for_update())
    if report is None:
        raise HTTPException(404, "可靠性报告不存在")
    if report.status != "approved":
        raise HTTPException(409, "只能对当前有效且已批准的报告申请数据更正")
    latest = await db.scalar(select(LaboratoryReliabilityReport).where(
        LaboratoryReliabilityReport.report_code == report.report_code
    ).order_by(LaboratoryReliabilityReport.version.desc()).limit(1))
    if latest is None or latest.id != report.id:
        raise HTTPException(409, "只能对报告最新版本申请数据更正")
    canonical = json.dumps(report.content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(canonical).hexdigest() != report.snapshot_sha256:
        raise HTTPException(409, "报告快照完整性校验失败")
    observation = next((row for row in report.content.get("observations", []) if row.get("id") == payload.observation_id), None)
    if observation is None:
        raise HTTPException(404, "指定观察记录不属于该报告快照")
    study = await db.get(LaboratoryReliabilityStudy, report.study_id)
    source_observation = await db.get(LaboratoryReliabilityObservation, payload.observation_id)
    if study is None or source_observation is None:
        raise HTTPException(409, "更正所引用的可靠性试验或原始观察记录不存在")
    _validate_reliability_correction_source_snapshot(report, study, source_observation, observation)
    original_value = _correction_field_value(observation, payload.field_name)
    if payload.field_name == "result" and payload.proposed_value not in ("pass", "fail"):
        raise HTTPException(422, "result 更正值只能是 pass 或 fail")
    if payload.field_name == "notes" and payload.proposed_value is not None and not isinstance(payload.proposed_value, str):
        raise HTTPException(422, "notes 更正值必须是文本或 null")
    if original_value == payload.proposed_value:
        raise HTTPException(422, "拟更正值与原值相同，无需发起更正")
    existing = await db.scalar(select(LaboratoryReliabilityObservationCorrection.id).where(
        LaboratoryReliabilityObservationCorrection.report_id == report.id,
        LaboratoryReliabilityObservationCorrection.observation_id == payload.observation_id,
        LaboratoryReliabilityObservationCorrection.field_name == payload.field_name,
        LaboratoryReliabilityObservationCorrection.status.in_(["pending_review", "reviewed", "approved"]),
    ))
    if existing is not None:
        raise HTTPException(409, "该观察记录字段已有待审或已批准更正，不可重复申请")
    correction = LaboratoryReliabilityObservationCorrection(
        report_id=report.id, observation_id=payload.observation_id, field_name=payload.field_name,
        original_value=original_value, proposed_value=payload.proposed_value,
        reason=payload.reason, evidence_reference=payload.evidence_reference,
        status="pending_review", requested_by=actor.id,
    )
    db.add(correction)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.observation_correction.request", entity_type="laboratory_reliability_observation_correction", entity_id=str(correction.id), details=_reliability_correction_request_audit_details(correction, report=report, observation_snapshot=observation))
    await db.commit()
    await db.refresh(correction)
    return _reliability_observation_correction_view(correction)


@router.get("/reports/{report_id}/corrections")
async def list_reliability_observation_corrections(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    report = await db.scalar(select(LaboratoryReliabilityReport).where(LaboratoryReliabilityReport.id == report_id))
    if report is None:
        raise HTTPException(404, "可靠性报告不存在")
    rows = (await db.scalars(select(LaboratoryReliabilityObservationCorrection).where(
        LaboratoryReliabilityObservationCorrection.report_id == report_id
    ).order_by(LaboratoryReliabilityObservationCorrection.requested_at, LaboratoryReliabilityObservationCorrection.id))).all()
    return [_reliability_observation_correction_view(row) for row in rows]


@router.post("/corrections/{correction_id}/review")
async def review_reliability_observation_correction(
    correction_id: int,
    payload: ReliabilityObservationCorrectionDecision,
    actor: Annotated[User, Depends(require_permission("reports.review"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(LaboratoryReliabilityObservationCorrection, correction_id)
    if candidate is None:
        raise HTTPException(404, "数据更正申请不存在")
    # Lock source study/observation first, matching approval and impact-assessment
    # lock ordering so review cannot approve a stale or cross-study source snapshot.
    study, source_observation = await _lock_reliability_correction_source(db, candidate)
    report_candidate = await db.get(LaboratoryReliabilityReport, candidate.report_id)
    if report_candidate is None:
        raise HTTPException(409, "更正申请关联报告不存在")
    series = list((await db.scalars(
        _locked_reliability_report_series_query(report_candidate.report_code)
    )).all())
    report = next((row for row in series if row.id == candidate.report_id), None)
    if report is None or report.status != "approved" or not series or series[-1].id != report.id:
        raise HTTPException(409, "只有当前有效且已批准的可靠性报告可以接收更正审核")
    correction = await db.scalar(select(LaboratoryReliabilityObservationCorrection).where(
        LaboratoryReliabilityObservationCorrection.id == correction_id
    ).with_for_update())
    if correction is None or correction.report_id != report.id:
        raise HTTPException(409, "更正申请关联关系在审核期间发生变化")
    if correction.status != "pending_review":
        raise HTTPException(409, "只有待审核的更正申请可以审核")
    canonical = json.dumps(report.content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(canonical).hexdigest() != report.snapshot_sha256:
        raise HTTPException(409, "原报告快照完整性校验失败，不能审核更正")
    observation_snapshot = next((row for row in report.content.get("observations", []) if row.get("id") == correction.observation_id), None)
    if observation_snapshot is None:
        raise HTTPException(409, "更正所引用的观察记录不在原报告快照中")
    _validate_reliability_correction_source_snapshot(report, study, source_observation, observation_snapshot)
    if _correction_field_value(observation_snapshot, correction.field_name) != correction.original_value:
        raise HTTPException(409, "更正原值已与报告快照不一致，不能审核")
    source_values = {
        "result": source_observation.result,
        "notes": source_observation.notes,
        "measurements": source_observation.measurements or {},
    }
    if _correction_field_value(source_values, correction.field_name) != correction.original_value:
        raise HTTPException(409, "更正原值与不可变原始观察记录不一致，不能审核")
    if correction.requested_by == actor.id:
        raise HTTPException(403, "更正申请人不得审核自己的申请")
    if payload.decision not in {"accepted", "rejected"}:
        raise HTTPException(422, "审核决定必须是 accepted 或 rejected")
    correction.reviewed_by = actor.id
    correction.reviewed_at = datetime.now(timezone.utc)
    correction.review_notes = payload.notes
    correction.status = "reviewed" if payload.decision == "accepted" else "rejected"
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.observation_correction.review", entity_type="laboratory_reliability_observation_correction", entity_id=str(correction.id), details=_reliability_correction_review_audit_details(correction, payload.decision, report=report, observation_snapshot=observation_snapshot))
    await db.commit()
    await db.refresh(correction)
    return _reliability_observation_correction_view(correction)


@router.post("/corrections/{correction_id}/approve")
async def approve_reliability_observation_correction(
    correction_id: int,
    payload: ReliabilityObservationCorrectionDecision,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(LaboratoryReliabilityObservationCorrection, correction_id)
    if candidate is None:
        raise HTTPException(404, "数据更正申请不存在")
    # Match calibration-impact review: lock the reliability study and source
    # observation before entering the report-version lock domain.
    study, source_observation = await _lock_reliability_correction_source(db, candidate)
    report_candidate = await db.get(LaboratoryReliabilityReport, candidate.report_id)
    if report_candidate is None:
        raise HTTPException(409, "更正申请关联报告不存在")
    series = list((await db.scalars(
        _locked_reliability_report_series_query(report_candidate.report_code)
    )).all())
    report = next((row for row in series if row.id == candidate.report_id), None)
    if report is None or report.status != "approved" or not series or series[-1].id != report.id:
        raise HTTPException(409, "只有当前有效且已批准的可靠性报告可以批准数据更正")
    correction = await db.scalar(select(LaboratoryReliabilityObservationCorrection).where(
        LaboratoryReliabilityObservationCorrection.id == correction_id
    ).with_for_update())
    if correction is None or correction.report_id != report.id:
        raise HTTPException(409, "更正申请关联关系在批准期间发生变化")
    if correction.status != "reviewed":
        raise HTTPException(409, "只有通过技术审核的更正申请可以批准")
    if actor.id in {correction.requested_by, correction.reviewed_by}:
        raise HTTPException(403, "更正申请人和审核人不得批准该更正")
    if payload.decision != "accepted":
        raise HTTPException(422, "独立批准仅接受 accepted；拒绝应在审核阶段完成")
    if report.id != correction.report_id or report.status != "approved" or not series or series[-1].id != report.id:
        raise HTTPException(409, "原报告已不再是当前有效版本，不能批准更正")
    canonical = json.dumps(report.content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(canonical).hexdigest() != report.snapshot_sha256:
        raise HTTPException(409, "原报告快照完整性校验失败，不能批准更正")
    snapshot_observation = next((row for row in report.content.get("observations", []) if row.get("id") == correction.observation_id), None)
    if snapshot_observation is None:
        raise HTTPException(409, "更正所引用的观察记录不在原报告快照中")
    _validate_reliability_correction_source_snapshot(report, study, source_observation, snapshot_observation)
    if _correction_field_value(snapshot_observation, correction.field_name) != correction.original_value:
        raise HTTPException(409, "更正原值已与报告快照不一致，不能批准")
    if source_observation.study_id != study.id or study.id != report.study_id:
        raise HTTPException(409, "更正所引用的原始观察记录不属于该报告的可靠性试验")
    source_values = {
        "result": source_observation.result,
        "notes": source_observation.notes,
        "measurements": source_observation.measurements or {},
    }
    if _correction_field_value(source_values, correction.field_name) != correction.original_value:
        raise HTTPException(409, "更正原值与不可变原始观察记录不一致，不能批准")
    if correction.field_name == "result" and correction.proposed_value == "fail":
        nc = await _get_or_create_reliability_observation_nonconformity(
            db, study, source_observation, actor,
            source="laboratory_reliability_observation_correction",
            detail=f"更正申请 #{correction.id} 将报告判定从 {correction.original_value} 更正为 fail；证据：{correction.evidence_reference}",
        )
        correction.nonconformity_id = nc.id
    elif correction.field_name != "notes":
        linked_nc = await _find_reliability_observation_nonconformity(db, source_observation, actor.id)
        if linked_nc is not None:
            _validate_reliability_nonconformity_for_observation(linked_nc, study, source_observation)
        correction.nonconformity_id = linked_nc.id if linked_nc else None
    else:
        linked_nc = await _find_reliability_observation_nonconformity(db, source_observation, actor.id)
        if linked_nc is not None:
            _validate_reliability_nonconformity_for_observation(linked_nc, study, source_observation)
    _validate_reliability_correction_nonconformity_link(correction, linked_nc)
    correction.impact_assessment_status = _initial_correction_impact_status(correction.field_name)
    correction.status = "approved"
    correction.approved_by = actor.id
    correction.approved_at = datetime.now(timezone.utc)
    correction.approval_notes = payload.notes
    await write_audit(
        db, actor_user_id=actor.id, action="laboratory.reliability.observation_correction.approve",
        entity_type="laboratory_reliability_observation_correction", entity_id=str(correction.id),
        details=_reliability_correction_approval_audit_details(correction),
    )
    await db.commit()
    await db.refresh(correction)
    return _reliability_observation_correction_view(correction)


@router.post("/corrections/{correction_id}/impact-assessment")
async def assess_reliability_correction_impact(
    correction_id: int,
    payload: ReliabilityCorrectionImpactAssessment,
    actor: Annotated[User, Depends(require_permission("nonconformities.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(LaboratoryReliabilityObservationCorrection, correction_id)
    if candidate is None:
        raise HTTPException(404, "数据更正申请不存在")
    # Match calibration-impact review: lock the reliability study and source
    # observation before entering the report-version lock domain.
    study, source_observation = await _lock_reliability_correction_source(db, candidate)
    report_candidate = await db.get(LaboratoryReliabilityReport, candidate.report_id)
    if report_candidate is None:
        raise HTTPException(409, "更正申请关联报告不存在")
    series = list((await db.scalars(
        _locked_reliability_report_series_query(report_candidate.report_code)
    )).all())
    report = next((row for row in series if row.id == candidate.report_id), None)
    if report is None or report.status != "approved" or not series or series[-1].id != report.id:
        raise HTTPException(409, "只有当前有效且已批准的可靠性报告可以评估更正影响")
    correction = await db.scalar(select(LaboratoryReliabilityObservationCorrection).where(
        LaboratoryReliabilityObservationCorrection.id == correction_id
    ).with_for_update())
    if correction is None or correction.report_id != report.id:
        raise HTTPException(409, "更正申请关联关系在影响评估期间发生变化")
    if correction.status != "approved":
        raise HTTPException(409, "只有已独立批准的数据更正才可进行影响评估")
    if correction.impact_assessment_status != "pending_assessment":
        raise HTTPException(409, "该更正不处于待影响评估状态")
    if actor.id in {correction.requested_by, correction.reviewed_by, correction.approved_by}:
        raise HTTPException(403, "更正申请人、技术审核人和批准人不得执行更正影响评估")
    observation = source_observation
    canonical = json.dumps(report.content, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    if hashlib.sha256(canonical).hexdigest() != report.snapshot_sha256:
        raise HTTPException(409, "影响评估所引用的报告快照完整性校验失败")
    snapshot_observation = next((row for row in report.content.get("observations", []) if row.get("id") == correction.observation_id), None)
    if snapshot_observation is None:
        raise HTTPException(409, "影响评估所引用的观察记录不在原报告快照中")
    _validate_reliability_correction_source_snapshot(report, study, observation, snapshot_observation)
    linked_nc = await _find_reliability_observation_nonconformity(db, observation, actor.id)
    _validate_reliability_correction_nonconformity_link(correction, linked_nc)
    if linked_nc is not None:
        _validate_reliability_nonconformity_for_observation(linked_nc, study, observation)
    _validate_correction_impact_decision(
        decision=payload.decision,
        has_nonconformity=linked_nc is not None,
    )
    if payload.decision == "existing_nc_sufficient" and linked_nc.status == "closed":
        raise HTTPException(409, "关联不符合项已关闭；请提交后续跟进评估，不得将已关闭记录直接视为当前风险已解决")
    if payload.decision == "new_nc_required":
        linked_nc = await _get_or_create_reliability_observation_nonconformity(
            db, study, observation, actor,
            source="laboratory_reliability_correction_impact",
            detail=f"更正申请 #{correction.id} 的影响评估要求另行启动不符合项；结论：{payload.notes}；证据：{payload.evidence_reference}",
        )
        correction.nonconformity_id = linked_nc.id
    elif linked_nc is not None:
        correction.nonconformity_id = linked_nc.id
    status_by_decision = {
        "no_additional_nc": "assessed_no_additional_nc",
        "existing_nc_sufficient": "assessed_existing_nc",
        "follow_up_required": "follow_up_required",
        "new_nc_required": "nc_created",
    }
    previous_impact_status = correction.impact_assessment_status
    correction.impact_assessment_status = status_by_decision[payload.decision]
    correction.impact_assessment_decision = payload.decision
    correction.impact_assessment_notes = payload.notes
    correction.impact_assessment_evidence_reference = payload.evidence_reference
    correction.impact_assessed_by = actor.id
    correction.impact_assessed_at = datetime.now(timezone.utc)
    await write_audit(
        db, actor_user_id=actor.id, action="laboratory.reliability.observation_correction.impact_assess",
        entity_type="laboratory_reliability_observation_correction", entity_id=str(correction.id),
        details=_reliability_correction_impact_audit_details(
            correction, study=study, report=report, observation=observation,
            previous_status=previous_impact_status, decision=payload.decision,
        ),
    )
    await db.commit()
    await db.refresh(correction)
    return _reliability_observation_correction_view(correction)


@router.get("/reports")
async def list_reliability_reports(
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    study_id: int | None = None,
):
    query = select(LaboratoryReliabilityReport).order_by(LaboratoryReliabilityReport.created_at.desc(), LaboratoryReliabilityReport.id.desc())
    if study_id is not None:
        query = query.where(LaboratoryReliabilityReport.study_id == study_id)
    return [_reliability_report_view(x) for x in await _load_complete_reliability_rows(db, query)]


@router.post("/reports/{report_id}/submit-technical-review")
async def submit_reliability_report_review(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    quality_context = await _lock_reliability_report_quality_context(db, report_id)
    if quality_context is None:
        raise HTTPException(404, "可靠性报告不存在")
    _, submit_study, _ = quality_context
    report = await db.scalar(_locked_reliability_report_query(report_id))
    if report is None or report.study_id != submit_study.id:
        raise HTTPException(409, "可靠性报告关联关系在加锁期间发生变化")
    _validate_reliability_report_snapshot(report)
    if report.created_by != actor.id:
        raise HTTPException(403, "只有报告编制人可以提交技术审核")
    if report.status != "draft":
        raise HTTPException(409, "只有草稿报告可以提交技术审核")
    report.status = "technical_review"
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.report.submit_review", entity_type="laboratory_reliability_report", entity_id=str(report.id))
    await db.commit()
    await db.refresh(report)
    return _reliability_report_view(report)


@router.post("/reports/{report_id}/technical-review")
async def technically_review_reliability_report(
    report_id: int,
    payload: ReliabilityReportDecision,
    actor: Annotated[User, Depends(require_permission("reports.review"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    quality_context = await _lock_reliability_report_quality_context(db, report_id)
    if quality_context is None:
        raise HTTPException(404, "可靠性报告不存在")
    _, review_study, _ = quality_context
    report = await db.scalar(_locked_reliability_report_query(report_id))
    if report is None or report.study_id != review_study.id:
        raise HTTPException(409, "可靠性报告关联关系在加锁期间发生变化")
    _validate_reliability_report_snapshot(report)
    if report.status != "technical_review":
        raise HTTPException(409, "报告当前不在技术审核状态")
    if report.created_by == actor.id:
        raise HTTPException(403, "报告编制人不得审核自己的报告")
    if payload.decision not in {"accepted", "rejected"}:
        raise HTTPException(422, "审核决定必须是 accepted 或 rejected")
    if payload.decision == "rejected":
        report.status = "draft"
        report.revision_reason = payload.notes
    else:
        report.status = "technically_reviewed"
        report.technical_reviewed_by = actor.id
        report.technical_reviewed_at = datetime.now(timezone.utc)
        report.revision_reason = payload.notes
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.report.technical_review", entity_type="laboratory_reliability_report", entity_id=str(report.id), details={"decision": payload.decision, "notes": payload.notes})
    await db.commit()
    await db.refresh(report)
    return _reliability_report_view(report)


@router.post("/reports/{report_id}/approve")
async def approve_reliability_report(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    quality_context = await _lock_reliability_report_quality_context(db, report_id)
    if quality_context is None:
        raise HTTPException(404, "可靠性报告不存在")
    candidate, approval_study, _ = quality_context
    # Lock equipment and impact assessments before the report series, matching the
    # calibration-impact workflows and preventing stale quality-gate decisions.
    series = list((await db.scalars(
        _locked_reliability_report_series_query(candidate.report_code)
    )).all())
    report = next((row for row in series if row.id == report_id), None)
    if report is None:
        raise HTTPException(404, "可靠性报告不存在")
    if not series or series[-1].id != report.id:
        raise HTTPException(409, "该报告已有更新版本，不得批准过期草稿")
    _validate_reliability_report_snapshot(report)
    if report.study_id != approval_study.id:
        raise HTTPException(409, "可靠性报告关联关系在加锁期间发生变化")
    if report.status != "technically_reviewed":
        raise HTTPException(409, "只有完成技术审核的报告才能批准")
    if actor.id in {report.created_by, report.technical_reviewed_by}:
        raise HTTPException(403, "报告编制人和技术审核人不得批准该报告")
    predecessor = next((row for row in series if row.id == report.supersedes_report_id), None) if report.supersedes_report_id is not None else None
    if report.supersedes_report_id is not None:
        if predecessor is None or predecessor.status != "approved":
            raise HTTPException(409, "原报告状态或版本链已变化，不能批准该修订版")
        _validate_reliability_report_snapshot(predecessor)
        _validate_reliability_revision_link(report, predecessor)
    report.status = "approved"
    report.approved_by = actor.id
    report.approved_at = datetime.now(timezone.utc)
    if predecessor is not None:
        predecessor.status = "superseded"
        previous_deliveries = (await db.scalars(select(LaboratoryReliabilityReportDelivery).where(
            LaboratoryReliabilityReportDelivery.report_id == predecessor.id
        ).order_by(LaboratoryReliabilityReportDelivery.id))).all()
        for delivery in previous_deliveries:
            existing_notice = await db.scalar(select(LaboratoryReliabilityReportNotice.id).where(
                LaboratoryReliabilityReportNotice.original_delivery_id == delivery.id
            ))
            if existing_notice is None:
                db.add(LaboratoryReliabilityReportNotice(
                    original_report_id=predecessor.id, replacement_report_id=report.id,
                    original_delivery_id=delivery.id, recipient_name=delivery.recipient_name,
                    recipient_email=delivery.recipient_email, channel=delivery.channel,
                    status="pending_notification",
                ))
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.report.approve", entity_type="laboratory_reliability_report", entity_id=str(report.id), details={"snapshot_sha256": report.snapshot_sha256, "supersedes_report_id": report.supersedes_report_id})
    await db.commit()
    await db.refresh(report)
    return _reliability_report_view(report)


@router.get("/reports/{report_id}/pdf")
async def export_reliability_report_pdf(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    quality_context = await _lock_reliability_report_quality_context(db, report_id)
    if quality_context is None:
        raise HTTPException(404, "可靠性报告不存在")
    _, quality_study, _ = quality_context
    report = await db.scalar(select(LaboratoryReliabilityReport).where(
        LaboratoryReliabilityReport.id == report_id
    ).with_for_update())
    if report is None or report.study_id != quality_study.id:
        raise HTTPException(409, "可靠性报告关联的试验在质量门禁期间发生变化")
    _validate_reliability_report_snapshot(report)
    await _validate_reliability_report_predecessor_snapshot(db, report)
    pdf = _build_reliability_report_pdf(report)
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.report.pdf.export", entity_type="laboratory_reliability_report", entity_id=str(report.id), details={"report_code": report.report_code, "version": report.version, "snapshot_sha256": report.snapshot_sha256})
    await db.commit()
    return Response(content=pdf, media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{report.report_code}-v{report.version}.pdf"'})


@router.post("/reports/{report_id}/deliveries", status_code=201)
async def record_reliability_report_delivery(
    report_id: int,
    payload: ReliabilityReportDeliveryCreate,
    actor: Annotated[User, Depends(require_permission("reports.deliver"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    quality_context = await _lock_reliability_report_quality_context(db, report_id)
    if quality_context is None:
        raise HTTPException(404, "可靠性报告不存在")
    _, quality_study, _ = quality_context
    report = await db.scalar(select(LaboratoryReliabilityReport).where(
        LaboratoryReliabilityReport.id == report_id
    ).with_for_update())
    if report is None or report.study_id != quality_study.id:
        raise HTTPException(409, "可靠性报告关联的试验在质量门禁期间发生变化")
    if report.status != "approved":
        raise HTTPException(409, "只有已批准且当前有效的可靠性报告可以登记交付")
    snapshot_digest = _validate_reliability_report_snapshot(report)
    await _validate_reliability_report_predecessor_snapshot(db, report)
    pdf_content = _build_reliability_report_pdf(report)
    pdf_digest = hashlib.sha256(pdf_content).hexdigest()
    delivery = LaboratoryReliabilityReportDelivery(
        report_id=report.id, channel=payload.channel, recipient_name=payload.recipient_name,
        recipient_email=payload.recipient_email, evidence_reference=payload.evidence_reference,
        notes=payload.notes, delivered_by=actor.id,
    )
    db.add(delivery)
    await db.flush()
    artifact = LaboratoryReliabilityReportArtifact(
        delivery_id=delivery.id, report_id=report.id,
        snapshot_sha256=snapshot_digest, pdf_sha256=pdf_digest,
        pdf_content=pdf_content,
    )
    db.add(artifact)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.report.deliver", entity_type="laboratory_reliability_report_delivery", entity_id=str(delivery.id), details={"report_id": report.id, "report_code": report.report_code, "version": report.version, "channel": payload.channel, "recipient_name": payload.recipient_name, "evidence_reference": payload.evidence_reference, "artifact_id": artifact.id, "snapshot_sha256": snapshot_digest, "pdf_sha256": pdf_digest})
    await db.commit()
    await db.refresh(delivery)
    return _reliability_report_delivery_view(delivery)




@router.get("/reports/{report_id}/deliveries/{delivery_id}/pdf")
async def download_issued_reliability_report_pdf(
    report_id: int,
    delivery_id: int,
    actor: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    quality_context = await _lock_reliability_report_quality_context(db, report_id)
    if quality_context is None:
        raise HTTPException(404, "可靠性报告不存在")
    _, quality_study, _ = quality_context
    report = await db.scalar(select(LaboratoryReliabilityReport).where(
        LaboratoryReliabilityReport.id == report_id
    ).with_for_update())
    if report is None or report.study_id != quality_study.id:
        raise HTTPException(409, "可靠性报告关联的试验在质量门禁期间发生变化")
    delivery = await db.scalar(select(LaboratoryReliabilityReportDelivery).where(
        LaboratoryReliabilityReportDelivery.id == delivery_id,
        LaboratoryReliabilityReportDelivery.report_id == report.id,
    ).with_for_update())
    if delivery is None:
        raise HTTPException(404, "可靠性报告交付记录不存在")
    artifact = await db.scalar(select(LaboratoryReliabilityReportArtifact).where(
        LaboratoryReliabilityReportArtifact.delivery_id == delivery.id
    ).with_for_update())
    if artifact is None:
        raise HTTPException(409, "该历史交付尚无系统留存的原始 PDF 文件")
    current_snapshot = _validate_reliability_report_snapshot(report)
    await _validate_reliability_report_predecessor_snapshot(db, report)
    actual_pdf_digest = _verify_reliability_delivery_artifact(
        artifact, report, delivery, current_snapshot
    )
    await write_audit(
        db, actor_user_id=actor.id,
        action="laboratory.reliability.report.delivery_pdf.download",
        entity_type="laboratory_reliability_report_delivery",
        entity_id=str(delivery.id),
        details={"report_id": report.id, "report_code": report.report_code,
                 "version": report.version, "artifact_id": artifact.id,
                 "snapshot_sha256": artifact.snapshot_sha256,
                 "pdf_sha256": artifact.pdf_sha256},
    )
    await db.commit()
    return Response(
        content=artifact.pdf_content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{report.report_code}-v{report.version}-delivery-{delivery.id}.pdf"'},
    )


@router.get("/reports/{report_id}/notices")
async def list_reliability_report_notices(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    report = await db.get(LaboratoryReliabilityReport, report_id)
    if report is None:
        raise HTTPException(404, "可靠性报告不存在")
    rows = (await db.scalars(select(LaboratoryReliabilityReportNotice).where(
        LaboratoryReliabilityReportNotice.original_report_id == report_id
    ).order_by(LaboratoryReliabilityReportNotice.created_at, LaboratoryReliabilityReportNotice.id))).all()
    return [_reliability_report_notice_view(row) for row in rows]


@router.post("/notices/{notice_id}/notify")
async def record_reliability_report_supersession_notice(
    notice_id: int,
    payload: ReliabilityReportNoticeNotification,
    actor: Annotated[User, Depends(require_permission("reports.deliver"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    notice = await db.scalar(select(LaboratoryReliabilityReportNotice).where(
        LaboratoryReliabilityReportNotice.id == notice_id
    ).with_for_update())
    if notice is None:
        raise HTTPException(404, "客户报告替代通知不存在")
    if notice.status != "pending_notification":
        raise HTTPException(409, "只有待通知的记录可以登记通知送达")
    locked_reports = list((await db.scalars(
        _locked_reliability_notice_reports_query({
            notice.original_report_id, notice.replacement_report_id,
        })
    )).all())
    reports_by_id = {row.id: row for row in locked_reports}
    original = reports_by_id.get(notice.original_report_id)
    replacement = reports_by_id.get(notice.replacement_report_id)
    original_delivery = await db.scalar(select(LaboratoryReliabilityReportDelivery).where(
        LaboratoryReliabilityReportDelivery.id == notice.original_delivery_id
    ).with_for_update())
    if original is None or replacement is None or original_delivery is None:
        raise HTTPException(409, "客户替代通知缺少原报告、替代报告或原始交付记录")
    _validate_reliability_notice_linkage(notice, original, replacement, original_delivery)
    notice.status = "notified"
    notice.notified_at = datetime.now(timezone.utc)
    notice.notification_evidence_reference = payload.evidence_reference
    notice.notification_notes = payload.notes
    notice.notified_by = actor.id
    await write_audit(
        db, actor_user_id=actor.id,
        action="laboratory.reliability.report.supersession_notice.notify",
        entity_type="laboratory_reliability_report_notice", entity_id=str(notice.id),
        details=_reliability_notice_audit_details(
            notice, original, replacement, original_delivery,
        ),
    )
    await db.commit()
    await db.refresh(notice)
    return _reliability_report_notice_view(notice)




@router.post("/notices/{notice_id}/replacement-delivery", status_code=201)
async def deliver_replacement_reliability_report(
    notice_id: int,
    payload: ReliabilityReportDeliveryCreate,
    actor: Annotated[User, Depends(require_permission("reports.deliver"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate_notice = await db.get(LaboratoryReliabilityReportNotice, notice_id)
    if candidate_notice is None:
        raise HTTPException(404, "客户报告替代通知不存在")
    quality_context = await _lock_reliability_report_quality_context(
        db, candidate_notice.replacement_report_id
    )
    if quality_context is None:
        raise HTTPException(409, "客户替代通知关联的新版报告不存在")
    _, quality_study, _ = quality_context
    notice = await db.scalar(select(LaboratoryReliabilityReportNotice).where(
        LaboratoryReliabilityReportNotice.id == notice_id
    ).with_for_update())
    if notice is None:
        raise HTTPException(404, "客户报告替代通知不存在")
    if notice.replacement_report_id != candidate_notice.replacement_report_id:
        raise HTTPException(409, "客户替代通知关联的新版报告在质量门禁期间发生变化")
    if notice.status not in {"notified", "acknowledged"}:
        raise HTTPException(409, "必须先登记旧报告替代通知，才能登记新版报告重新交付")
    if notice.replacement_delivery_id is not None:
        raise HTTPException(409, "该客户通知已关联新版报告交付记录")
    locked_reports = list((await db.scalars(
        _locked_reliability_notice_reports_query({
            notice.original_report_id, notice.replacement_report_id,
        })
    )).all())
    reports_by_id = {row.id: row for row in locked_reports}
    report = reports_by_id.get(notice.replacement_report_id)
    original = reports_by_id.get(notice.original_report_id)
    if report is None or report.status != "approved":
        raise HTTPException(409, "替代报告必须处于已批准状态")
    if report.study_id != quality_study.id:
        raise HTTPException(409, "替代报告关联的试验在质量门禁期间发生变化")
    original_delivery = await db.scalar(select(LaboratoryReliabilityReportDelivery).where(
        LaboratoryReliabilityReportDelivery.id == notice.original_delivery_id
    ).with_for_update())
    if original is None or original_delivery is None:
        raise HTTPException(409, "客户替代通知缺少原报告或原始交付记录")
    _validate_reliability_notice_linkage(notice, original, report, original_delivery)
    _validate_reliability_replacement_delivery(
        original_channel=notice.channel,
        original_recipient_name=notice.recipient_name,
        original_recipient_email=notice.recipient_email,
        replacement_channel=payload.channel,
        replacement_recipient_name=payload.recipient_name,
        replacement_recipient_email=payload.recipient_email,
    )
    snapshot_digest = _validate_reliability_report_snapshot(report)
    pdf_content = _build_reliability_report_pdf(report)
    pdf_digest = hashlib.sha256(pdf_content).hexdigest()
    delivery = LaboratoryReliabilityReportDelivery(
        report_id=report.id, channel=payload.channel, recipient_name=notice.recipient_name,
        recipient_email=payload.recipient_email or notice.recipient_email,
        evidence_reference=payload.evidence_reference, notes=payload.notes,
        delivered_by=actor.id,
    )
    db.add(delivery)
    await db.flush()
    artifact = LaboratoryReliabilityReportArtifact(
        delivery_id=delivery.id, report_id=report.id,
        snapshot_sha256=snapshot_digest, pdf_sha256=pdf_digest,
        pdf_content=pdf_content,
    )
    db.add(artifact)
    await db.flush()
    notice.replacement_delivery_id = delivery.id
    await write_audit(db, actor_user_id=actor.id, action="laboratory.reliability.report.replacement_deliver", entity_type="laboratory_reliability_report_notice", entity_id=str(notice.id), details={"original_report_id": notice.original_report_id, "replacement_report_id": report.id, "original_delivery_id": notice.original_delivery_id, "replacement_delivery_id": delivery.id, "evidence_reference": payload.evidence_reference, "artifact_id": artifact.id, "snapshot_sha256": snapshot_digest, "pdf_sha256": pdf_digest})
    await db.commit()
    await db.refresh(notice)
    return {"notice": _reliability_report_notice_view(notice), "delivery": _reliability_report_delivery_view(delivery)}


@router.post("/notices/{notice_id}/acknowledge")
async def record_reliability_report_notice_acknowledgement(
    notice_id: int,
    payload: ReliabilityReportNoticeAcknowledgement,
    actor: Annotated[User, Depends(require_permission("reports.deliver"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    notice = await db.scalar(select(LaboratoryReliabilityReportNotice).where(
        LaboratoryReliabilityReportNotice.id == notice_id
    ).with_for_update())
    if notice is None:
        raise HTTPException(404, "客户报告替代通知不存在")
    if notice.status != "notified":
        raise HTTPException(409, "只有已登记通知的记录可以登记客户确认")
    locked_reports = list((await db.scalars(
        _locked_reliability_notice_reports_query({
            notice.original_report_id, notice.replacement_report_id,
        })
    )).all())
    reports_by_id = {row.id: row for row in locked_reports}
    original = reports_by_id.get(notice.original_report_id)
    replacement = reports_by_id.get(notice.replacement_report_id)
    original_delivery = await db.scalar(select(LaboratoryReliabilityReportDelivery).where(
        LaboratoryReliabilityReportDelivery.id == notice.original_delivery_id
    ).with_for_update())
    if original is None or replacement is None or original_delivery is None:
        raise HTTPException(409, "客户替代通知关联记录不完整，不能登记客户确认")
    replacement_delivery = None
    if notice.replacement_delivery_id is not None:
        replacement_delivery = await db.scalar(select(LaboratoryReliabilityReportDelivery).where(
            LaboratoryReliabilityReportDelivery.id == notice.replacement_delivery_id
        ).with_for_update())
        if replacement_delivery is None:
            raise HTTPException(409, "客户替代通知关联的新版交付记录不存在")
    _validate_reliability_notice_linkage(
        notice, original, replacement, original_delivery, replacement_delivery
    )
    notice.status = "acknowledged"
    notice.acknowledged_at = datetime.now(timezone.utc)
    notice.acknowledgement_reference = payload.acknowledgement_reference
    notice.acknowledgement_notes = payload.notes
    notice.acknowledged_by = actor.id
    await write_audit(
        db, actor_user_id=actor.id,
        action="laboratory.reliability.report.supersession_notice.acknowledge",
        entity_type="laboratory_reliability_report_notice", entity_id=str(notice.id),
        details=_reliability_notice_audit_details(
            notice, original, replacement, original_delivery, replacement_delivery,
        ),
    )
    await db.commit()
    await db.refresh(notice)
    return _reliability_report_notice_view(notice)


def _reliability_notice_audit_details(
    notice: LaboratoryReliabilityReportNotice,
    original: LaboratoryReliabilityReport,
    replacement: LaboratoryReliabilityReport,
    original_delivery: LaboratoryReliabilityReportDelivery,
    replacement_delivery: LaboratoryReliabilityReportDelivery | None = None,
) -> dict[str, Any]:
    """Preserve the complete report-version, recipient, delivery and acknowledgement chain."""
    def timestamp(value):
        return value.isoformat() if value is not None else None

    def report_snapshot(report):
        return {
            "id": report.id,
            "report_code": report.report_code,
            "version": report.version,
            "status": report.status,
            "snapshot_sha256": report.snapshot_sha256,
        }

    def delivery_snapshot(delivery):
        if delivery is None:
            return None
        return {
            "id": delivery.id,
            "report_id": delivery.report_id,
            "channel": delivery.channel,
            "recipient_name": delivery.recipient_name,
            "recipient_email": delivery.recipient_email,
            "evidence_reference": delivery.evidence_reference,
            "delivered_by": delivery.delivered_by,
            "delivered_at": timestamp(delivery.delivered_at),
        }

    return {
        "notice_id": notice.id,
        "status": notice.status,
        "original_report": report_snapshot(original),
        "replacement_report": report_snapshot(replacement),
        "original_delivery": delivery_snapshot(original_delivery),
        "replacement_delivery": delivery_snapshot(replacement_delivery),
        "recipient_name": notice.recipient_name,
        "recipient_email": notice.recipient_email,
        "channel": notice.channel,
        "notified_at": timestamp(notice.notified_at),
        "notification_evidence_reference": notice.notification_evidence_reference,
        "notification_notes": notice.notification_notes,
        "notified_by": notice.notified_by,
        "acknowledged_at": timestamp(notice.acknowledged_at),
        "acknowledgement_reference": notice.acknowledgement_reference,
        "acknowledgement_notes": notice.acknowledgement_notes,
        "acknowledged_by": notice.acknowledged_by,
        "created_at": timestamp(notice.created_at),
    }


def _reliability_report_notice_view(row: LaboratoryReliabilityReportNotice) -> dict[str, Any]:
    return {
        "id": row.id, "original_report_id": row.original_report_id,
        "replacement_report_id": row.replacement_report_id, "original_delivery_id": row.original_delivery_id, "replacement_delivery_id": row.replacement_delivery_id,
        "recipient_name": row.recipient_name, "recipient_email": row.recipient_email,
        "channel": row.channel, "status": row.status, "notified_at": row.notified_at,
        "notification_evidence_reference": row.notification_evidence_reference,
        "notification_notes": row.notification_notes, "notified_by": row.notified_by,
        "acknowledged_at": row.acknowledged_at, "acknowledgement_reference": row.acknowledgement_reference,
        "acknowledgement_notes": row.acknowledgement_notes, "acknowledged_by": row.acknowledged_by,
        "created_at": row.created_at,
    }


@router.get("/reports/{report_id}/deliveries")
async def list_reliability_report_deliveries(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    report = await db.get(LaboratoryReliabilityReport, report_id)
    if report is None:
        raise HTTPException(404, "可靠性报告不存在")
    rows = (await db.scalars(select(LaboratoryReliabilityReportDelivery).where(LaboratoryReliabilityReportDelivery.report_id == report_id).order_by(LaboratoryReliabilityReportDelivery.delivered_at, LaboratoryReliabilityReportDelivery.id))).all()
    return [_reliability_report_delivery_view(row) for row in rows]


def _reliability_report_delivery_view(row: LaboratoryReliabilityReportDelivery) -> dict[str, Any]:
    return {"id": row.id, "report_id": row.report_id, "channel": row.channel, "recipient_name": row.recipient_name, "recipient_email": row.recipient_email, "evidence_reference": row.evidence_reference, "notes": row.notes, "delivered_by": row.delivered_by, "delivered_at": row.delivered_at, "created_at": row.created_at}
