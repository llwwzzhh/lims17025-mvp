"""Versioned report workflow for customer-submitted optocoupler samples."""
from datetime import datetime, timezone
import hashlib
import hmac
from io import BytesIO
from pathlib import Path
import json
import math
import re
from typing import Annotated, Any
from types import SimpleNamespace
from xml.sax.saxutils import escape

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import and_, func, or_, select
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

from app.core.audit import write_audit
from app.core.config import settings
from app.core.security import require_permission
from app.db import get_db
from app.models.core import Contract, Customer, Equipment, EquipmentCalibration, EquipmentCalibrationCertificateFile, EquipmentCalibrationImpactAssessment, Sample, SampleDisposition, ControlledDocument, DocumentVersion, EquipmentCalibrationReportRestriction, TestTask, TestTemplate
from app.models.identity import AuditLog, User
from app.models.optocoupler import ICOptocouplerSpecification, LaboratoryOptocouplerReport, LaboratoryOptocouplerTestRecord, LaboratoryOptocouplerReportDelivery, LaboratoryOptocouplerReportArtifact, LaboratoryOptocouplerLegacyDeliveryArtifact, LaboratoryOptocouplerLegacySnapshotVerification, LaboratoryOptocouplerDataCorrection, LaboratoryOptocouplerReportTemplate, LaboratoryOptocouplerReportNotice, LaboratoryOptocouplerReportNoticeFollowUpEvent, LaboratoryOptocouplerReportDisputeQualityLink, LaboratoryOptocouplerImportBatch, LaboratoryOptocouplerRetest
from app.models.laboratory_complaints import LaboratoryComplaint, LaboratoryComplaintEvent, LaboratoryComplaintNonconformity
from app.models.quality import CAPAAction, Nonconformity
from app.models.method_change_impact import MethodChangeImpactAssessment, MethodChangeImpactEvent
from app.models.method_validation import MethodValidation
from app.models.semiconductor import ICProduct
from app.models.laboratory_scope import LaboratoryTechnicalScope
from app.api.laboratory_scope import _technical_scope_covers_observation

router = APIRouter(prefix="/api/laboratory/optocoupler-tests/reports", tags=["independent laboratory optocoupler reports"])

async def _load_complete_opto_register_rows(db: AsyncSession, query, batch_size: int = 500):
    """Read every matching optocoupler register row in bounded batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)



def _locked_dispute_nonconformity_query(nonconformity_id: int):
    return select(Nonconformity).where(
        Nonconformity.id == nonconformity_id
    ).order_by(Nonconformity.id).with_for_update()


def _locked_dispute_capa_action_query(action_id: int):
    return select(CAPAAction).where(
        CAPAAction.id == action_id
    ).order_by(CAPAAction.id).with_for_update()


class ReportCreate(BaseModel):
    @field_validator("sample_id", mode="before")
    @classmethod
    def reject_boolean_sample_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("sample_id must be an integer, not a boolean")
        return value

    report_code: str = Field(min_length=3, max_length=80)
    sample_id: int = Field(gt=0)
    template_code: str = Field(default="DEFAULT", min_length=2, max_length=80)
    template_version: int | None = Field(default=None, gt=0)

    @field_validator("template_version", mode="before")
    @classmethod
    def reject_boolean_template_version(cls, value):
        if isinstance(value, bool):
            raise ValueError("template_version must be an integer, not a boolean")
        return value

    @field_validator("template_code")
    @classmethod
    def normalize_template_code(cls, value: str) -> str:
        value = value.strip().upper()
        if not value or any(char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for char in value):
            raise ValueError("Template code must be a bounded uppercase identifier")
        return value

    @field_validator("report_code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        value = value.strip().upper()
        if not value:
            raise ValueError("Report code cannot be blank")
        return value


class ReportTemplateCreate(BaseModel):
    template_code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=1, max_length=120)
    config: dict[str, Any] = Field(default_factory=lambda: {
        "title": "光电耦合器客户样品检测报告",
        "page_size": "A4",
        "orientation": "landscape",
        "show_scope_assessment": True,
        "show_quality_checklist": True,
        "show_import_traceability": True,
    })
    include_accreditation_mark_placeholder: bool = False

    @field_validator("template_code")
    @classmethod
    def normalize_template_code(cls, value: str) -> str:
        value = value.strip().upper()
        if not value or any(char not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-" for char in value):
            raise ValueError("Template code must be a bounded uppercase identifier")
        return value

    @field_validator("name")
    @classmethod
    def normalize_template_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Template name cannot be blank")
        return value


class ReportDeliveryCreate(BaseModel):
    @field_validator("replaces_delivery_id", mode="before")
    @classmethod
    def reject_boolean_replaced_delivery_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("replaces_delivery_id must be an integer, not a boolean")
        return value

    channel: str
    recipient_name: str = Field(min_length=2, max_length=200)
    recipient_email: str | None = Field(default=None, max_length=320)
    evidence_reference: str = Field(min_length=3, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)
    replaces_delivery_id: int | None = Field(default=None, gt=0)

    @field_validator("channel")
    @classmethod
    def valid_channel(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"email", "portal", "physical"}:
            raise ValueError("Delivery channel must be email, portal or physical")
        return value

    @field_validator("recipient_name", "evidence_reference")
    @classmethod
    def trim_required_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Recipient and delivery evidence are required")
        return value

    @field_validator("recipient_email")
    @classmethod
    def trim_email(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value):
            raise ValueError("Recipient email address is invalid")
        return value

    @field_validator("notes")
    @classmethod
    def trim_notes(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def require_email_for_email_channel(self):
        if self.channel == "email" and not self.recipient_email:
            raise ValueError("An email address is required for email delivery")
        return self



class LegacySnapshotVerificationCreate(BaseModel):
    evidence_reference: str = Field(min_length=5, max_length=1000)
    verification_notes: str = Field(min_length=20, max_length=4000)

    @field_validator("evidence_reference", "verification_notes")
    @classmethod
    def trim_verification_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Historical verification evidence and notes are required")
        return value


class LegacyDeliveryArtifactVerificationCreate(BaseModel):
    evidence_reference: str = Field(min_length=5, max_length=1000)
    verification_notes: str = Field(min_length=30, max_length=4000)

    @field_validator("evidence_reference", "verification_notes")
    @classmethod
    def trim_legacy_artifact_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A historical PDF evidence reference and verification notes are required")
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
    @field_validator("correction_request_id", mode="before")
    @classmethod
    def reject_boolean_correction_request_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("correction_request_id must be an integer, not a boolean")
        return value

    reason: str = Field(min_length=3, max_length=2000)
    correction_request_id: int = Field(gt=0)

    @field_validator("reason")
    @classmethod
    def meaningful_reason(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("A revision reason is required")
        return value



def _build_report_scope_assessment(*, records, product_family: str, active_scopes: list) -> dict[str, Any]:
    """Capture current internal-scope matching per result without implying accreditation."""
    observations = []
    for record in records:
        matches = [
            scope for scope in active_scopes
            if _technical_scope_covers_observation(
                scope=scope, product_family=product_family,
                test_stage=record.test_stage, parameter_code=record.parameter_code,
                method_document_id=record.method_document_id,
                method_version=record.method_version, unit=record.unit,
                measured_value=record.measured_value,
            )
        ]
        observations.append({
            "record_id": record.id,
            "test_stage": record.test_stage,
            "covered": bool(matches),
            "matched_scopes": [{
                "scope_id": scope.id, "scope_code": scope.scope_code,
                "revision": scope.revision, "test_item": scope.test_item,
                "facility": scope.facility,
                "measurement_uncertainty": scope.measurement_uncertainty,
                "decision_rule": scope.decision_rule,
            } for scope in matches],
        })
    covered = sum(1 for row in observations if row["covered"])
    return {
        "assessment_type": "internal_technical_scope_match",
        "accreditation_claim": False,
        "covered_record_count": covered,
        "uncovered_record_count": len(observations) - covered,
        "observation_count": len(observations),
        "observations": observations,
        "disclaimer": "Internal technical-scope matching only; this assessment does not establish CNAS or other accreditation.",
    }


def _invalidate_corrected_scope_assessment(content: dict[str, Any], corrected_record_id: int) -> None:
    """Do not reuse a scope match calculated from a measurement that was later corrected."""
    assessment = content.get("technical_scope_assessment")
    if not isinstance(assessment, dict):
        return
    previous = json.loads(json.dumps(assessment, ensure_ascii=False))
    assessment["superseded_assessment"] = previous
    assessment["assessment_status"] = "reassessment_required_after_data_correction"
    observations = assessment.get("observations", [])
    if not isinstance(observations, list) or any(not isinstance(row, dict) for row in observations):
        assessment["assessment_integrity_error"] = "malformed_scope_assessment_observations"
        return
    matched_corrected_observation = False
    for observation in observations:
        if isinstance(observation, dict) and observation.get("record_id") == corrected_record_id:
            observation["covered"] = False
            observation["matched_scopes"] = []
            observation["reassessment_required"] = True
            matched_corrected_observation = True
    if not matched_corrected_observation:
        # Never let a corrected result pass approval when its prior scope assessment
        # cannot be tied to the corrected source record.
        assessment["assessment_integrity_error"] = "corrected_record_missing_from_scope_assessment"
    covered = sum(1 for row in observations if row.get("covered"))
    assessment["covered_record_count"] = covered
    assessment["uncovered_record_count"] = len(observations) - covered
    assessment["disclaimer"] = (
        "Internal technical-scope matching only; this assessment does not establish CNAS or other "
        "accreditation. The corrected observation requires a fresh scope assessment before relying "
        "on a match; its previous assessment is retained as superseded history."
    )


def _scope_reassessment_rows(content: dict[str, Any]) -> list[dict[str, Any]]:
    """Return corrected scope rows only after validating both linked snapshot collections."""
    assessment = (content or {}).get("technical_scope_assessment")
    if not isinstance(assessment, dict):
        raise HTTPException(409, "This report has no valid technical-scope assessment to reassess")
    assessment_rows = assessment.get("observations")
    source_rows = (content or {}).get("observations")
    if (not isinstance(assessment_rows, list) or not assessment_rows
            or any(not isinstance(row, dict) for row in assessment_rows)):
        raise HTTPException(409, "The technical-scope assessment observations are malformed")
    if not isinstance(source_rows, list) or any(not isinstance(row, dict) for row in source_rows):
        raise HTTPException(409, "The report source observations are malformed")
    source_ids = [row.get("record_id") for row in source_rows]
    if any(isinstance(value, bool) or not isinstance(value, int) for value in source_ids):
        raise HTTPException(409, "The report contains invalid source observation identifiers")
    if len(source_ids) != len(set(source_ids)):
        raise HTTPException(409, "The report contains duplicate source observation identifiers")
    pending = [row for row in assessment_rows if row.get("reassessment_required")]
    for row in pending:
        if row.get("record_id") not in source_ids:
            raise HTTPException(409, "A corrected observation is missing from the report snapshot")
    return pending


def _has_pending_scope_reassessment(content: dict[str, Any]) -> bool:
    """Fail closed when a present internal-scope assessment is incomplete or inconsistent."""
    assessment = (content or {}).get("technical_scope_assessment")
    if assessment is None:
        return False  # Legacy reports created before scope assessments were introduced.
    if not isinstance(assessment, dict):
        return True
    if assessment.get("assessment_integrity_error"):
        return True
    observations = assessment.get("observations")
    if not isinstance(observations, list) or not observations:
        return True
    if assessment.get("assessment_type") != "internal_technical_scope_match":
        return True
    if assessment.get("accreditation_claim") is not False:
        return True
    if assessment.get("observation_count") != len(observations):
        return True
    covered_count = assessment.get("covered_record_count")
    uncovered_count = assessment.get("uncovered_record_count")
    if (isinstance(covered_count, bool) or not isinstance(covered_count, int)
            or isinstance(uncovered_count, bool) or not isinstance(uncovered_count, int)
            or covered_count < 0 or uncovered_count < 0
            or covered_count + uncovered_count != len(observations)):
        return True
    record_ids = []
    actual_covered = 0
    for row in observations:
        if not isinstance(row, dict):
            return True
        record_id = row.get("record_id")
        if isinstance(record_id, bool) or not isinstance(record_id, int):
            return True
        record_ids.append(record_id)
        if not isinstance(row.get("covered"), bool) or not isinstance(row.get("matched_scopes"), list):
            return True
        if row["covered"] != bool(row["matched_scopes"]):
            return True
        actual_covered += int(row["covered"])
        if row.get("reassessment_required"):
            return True
    if len(set(record_ids)) != len(record_ids) or actual_covered != covered_count:
        return True
    return False


def _assess_equipment_calibration_at_measurement(*, calibrations: list[dict[str, Any]], measured_at: str | None) -> dict[str, Any]:
    """Assess the latest calibration known at measurement time; never use a later certificate."""
    if not measured_at:
        return {"status": "warning", "reason": "measurement_time_missing", "calibration_id": None}
    try:
        measured_time = datetime.fromisoformat(measured_at.replace("Z", "+00:00"))
        if measured_time.tzinfo is None:
            measured_time = measured_time.replace(tzinfo=timezone.utc)
        measured_time = measured_time.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return {"status": "warning", "reason": "measurement_time_invalid", "calibration_id": None}

    eligible = []
    for item in calibrations:
        try:
            calibrated_at = datetime.fromisoformat(item["calibrated_at"].replace("Z", "+00:00"))
            if calibrated_at.tzinfo is None:
                calibrated_at = calibrated_at.replace(tzinfo=timezone.utc)
            calibrated_at = calibrated_at.astimezone(timezone.utc)
        except (KeyError, TypeError, ValueError):
            continue
        if calibrated_at <= measured_time:
            eligible.append((calibrated_at, item))
    if not eligible:
        return {"status": "warning", "reason": "no_calibration_before_measurement", "calibration_id": None}

    calibrated_at, latest = max(eligible, key=lambda pair: (pair[0], pair[1].get("id") or 0))
    evidence = {
        "calibration_id": latest.get("id"),
        "certificate_number": latest.get("certificate_number"),
        "calibrated_at": latest.get("calibrated_at"),
        "valid_until": latest.get("valid_until"),
        "result": latest.get("result"),
        "certificate_archive": latest.get("certificate_archive"),
    }
    try:
        valid_until = datetime.fromisoformat(latest["valid_until"].replace("Z", "+00:00"))
        if valid_until.tzinfo is None:
            valid_until = valid_until.replace(tzinfo=timezone.utc)
        valid_until = valid_until.astimezone(timezone.utc)
    except (KeyError, TypeError, ValueError):
        return {"status": "warning", "reason": "calibration_validity_missing_or_invalid", **evidence}
    if latest.get("result") != "pass":
        return {"status": "warning", "reason": "latest_calibration_not_pass", **evidence}
    if valid_until < measured_time:
        return {"status": "warning", "reason": "calibration_expired_at_measurement", **evidence}
    archive = latest.get("certificate_archive")
    if (
        not isinstance(archive, dict)
        or isinstance(archive.get("file_id"), bool)
        or not isinstance(archive.get("file_id"), int)
        or archive.get("file_id") <= 0
        or not isinstance(archive.get("file_name"), str)
        or not archive.get("file_name").strip()
        or not isinstance(archive.get("sha256"), str)
        or not re.fullmatch(r"[0-9a-f]{64}", archive.get("sha256"))
        or archive.get("integrity_verified") is not True
    ):
        return {"status": "warning", "reason": "calibration_certificate_archive_missing_or_invalid", **evidence}
    return {"status": "pass", "reason": "valid_pass_calibration_at_measurement", **evidence}



def _build_report_specification_snapshot(specification) -> dict[str, Any]:
    """Capture the approved optocoupler specification and its approval provenance."""
    if specification is None:
        raise HTTPException(409, "The report has no approved product specification revision")
    if (specification.status != "approved" or specification.approved_by is None
            or specification.approved_at is None):
        raise HTTPException(409, "The report specification revision must have independent approval evidence")
    approved_at = specification.approved_at
    if approved_at.tzinfo is None or approved_at.utcoffset() is None:
        raise HTTPException(409, "The report specification approval timestamp must be timezone-aware")
    fields = (
        "channel_count", "output_topology", "isolation_voltage_vrms",
        "ctr_min_percent", "ctr_max_percent", "led_forward_current_ma",
        "led_forward_voltage_max_v", "collector_emitter_voltage_max_v",
        "collector_current_max_ma", "collector_emitter_saturation_voltage_max_v",
        "dark_current_max_ua", "rise_time_max_us", "fall_time_max_us",
        "propagation_delay_max_us", "cmti_min_kv_per_us",
        "isolation_resistance_min_gohm", "input_output_capacitance_max_pf",
        "led_reverse_voltage_max_v", "collector_emitter_breakdown_min_v",
        "operating_temperature_min_c", "operating_temperature_max_c",
        "creepage_distance_min_mm", "clearance_distance_min_mm",
    )
    return {
        "specification_id": specification.id,
        "product_id": specification.product_id,
        "revision": specification.specification_revision,
        "status_at_report_creation": specification.status,
        "approved_by": specification.approved_by,
        "approved_at": approved_at.isoformat(),
        "acceptance_limits": json.loads(json.dumps(specification.acceptance_limits or {}, ensure_ascii=False, allow_nan=False)),
        "required_test_parameters": json.loads(json.dumps(specification.required_test_parameters or [], ensure_ascii=False, allow_nan=False)),
        "required_sample_quantity": specification.required_sample_quantity,
        "technical_limits": {field: getattr(specification, field) for field in fields},
    }



def _report_pdf_approval_rows(report: LaboratoryOptocouplerReport) -> list[list[str]]:
    """Expose the immutable report and specification approval provenance in the issued PDF."""
    rows: list[list[str]] = []
    for label, actor_id, approved_at in (
        ("技术审核人", report.technical_reviewed_by, report.technical_reviewed_at),
        ("报告批准人", report.approved_by, report.approved_at),
    ):
        if (isinstance(actor_id, bool) or not isinstance(actor_id, int) or actor_id <= 0
                or approved_at is None or approved_at.tzinfo is None
                or approved_at.utcoffset() is None):
            raise HTTPException(409, label + "或批准时间缺失，无法生成正式报告 PDF")
        rows.append([label, str(actor_id), "时间", approved_at.isoformat()])
    specification = (report.content or {}).get("specification") or {}
    if specification:
        spec_approver = specification.get("approved_by")
        spec_approved_at = specification.get("approved_at")
        try:
            parsed_time = datetime.fromisoformat(str(spec_approved_at).replace("Z", "+00:00"))
        except (TypeError, ValueError):
            parsed_time = None
        if (isinstance(spec_approver, bool) or not isinstance(spec_approver, int)
                or spec_approver <= 0 or parsed_time is None
                or parsed_time.tzinfo is None or parsed_time.utcoffset() is None
                or specification.get("status_at_report_creation") != "approved"):
            raise HTTPException(409, "产品规格审批证据不完整，无法生成正式报告 PDF")
        rows.append(["规格批准人", str(spec_approver), "规格批准时间", parsed_time.isoformat()])
    return rows

def _is_package_inspection_parameter(parameter_code: str) -> bool:
    code = parameter_code.strip().upper().replace("-", "_")
    package_codes = {"DIMENSION", "LEAD_SPACING", "PACKAGE_DIMENSION", "SHEAR", "PULL"}
    return code in package_codes or any(code.startswith(prefix + "_") for prefix in package_codes)


def _build_report_quality_checklist(
    *,
    sample: dict[str, Any],
    specification_revision: str,
    observations: list[dict[str, Any]],
    technical_scope_assessment: dict[str, Any] | None,
    required_test_parameters: list[str] | None = None,
) -> dict[str, Any]:
    """Build an evidence-based checklist; warnings never rewrite measurement verdicts."""
    checks: list[dict[str, Any]] = []

    sample_traceable = bool(
        sample.get("id") and sample.get("code")
        and (sample.get("lot_number") or sample.get("serial_number") or sample.get("model"))
    )
    checks.append({
        "code": "sample_traceability",
        "status": "pass" if sample_traceable else "warning",
        "message": "样品编号及批次/序列号/型号信息可追溯" if sample_traceable else "样品编号或批次、序列号、型号信息不完整，请核对收样记录",
        "source_record_ids": [],
    })

    specification_present = isinstance(specification_revision, str) and bool(specification_revision.strip())
    checks.append({
        "code": "specification_revision",
        "status": "pass" if specification_present else "warning",
        "message": f"报告采用规格版本 {specification_revision}" if specification_present else "缺少规格版本标识",
        "source_record_ids": [row.get("record_id") for row in observations if row.get("record_id") is not None],
    })

    required = {
        value.strip() for value in (required_test_parameters or [])
        if isinstance(value, str) and value.strip()
    }
    observed_parameters = {
        row.get("parameter_code") for row in observations
        if isinstance(row.get("parameter_code"), str) and row["parameter_code"].strip()
    }
    missing_required = sorted(required - observed_parameters)
    checks.append({
        "code": "required_test_parameter_coverage",
        "status": "not_applicable" if not required else ("warning" if missing_required else "pass"),
        "message": (
            "批准规格未配置必检项目" if not required else
            f"缺少批准规格要求的检测项目：{', '.join(missing_required)}" if missing_required else
            "报告已覆盖批准规格配置的全部必检项目"
        ),
        "source_record_ids": [
            row.get("record_id") for row in observations
            if row.get("parameter_code") in required or row.get("record_id") is not None
        ],
    })
    required_package = {code for code in required if _is_package_inspection_parameter(code)}
    observed_package = {
        row.get("parameter_code") for row in observations
        if row.get("test_stage") == "package" and isinstance(row.get("parameter_code"), str)
    }
    missing_package = sorted(required_package - observed_package)
    checks.append({
        "code": "package_inspection_coverage",
        "status": (
            "not_applicable" if not required_package else
            "warning" if missing_package else "pass"
        ),
        "message": (
            "批准规格未配置封装检验项目" if not required_package else
            f"最终报告缺少封装检验记录：{', '.join(missing_package)}" if missing_package else
            "最终报告已关联批准规格要求的封装检验记录"
        ),
        "source_record_ids": [
            row.get("record_id") for row in observations
            if row.get("test_stage") == "package" and row.get("parameter_code") in required_package
        ],
    })

    method_missing = [
        row.get("record_id") for row in observations
        if not row.get("method_document_id") or not row.get("method_code") or not row.get("method_version")
    ]
    checks.append({
        "code": "controlled_method_traceability",
        "status": "warning" if method_missing else "pass",
        "message": "部分记录缺少受控方法编号或版本" if method_missing else "检测记录均关联受控方法编号及版本",
        "source_record_ids": method_missing or [row.get("record_id") for row in observations],
    })

    equipment_missing = [
        row.get("record_id") for row in observations
        if not row.get("equipment_id") or not row.get("equipment_code")
    ]
    checks.append({
        "code": "equipment_traceability",
        "status": "warning" if equipment_missing else "pass",
        "message": "部分记录缺少设备编号关联" if equipment_missing else "检测记录均具备设备编号追溯信息",
        "source_record_ids": equipment_missing or [row.get("record_id") for row in observations],
    })

    calibration_warning_ids = [
        row.get("record_id") for row in observations
        if not isinstance(row.get("equipment_calibration"), dict)
        or row["equipment_calibration"].get("status") != "pass"
    ]
    checks.append({
        "code": "equipment_calibration_at_measurement",
        "status": "warning" if calibration_warning_ids else "pass",
        "message": "部分记录无法证明设备在实际测量时间处于有效且合格的校准周期，请核对校准证书" if calibration_warning_ids else "所有记录均匹配测量时点有效且结果合格的最近一次校准证书",
        "source_record_ids": calibration_warning_ids or [row.get("record_id") for row in observations],
    })

    imported = [row for row in observations if row.get("import_batch_id") is not None]
    missing_import_evidence = [
        row.get("record_id") for row in imported
        if (
            isinstance(row.get("import_batch_id"), bool)
            or not isinstance(row.get("import_batch_id"), int)
            or row.get("import_batch_id") <= 0
            or not isinstance(row.get("source_filename"), str)
            or not row.get("source_filename").strip()
            or not isinstance(row.get("source_file_sha256"), str)
            or re.fullmatch(r"[0-9a-f]{64}", row.get("source_file_sha256")) is None
            or isinstance(row.get("source_file_row"), bool)
            or not isinstance(row.get("source_file_row"), int)
            or row.get("source_file_row") < 2
        )
    ]
    if imported:
        checks.append({
            "code": "import_source_evidence",
            "status": "warning" if missing_import_evidence else "pass",
            "message": "部分导入记录缺少原始文件哈希、文件名或源行号" if missing_import_evidence else "导入记录均关联原始文件哈希、文件名及源行号",
            "source_record_ids": missing_import_evidence or [row.get("record_id") for row in imported],
        })
    else:
        checks.append({
            "code": "import_source_evidence",
            "status": "not_applicable",
            "message": "本报告记录未使用文件导入批次",
            "source_record_ids": [row.get("record_id") for row in observations],
        })

    quality_warning_ids = [
        row.get("record_id") for row in observations
        if row.get("data_quality_warnings")
    ]
    checks.append({
        "code": "raw_reading_consistency",
        "status": "warning" if quality_warning_ids else (
            "pass" if any(row.get("raw_readings") for row in observations) else "not_applicable"
        ),
        "message": "存在汇总值与原始读数范围不一致的记录，需人工核对" if quality_warning_ids else (
            "已提供原始读数，未发现已配置的范围一致性提示" if any(row.get("raw_readings") for row in observations)
            else "未提供逐次原始读数；本项不作一致性判定"
        ),
        "source_record_ids": quality_warning_ids or [row.get("record_id") for row in observations],
    })

    if isinstance(technical_scope_assessment, dict):
        uncovered = [
            row.get("record_id") for row in technical_scope_assessment.get("observations", [])
            if isinstance(row, dict) and not row.get("covered")
        ]
        checks.append({
            "code": "internal_technical_scope_match",
            "status": "warning" if uncovered else "pass",
            "message": "部分检测项目未匹配当前内部技术范围，需确认能力覆盖情况" if uncovered else "检测项目均匹配当前内部技术范围",
            "source_record_ids": uncovered or [row.get("record_id") for row in observations],
        })

    counts = {
        status: sum(1 for check in checks if check["status"] == status)
        for status in ("pass", "warning", "not_applicable")
    }
    return {
        "checklist_version": 1,
        "overall_status": "attention_required" if counts["warning"] else "checked",
        "counts": counts,
        "checks": checks,
        "disclaimer": "本清单仅核查报告快照中可见的追溯与数据质量证据；不替代校准证书有效性审查、技术审核或授权批准，也不自动改变检测结果判定。",
    }


def _report_template_snapshot(template: LaboratoryOptocouplerReportTemplate) -> dict[str, Any]:
    placeholder = bool(template.include_accreditation_mark_placeholder)
    return {
        "id": template.id,
        "template_code": template.template_code,
        "version": template.version,
        "name": template.name,
        "config": dict(template.config or {}),
        "include_accreditation_mark_placeholder": placeholder,
        "accreditation_mark_policy": "placeholder_only_no_claim" if placeholder else "disabled",
        "disclaimer": "此设置仅控制空白认可标识占位框；不代表实验室已获得任何认可，不生成或展示真实认可标识。",
    }


def _report_content_digest(content: dict[str, Any]) -> str:
    payload = {key: value for key, value in content.items() if key != "snapshot_sha256"}
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _seal_report_content(content: dict[str, Any]) -> dict[str, Any]:
    content.pop("snapshot_sha256", None)
    content["snapshot_sha256"] = _report_content_digest(content)
    return content


def _verify_report_snapshot(report: LaboratoryOptocouplerReport) -> str:
    content = report.content
    if not isinstance(content, dict):
        raise HTTPException(409, "Report snapshot integrity verification failed; report content must be an object")
    stored = content.get("snapshot_sha256")
    try:
        actual = _report_content_digest(content)
    except (TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(409, "Report snapshot integrity verification failed; report content is not canonical JSON") from exc
    if not isinstance(stored, str) or not re.fullmatch(r"[0-9a-f]{64}", stored) or not hmac.compare_digest(stored, actual):
        raise HTTPException(409, "Report snapshot integrity verification failed; approval or PDF export is blocked")
    return actual


def _verify_delivery_artifact_integrity(
    artifact: LaboratoryOptocouplerReportArtifact,
    report: LaboratoryOptocouplerReport,
) -> LaboratoryOptocouplerReportArtifact:
    snapshot_digest = _verify_report_snapshot(report)
    pdf_content = artifact.pdf_content
    stored_snapshot_digest = artifact.snapshot_sha256
    stored_pdf_digest = artifact.pdf_sha256
    if (
        not isinstance(pdf_content, bytes) or not pdf_content
        or not isinstance(stored_snapshot_digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", stored_snapshot_digest)
        or not isinstance(stored_pdf_digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", stored_pdf_digest)
    ):
        raise HTTPException(409, "The retained delivery PDF has malformed integrity metadata or content")
    actual_pdf_digest = hashlib.sha256(pdf_content).hexdigest()
    if (
        artifact.report_id != report.id
        or not hmac.compare_digest(stored_snapshot_digest, snapshot_digest)
        or not hmac.compare_digest(stored_pdf_digest, actual_pdf_digest)
    ):
        raise HTTPException(409, "The retained delivery PDF failed snapshot or file-integrity verification")
    return artifact


async def _verified_delivery_artifact(
    db: AsyncSession,
    delivery: LaboratoryOptocouplerReportDelivery,
    report: LaboratoryOptocouplerReport,
) -> LaboratoryOptocouplerReportArtifact:
    if delivery.report_id != report.id:
        raise HTTPException(422, "The delivery does not belong to the referenced report")
    artifact = await db.scalar(select(LaboratoryOptocouplerReportArtifact).where(
        LaboratoryOptocouplerReportArtifact.delivery_id == delivery.id
    ).with_for_update())
    if artifact is not None:
        return _verify_delivery_artifact_integrity(artifact, report)
    legacy = await db.scalar(select(LaboratoryOptocouplerLegacyDeliveryArtifact).where(
        LaboratoryOptocouplerLegacyDeliveryArtifact.delivery_id == delivery.id
    ).with_for_update())
    if legacy is None:
        raise HTTPException(409, "The historical delivery has no original PDF or independently verified legacy PDF archive")
    snapshot_digest = _verify_report_snapshot(report)
    legacy_pdf_content = legacy.pdf_content
    if (
        not isinstance(legacy_pdf_content, bytes) or not legacy_pdf_content
        or not isinstance(legacy.snapshot_sha256, str)
        or not re.fullmatch(r"[0-9a-f]{64}", legacy.snapshot_sha256)
        or not isinstance(legacy.pdf_sha256, str)
        or not re.fullmatch(r"[0-9a-f]{64}", legacy.pdf_sha256)
    ):
        raise HTTPException(409, "The legacy delivery PDF has malformed integrity metadata or content")
    actual_pdf_digest = hashlib.sha256(legacy_pdf_content).hexdigest()
    if legacy.report_id != report.id or not hmac.compare_digest(legacy.snapshot_sha256, snapshot_digest) or not hmac.compare_digest(legacy.pdf_sha256, actual_pdf_digest):
        raise HTTPException(409, "The legacy delivery PDF failed snapshot or file-integrity verification")
    return legacy



def check_legacy_snapshot_verification(
    *,
    status: str,
    snapshot_sha256: str | None,
    created_by: int,
    technical_reviewer_id: int | None,
    approved_by: int | None,
    actor_id: int,
    evidence_reference: str,
    verification_notes: str,
) -> None:
    if status not in {"approved", "superseded"}:
        raise HTTPException(409, "Only an already issued historical report can enter legacy snapshot verification")
    if snapshot_sha256:
        raise HTTPException(409, "This report already has a sealed snapshot digest")
    if actor_id in {created_by, technical_reviewer_id, approved_by}:
        raise HTTPException(403, "The author, technical reviewer and approver cannot independently verify this legacy snapshot")
    if len(evidence_reference.strip()) < 5 or len(verification_notes.strip()) < 20:
        raise HTTPException(422, "A traceable source evidence reference and substantive verification notes are required")


def check_legacy_delivery_artifact_verification(
    *, delivery_report_id: int, report_id: int, delivered_by: int, report_created_by: int,
    technical_reviewer_id: int | None, approved_by: int | None, actor_id: int,
    content_type: str | None, filename: str | None, pdf_content: bytes,
    evidence_reference: str, verification_notes: str,
) -> str:
    if delivery_report_id != report_id:
        raise HTTPException(422, "The delivery does not belong to this report")
    if actor_id in {delivered_by, report_created_by, technical_reviewer_id, approved_by}:
        raise HTTPException(403, "The original delivery operator and report author/reviewers cannot verify its historical PDF")
    if content_type != "application/pdf" or not (filename or "").lower().endswith(".pdf"):
        raise HTTPException(415, "Upload the actual historical issued PDF file")
    if not pdf_content or len(pdf_content) > 20 * 1024 * 1024:
        raise HTTPException(413, "Historical PDF must be between 1 byte and 20 MiB")
    if not pdf_content.startswith(b"%PDF-") or b"%%EOF" not in pdf_content[-2048:]:
        raise HTTPException(422, "The uploaded file does not have a valid PDF header and EOF marker")
    if len(evidence_reference.strip()) < 5 or len(verification_notes.strip()) < 30:
        raise HTTPException(422, "Traceable source evidence and substantive independent verification notes are required")
    return hashlib.sha256(pdf_content).hexdigest()

def check_technical_review(*, status: str, created_by: int, actor_id: int) -> None:
    if status != "technical_review":
        raise HTTPException(409, "Report is not awaiting technical review")
    if created_by == actor_id:
        raise HTTPException(403, "The report author cannot technically review their own report")


def _report_signer_traceability(report: LaboratoryOptocouplerReport, audit_logs: list[Any]) -> dict[str, Any]:
    """Reconcile persisted report decision fields with immutable signer audit snapshots."""
    report_logs = [
        entry for entry in audit_logs
        if entry.entity_type == "laboratory_optocoupler_report"
        and entry.entity_id == str(report.id)
    ]
    review_events = [entry for entry in report_logs
                     if entry.action == "laboratory.optocoupler_report.technical_review"]
    approval_events = [entry for entry in report_logs
                       if entry.action == "laboratory.optocoupler_report.approve"]
    warnings: list[dict[str, Any]] = []
    accepted_reviews = [entry for entry in review_events
                        if (entry.details or {}).get("decision") == "accepted"]
    if report.technical_reviewed_by is not None:
        matching = [entry for entry in accepted_reviews
                    if entry.actor_user_id == report.technical_reviewed_by
                    and isinstance((entry.details or {}).get("signer_snapshot"), dict)
                    and (entry.details or {})["signer_snapshot"].get("user_id") == report.technical_reviewed_by
                    and (entry.details or {})["signer_snapshot"].get("decision") == "technical_review:accepted"]
        if not matching:
            warnings.append({"code": "technical_reviewer_signer_snapshot_missing_or_mismatched",
                             "report_id": report.id})
        else:
            snapshot = (matching[-1].details or {})["signer_snapshot"]
            if snapshot.get("is_active") is not True:
                warnings.append({"code": "technical_reviewer_inactive_at_decision",
                                 "report_id": report.id})
            if "reports.review" not in (snapshot.get("effective_role_permissions") or []):
                warnings.append({"code": "technical_reviewer_permission_snapshot_missing",
                                 "report_id": report.id})
    if report.approved_by is not None:
        matching = [entry for entry in approval_events
                    if entry.actor_user_id == report.approved_by
                    and isinstance((entry.details or {}).get("signer_snapshot"), dict)
                    and (entry.details or {})["signer_snapshot"].get("user_id") == report.approved_by
                    and (entry.details or {})["signer_snapshot"].get("decision") == "report_approval"]
        if not matching:
            warnings.append({"code": "approver_signer_snapshot_missing_or_mismatched",
                             "report_id": report.id})
        else:
            snapshot = (matching[-1].details or {})["signer_snapshot"]
            if snapshot.get("is_active") is not True:
                warnings.append({"code": "approver_inactive_at_decision",
                                 "report_id": report.id})
            if "reports.approve" not in (snapshot.get("effective_role_permissions") or []):
                warnings.append({"code": "approver_permission_snapshot_missing",
                                 "report_id": report.id})
    if report.technical_reviewed_by is not None and report.approved_by is not None:
        if report.technical_reviewed_by == report.approved_by:
            warnings.append({"code": "report_reviewer_and_approver_not_independent",
                             "report_id": report.id})
    if getattr(report, "created_by", None) is not None:
        if report.technical_reviewed_by == report.created_by:
            warnings.append({"code": "report_author_is_technical_reviewer",
                             "report_id": report.id})
        if report.approved_by == report.created_by:
            warnings.append({"code": "report_author_is_approver",
                             "report_id": report.id})
    return {
        "report_id": report.id,
        "technical_review_events": [{
            "actor_user_id": entry.actor_user_id,
            "decision": (entry.details or {}).get("decision"),
            "notes": (entry.details or {}).get("notes"),
            "signer_snapshot": (entry.details or {}).get("signer_snapshot"),
            "recorded_at": entry.created_at,
        } for entry in review_events],
        "approval_events": [{
            "actor_user_id": entry.actor_user_id,
            "signer_snapshot": (entry.details or {}).get("signer_snapshot"),
            "recorded_at": entry.created_at,
        } for entry in approval_events],
        "integrity_status": "attention_required" if warnings else "consistent",
        "warnings": warnings,
    }


def _report_signer_snapshot(actor: User, *, decision: str, captured_at: datetime | None = None) -> dict[str, Any]:
    """Capture immutable identity and RBAC context for each controlled report decision."""
    roles = sorted(
        ({"role_id": role.id, "key": role.key, "name": role.name,
          "permissions": sorted(set(role.permissions or []))}
         for role in (actor.roles or [])),
        key=lambda item: (item["key"], item["role_id"]),
    )
    permissions = sorted({permission for role in roles for permission in role["permissions"]})
    return {
        "user_id": actor.id,
        "username": actor.username,
        "full_name": actor.full_name,
        "is_active": actor.is_active,
        "decision": decision,
        "captured_at": (captured_at or datetime.now(timezone.utc)).isoformat(),
        "roles": roles,
        "effective_role_permissions": permissions,
    }


def _validate_report_technical_review_snapshot(report: LaboratoryOptocouplerReport) -> None:
    """Require an intact, reassessment-complete snapshot before independent review."""
    _verify_report_snapshot(report)
    if _has_pending_scope_reassessment(report.content or {}):
        raise HTTPException(409, "A corrected observation requires a fresh internal technical-scope assessment before technical review")


def check_approval(*, status: str, created_by: int, technical_reviewer_id: int | None, actor_id: int) -> None:
    if status != "technically_reviewed":
        raise HTTPException(409, "Only technically reviewed reports can be approved")
    if (isinstance(technical_reviewer_id, bool)
            or not isinstance(technical_reviewer_id, int)
            or technical_reviewer_id <= 0):
        raise HTTPException(409, "A valid independent technical reviewer record is required before approval")
    if actor_id in {created_by, technical_reviewer_id}:
        raise HTTPException(403, "The report author and technical reviewer cannot approve this report")


def check_revision(*, status: str, reason: str) -> None:
    if status != "approved":
        raise HTTPException(409, "Only approved reports can be revised")
    if not reason.strip():
        raise HTTPException(422, "A revision reason is required")


def check_report_revision_predecessor(*, report_code: str, version: int,
                                      sample_id: int, product_id: int,
                                      specification_revision: str,
                                      predecessor_report_code: str,
                                      predecessor_version: int,
                                      predecessor_sample_id: int,
                                      predecessor_product_id: int,
                                      predecessor_specification_revision: str) -> None:
    """Reject broken report lineage before a revised report can be approved."""
    if (report_code != predecessor_report_code
            or isinstance(version, bool) or not isinstance(version, int)
            or isinstance(predecessor_version, bool) or not isinstance(predecessor_version, int)
            or version != predecessor_version + 1
            or sample_id != predecessor_sample_id
            or product_id != predecessor_product_id
            or specification_revision != predecessor_specification_revision):
        raise HTTPException(409, "The revision does not match the predecessor report identity and version chain")


def check_report_revision_observation_continuity(*, predecessor_content: dict[str, Any], revision_content: dict[str, Any]) -> None:
    """Require a revision to retain every predecessor observation and its evidence, changing only one corrected result."""
    previous = predecessor_content.get("observations")
    revised = revision_content.get("observations")
    if (not isinstance(previous, list) or not isinstance(revised, list)
            or not previous or len(previous) != len(revised)
            or any(not isinstance(row, dict) for row in previous + revised)):
        raise HTTPException(409, "The report revision must retain the complete predecessor observation set")
    previous_ids = [row.get("record_id") for row in previous]
    revised_ids = [row.get("record_id") for row in revised]
    if (any(isinstance(value, bool) or not isinstance(value, int) for value in previous_ids + revised_ids)
            or len(set(previous_ids)) != len(previous_ids)
            or revised_ids != previous_ids):
        raise HTTPException(409, "The report revision observation identifiers or ordering do not match its predecessor")
    changed = []
    allowed_changes = {"measured_value", "verdict", "correction"}
    for old, new in zip(previous, revised):
        if old == new:
            continue
        if (not set(old).issubset(new)
                or any(old.get(key) != new.get(key)
                       for key in old if key not in allowed_changes)
                or any(key not in allowed_changes for key in set(new) - set(old))):
            raise HTTPException(409, "A report revision changed predecessor observation data or traceability evidence outside the corrected result")
        evidence = new.get("correction")
        if not isinstance(evidence, dict):
            raise HTTPException(409, "A changed report observation is missing its approved correction evidence")
        correction_id = evidence.get("correction_request_id")
        if (isinstance(correction_id, bool) or not isinstance(correction_id, int) or correction_id <= 0
                or evidence.get("original_measured_value") != old.get("measured_value")
                or evidence.get("corrected_measured_value") != new.get("measured_value")):
            raise HTTPException(409, "The corrected observation does not match its predecessor value and correction evidence")
        changed.append(new.get("record_id"))
    if len(changed) != 1:
        raise HTTPException(409, "A report revision must contain exactly one evidence-backed corrected observation")


def check_report_revision_snapshot_lineage(*, content: dict[str, Any],
                                            predecessor_report_id: int,
                                            predecessor_snapshot_sha256: str) -> None:
    """Bind a revised snapshot to the exact immutable predecessor snapshot."""
    if (content.get("predecessor_snapshot_report_id") != predecessor_report_id
            or not isinstance(content.get("predecessor_snapshot_sha256"), str)
            or not hmac.compare_digest(
                content.get("predecessor_snapshot_sha256", ""),
                predecessor_snapshot_sha256,
            )):
        raise HTTPException(409, "The revision snapshot does not match the exact predecessor report snapshot")


async def _report_or_404(db: AsyncSession, report_id: int) -> LaboratoryOptocouplerReport:
    item = await db.get(LaboratoryOptocouplerReport, report_id)
    if item is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    return item


def _locked_report_query(report_id: int):
    """Serialize report lifecycle transitions against the same report row."""
    return select(LaboratoryOptocouplerReport).where(
        LaboratoryOptocouplerReport.id == report_id
    ).with_for_update()


def _locked_report_series_query(report_code: str):
    """Lock every version in a stable order before changing report lineage."""
    return select(LaboratoryOptocouplerReport).where(
        LaboratoryOptocouplerReport.report_code == report_code
    ).order_by(
        LaboratoryOptocouplerReport.version,
        LaboratoryOptocouplerReport.id,
    ).with_for_update()


def _require_latest_approved_report(series: list[LaboratoryOptocouplerReport], report_id: int) -> LaboratoryOptocouplerReport:
    report = next((row for row in series if row.id == report_id), None)
    if report is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    if report.status != "approved" or not series or series[-1].id != report.id:
        raise HTTPException(409, "Only the latest approved report revision can be revised")
    return report


def _locked_report_methods_query(method_document_ids: set[int] | list[int]):
    """Lock every method used by a report in stable ID order before snapshot assembly."""
    return select(ControlledDocument).where(
        ControlledDocument.id.in_(sorted(set(method_document_ids)))
    ).order_by(ControlledDocument.id).with_for_update()


def _locked_report_equipments_query(equipment_ids: set[int] | list[int]):
    """Lock all equipment sources in stable ID order before locking their test records."""
    return select(Equipment).where(
        Equipment.id.in_(sorted(set(equipment_ids)))
    ).order_by(Equipment.id).with_for_update()


def _locked_report_snapshot_source_query(model: Any, source_id: int):
    """Lock mutable provenance rows while a report snapshot is assembled."""
    return select(model).where(model.id == source_id).with_for_update()


async def _locked_report_or_404(db: AsyncSession, report_id: int) -> LaboratoryOptocouplerReport:
    item = await db.scalar(_locked_report_query(report_id))
    if item is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    return item



def _report_pdf_import_provenance_rows(content: dict[str, Any]) -> list[list[str]]:
    """Return complete import-file provenance rows for the issued PDF."""
    rows: list[list[str]] = []
    for row in content.get("observations", []):
        if (row.get("import_batch_id") is None
                and not row.get("source_filename")
                and not row.get("source_file_sha256")):
            continue
        template = row.get("source_template") or {}
        template_label = (template.get("name") or "手工列映射") + (
            (" v" + str(template.get("version"))) if template.get("version") else ""
        )
        rows.append([
            str(row.get("record_id") or "—"),
            str(row.get("import_batch_id") or "—"),
            str(row.get("source_filename") or "—"),
            str(row.get("source_file_sha256") or "—"),
            template_label,
        ])
    return rows


def build_report_pdf(report: LaboratoryOptocouplerReport) -> bytes:
    """Render an approved, immutable report snapshot as a Chinese-capable PDF."""
    if report.status not in {"approved", "superseded"}:
        raise HTTPException(409, "Only approved or superseded historical reports can be exported as a formal PDF")
    _verify_report_snapshot(report)
    content = report.content or {}
    presentation = content.get("presentation_template") or {}
    template_config = presentation.get("config") if isinstance(presentation.get("config"), dict) else {}
    orientation = template_config.get("orientation", "landscape")
    pagesize = landscape(A4) if orientation == "landscape" else A4
    template_title = template_config.get("title") or "光电耦合器客户样品检测报告"
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer, pagesize=pagesize, rightMargin=12 * mm, leftMargin=12 * mm,
        topMargin=12 * mm, bottomMargin=12 * mm, title=f"{report.report_code} v{report.version}",
        author="Independent Laboratory LIMS",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle("CJKTitle", parent=styles["Title"], fontName="STSong-Light", fontSize=17, leading=22, alignment=TA_CENTER)
    body_style = ParagraphStyle("CJKBody", parent=styles["BodyText"], fontName="STSong-Light", fontSize=8, leading=11, splitLongWords=1)
    heading_style = ParagraphStyle("CJKHeading", parent=styles["Heading2"], fontName="STSong-Light", fontSize=10, leading=14)
    customer = content.get("customer") or {}
    contract = content.get("contract") or {}
    sample = content.get("sample") or {}
    product = content.get("product") or {}
    summary = [
        ["报告编号", f"{report.report_code} / v{report.version}", "报告状态", "已被更正版本替代" if report.status == "superseded" else "已批准"],
        ["客户", str(customer.get("name", "")), "委托合同", str(contract.get("code", ""))],
        ["样品编号", str(sample.get("code", "")), "产品型号", str(sample.get("model", ""))],
        ["产品目录", f"{product.get('code', '')} / {product.get('name', '')}", "规格版本", report.specification_revision],
        ["检测记录", str(content.get("observation_count", 0)), "PASS / FAIL", f"{content.get('pass_count', 0)} / {content.get('fail_count', 0)}"],
    ]
    summary.extend(_report_pdf_approval_rows(report))
    table_data = [[Paragraph(escape(str(cell)), body_style) for cell in row] for row in summary]
    info_table = Table(table_data, colWidths=[25*mm, 95*mm, 25*mm, 95*mm])
    info_table.setStyle(TableStyle([
        ("FONTNAME", (0,0), (-1,-1), "STSong-Light"), ("BACKGROUND", (0,0), (0,-1), colors.whitesmoke),
        ("BACKGROUND", (2,0), (2,-1), colors.whitesmoke), ("GRID", (0,0), (-1,-1), 0.4, colors.grey),
        ("VALIGN", (0,0), (-1,-1), "MIDDLE"), ("LEFTPADDING", (0,0), (-1,-1), 5),
        ("RIGHTPADDING", (0,0), (-1,-1), 5), ("TOPPADDING", (0,0), (-1,-1), 5),
        ("BOTTOMPADDING", (0,0), (-1,-1), 5),
    ]))
    scope_assessment = content.get("technical_scope_assessment") or {}
    scope_rows = [[Paragraph(escape("检测记录"), body_style), Paragraph(escape("类别"), body_style), Paragraph(escape("能力范围匹配"), body_style), Paragraph(escape("匹配范围"), body_style)]]
    for assessment in scope_assessment.get("observations", []):
        names = ", ".join(
            f'{item.get("scope_code", "")} / R{item.get("revision", "")}'
            for item in assessment.get("matched_scopes", [])
        ) or "未匹配有效内部能力范围"
        scope_rows.append([
            Paragraph(escape(str(assessment.get("record_id", ""))), body_style),
            Paragraph(escape(str(assessment.get("test_stage", ""))), body_style),
            Paragraph(escape("需重新核查" if assessment.get("reassessment_required") else ("已匹配" if assessment.get("covered") else "未匹配")), body_style),
            Paragraph(escape(names), body_style),
        ])
    scope_table = Table(scope_rows, colWidths=[25*mm, 30*mm, 35*mm, 105*mm], repeatRows=1)
    scope_table.setStyle(TableStyle([
        ("GRID", (0,0), (-1,-1), 0.35, colors.grey),
        ("BACKGROUND", (0,0), (-1,0), colors.whitesmoke),
        ("FONTNAME", (0,0), (-1,-1), "STSong-Light"),
        ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
    ]))
    scope_disclaimer = Paragraph(escape("内部能力范围匹配核查，不构成 CNAS 或其他认可资格声明；未匹配不等于禁止开展非认可检测。"), body_style)
    content_flow = [
        Paragraph(escape(str(template_title)), title_style),
        Spacer(1, 2*mm),
    ]
    subtitle = template_config.get("subtitle")
    if isinstance(subtitle, str) and subtitle.strip():
        content_flow.extend([Paragraph(escape(subtitle.strip()), body_style), Spacer(1, 3*mm)])
    if presentation.get("include_accreditation_mark_placeholder") is True:
        placeholder = Table([[
            Paragraph(
                escape("认可标识占位（仅为空白占位框，不展示真实标识，不构成认可声明）"),
                body_style,
            )
        ]], colWidths=[95*mm])
        placeholder.setStyle(TableStyle([
            ("BOX", (0,0), (-1,-1), 0.8, colors.grey),
            ("ALIGN", (0,0), (-1,-1), "CENTER"),
            ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
            ("LEFTPADDING", (0,0), (-1,-1), 8),
            ("RIGHTPADDING", (0,0), (-1,-1), 8),
            ("TOPPADDING", (0,0), (-1,-1), 8),
            ("BOTTOMPADDING", (0,0), (-1,-1), 8),
        ]))
        content_flow.extend([placeholder, Spacer(1, 3*mm)])
    content_flow.extend([info_table, Spacer(1, 3*mm)])
    if template_config.get("show_scope_assessment", True):
        content_flow.extend([
            Paragraph("检测能力范围核查（内部参考）", heading_style),
            scope_table, Spacer(1, 1*mm), scope_disclaimer, Spacer(1, 4*mm),
        ])
    content_flow.extend([
        Paragraph("检测结果明细", heading_style), Spacer(1, 2*mm),
    ])
    show_import_traceability = template_config.get("show_import_traceability", True)
    headers = ["单颗编号", "参数", "实测值", "原始读数", "单位", "下限", "上限", "判定", "方法版本", "设备", "测试条件", "测量时间", "时间依据", "测试系统判定"]
    if show_import_traceability:
        headers.extend(["导入批次", "源文件行"])
    rows = [[Paragraph(escape(h), body_style) for h in headers]]
    for row in content.get("observations", []):
        values = [
            row.get("unit_identifier", ""), row.get("parameter_code", ""),
            row.get("measured_value", ""), ", ".join(str(value) for value in (row.get("raw_readings") or [])) or "—", row.get("unit", ""),
            row.get("lower_limit", "—"), row.get("upper_limit", "—"),
            str(row.get("verdict", "")).upper(), row.get("method_version", ""),
            row.get("equipment_code") or row.get("equipment_id", ""),
            json.dumps(row.get("test_conditions") or {}, ensure_ascii=False, sort_keys=True),
            row.get("measured_at", ""),
            {"source_export": "测试系统导出时间", "import_time_fallback": "导入时间（源时间缺失）", "manual_entry": "人工录入时间"}.get(row.get("measurement_time_basis"), ""),
            (row.get("source_verdict") or "—").upper(),
        ]
        if show_import_traceability:
            values.extend([row.get("import_batch_id") or "—", row.get("source_file_row") or "—"])
        rows.append([Paragraph(escape(str(value if value is not None else "—")), body_style) for value in values])
    result_table = Table(rows, repeatRows=1, colWidths=[18*mm, 12*mm, 13*mm, 20*mm, 8*mm, 10*mm, 10*mm, 9*mm, 14*mm, 14*mm, 26*mm, 22*mm, 16*mm, 17*mm, 12*mm, 12*mm])
    result_table.setStyle(TableStyle([
        ("FONTNAME", (0,0), (-1,-1), "STSong-Light"), ("BACKGROUND", (0,0), (-1,0), colors.lightgrey),
        ("GRID", (0,0), (-1,-1), 0.35, colors.grey), ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
        ("LEFTPADDING", (0,0), (-1,-1), 4), ("RIGHTPADDING", (0,0), (-1,-1), 4),
        ("TOPPADDING", (0,0), (-1,-1), 4), ("BOTTOMPADDING", (0,0), (-1,-1), 4),
    ]))
    content_flow.extend([result_table])
    provenance_data_rows = _report_pdf_import_provenance_rows(content)
    if provenance_data_rows:
        content_flow.extend([
            Spacer(1, 4*mm),
            Paragraph("测试系统原始文件追溯明细（完整 SHA-256）", heading_style),
        ])
        provenance_rows = [[Paragraph(escape(value), body_style) for value in [
            "测试记录 ID", "导入批次", "原始文件名", "原始文件 SHA-256", "映射模板版本",
        ]]]
        provenance_rows.extend([
            [Paragraph(escape(value), body_style) for value in row]
            for row in provenance_data_rows
        ])
        provenance_table = Table(
            provenance_rows, repeatRows=1, colWidths=[22*mm, 22*mm, 48*mm, 115*mm, 54*mm],
        )
        provenance_table.setStyle(TableStyle([
            ("FONTNAME", (0,0), (-1,-1), "STSong-Light"),
            ("BACKGROUND", (0,0), (-1,0), colors.whitesmoke),
            ("GRID", (0,0), (-1,-1), 0.35, colors.grey),
            ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
            ("LEFTPADDING", (0,0), (-1,-1), 4),
            ("RIGHTPADDING", (0,0), (-1,-1), 4),
            ("TOPPADDING", (0,0), (-1,-1), 4),
            ("BOTTOMPADDING", (0,0), (-1,-1), 4),
        ]))
        content_flow.append(provenance_table)
    calibration_warnings = [
        row for row in content.get("observations", [])
        if (row.get("equipment_calibration") or {}).get("status") != "pass"
    ]
    if calibration_warnings:
        content_flow.extend([
            Spacer(1, 4*mm), Paragraph("设备校准时点核查提示（不自动改变检测判定）", heading_style),
        ])
        for row in calibration_warnings:
            evidence = row.get("equipment_calibration") or {}
            reason_labels = {
                "measurement_time_missing": "缺少测量时间",
                "measurement_time_invalid": "测量时间格式无效",
                "no_calibration_before_measurement": "测量时间之前无校准证书记录",
                "calibration_validity_missing_or_invalid": "校准证书有效期缺失或无效",
                "latest_calibration_not_pass": "测量时点最近一次校准结果不是合格",
                "calibration_expired_at_measurement": "测量时点最近一次校准已过有效期",
                "equipment_not_linked": "检测记录未关联设备",
            }
            reason = reason_labels.get(evidence.get("reason"), "校准证据需人工核对")
            content_flow.append(Paragraph(
                escape(f"测试记录 #{row.get('record_id')} / 设备 {row.get('equipment_code') or row.get('equipment_id') or '—'}：{reason}"),
                body_style,
            ))
    data_quality_rows = [
        (row.get("record_id"), warning)
        for row in content.get("observations", [])
        for warning in row.get("data_quality_warnings", [])
    ]
    if data_quality_rows:
        content_flow.extend([
            Spacer(1, 4*mm), Paragraph("数据质量核对提示（不自动改变检测判定）", heading_style),
        ])
        for record_id, warning in data_quality_rows:
            content_flow.append(Paragraph(
                escape(f"测试记录 #{record_id}：{warning}"), body_style,
            ))
    retest_rows = [row for row in content.get("observations", []) if row.get("retest_link")]
    if retest_rows:
        content_flow.extend([Spacer(1, 4*mm), Paragraph("首次失败与复测关联记录", heading_style)])
        history_rows = [[Paragraph(escape(value), body_style) for value in [
            "复测记录 ID", "首次失败记录 ID", "复测原因", "首次测量值",
            "首次方法版本", "设备 ID", "首次结果", "复测结果", "复测时间",
        ]]]
        for row in retest_rows:
            link = row["retest_link"]
            original_value = link.get("original_measured_value")
            original_unit = link.get("original_unit") or ""
            history_rows.append([Paragraph(escape(str(value or "—")), body_style) for value in [
                row.get("record_id", ""), link.get("original_test_record_id", ""),
                link.get("reason", ""),
                f"{original_value} {original_unit}".strip() if original_value is not None else "—",
                link.get("original_method_version", ""),
                link.get("original_equipment_id", ""),
                str(link.get("original_verdict", "fail")).upper(),
                str(row.get("verdict", "")).upper(),
                _retest_report_time_label(link),
            ]])
        history_table = Table(history_rows, repeatRows=1, colWidths=[
            22*mm, 24*mm, 60*mm, 20*mm, 18*mm, 16*mm, 16*mm, 16*mm, 30*mm,
        ])
        history_table.setStyle(TableStyle([
            ("FONTNAME", (0,0), (-1,-1), "STSong-Light"),
            ("BACKGROUND", (0,0), (-1,0), colors.lightgrey),
            ("GRID", (0,0), (-1,-1), 0.35, colors.grey),
            ("VALIGN", (0,0), (-1,-1), "MIDDLE"),
        ]))
        content_flow.append(history_table)
    quality_checklist = content.get("quality_checklist") or {}
    quality_checks = quality_checklist.get("checks") or []
    if quality_checks and template_config.get("show_quality_checklist", True):
        content_flow.extend([Spacer(1, 5*mm), Paragraph("报告质量自动核查清单", heading_style)])
        summary = quality_checklist.get("counts") or {}
        content_flow.append(Paragraph(
            escape("核查汇总：通过 {pass_count} 项；需关注 {warning_count} 项；不适用 {na_count} 项。状态：{status}".format(
                pass_count=summary.get("pass", 0), warning_count=summary.get("warning", 0),
                na_count=summary.get("not_applicable", 0),
                status=quality_checklist.get("overall_status", "not_available"),
            )), body_style,
        ))
        checklist_rows = [[Paragraph(escape(value), body_style) for value in ["核查项目", "状态", "核查说明", "关联记录"]]]
        status_labels = {"pass": "通过", "warning": "需关注", "not_applicable": "不适用"}
        for check in quality_checks:
            checklist_rows.append([
                Paragraph(escape(str(check.get("code", ""))), body_style),
                Paragraph(escape(status_labels.get(check.get("status"), str(check.get("status", "")))), body_style),
                Paragraph(escape(str(check.get("message", ""))), body_style),
                Paragraph(escape(", ".join(str(value) for value in check.get("source_record_ids", []))), body_style),
            ])
        checklist_table = Table(checklist_rows, repeatRows=1, colWidths=[38*mm, 18*mm, 105*mm, 35*mm])
        checklist_table.setStyle(TableStyle([
            ("FONTNAME", (0,0), (-1,-1), "STSong-Light"),
            ("BACKGROUND", (0,0), (-1,0), colors.lightgrey),
            ("GRID", (0,0), (-1,-1), 0.35, colors.grey),
            ("VALIGN", (0,0), (-1,-1), "TOP"),
            ("LEFTPADDING", (0,0), (-1,-1), 4),
            ("RIGHTPADDING", (0,0), (-1,-1), 4),
            ("TOPPADDING", (0,0), (-1,-1), 4),
            ("BOTTOMPADDING", (0,0), (-1,-1), 4),
        ]))
        content_flow.extend([checklist_table, Spacer(1, 2*mm)])
        content_flow.append(Paragraph(escape(str(quality_checklist.get("disclaimer", ""))), body_style))
    content_flow.extend([Spacer(1, 5*mm), Paragraph(escape(str(content.get("disclaimer", ""))), body_style)])
    footer_text = template_config.get("footer_text")
    if isinstance(footer_text, str) and footer_text.strip():
        content_flow.extend([Spacer(1, 2*mm), Paragraph(escape(footer_text.strip()), body_style)])
    correction_history = content.get("correction_history") or []
    if correction_history:
        content_flow.extend([Spacer(1, 5*mm), Paragraph("报告更正与版本追溯", heading_style)])
        correction_rows = [[Paragraph(escape(value), body_style) for value in [
            "更正申请", "客户异议", "原始记录", "原值 → 更正值", "更正依据 / 证据", "独立审核人 / 时间"
        ]]]
        for correction in correction_history:
            correction_rows.append([Paragraph(escape(str(value if value is not None else "—")), body_style) for value in [
                correction.get("correction_request_id", ""),
                correction.get("complaint_id", ""),
                correction.get("test_record_id", ""),
                f'{correction.get("original_measured_value", "—")} → {correction.get("corrected_measured_value", "—")}',
                f'{correction.get("reason", "")} / {correction.get("evidence_reference", "")}',
                f'{correction.get("reviewed_by", "—")} / {correction.get("reviewed_at", "—")}',
            ]])
        correction_table = Table(correction_rows, repeatRows=1, colWidths=[23*mm, 20*mm, 20*mm, 28*mm, 90*mm, 55*mm])
        correction_table.setStyle(TableStyle([
            ("FONTNAME", (0,0), (-1,-1), "STSong-Light"),
            ("BACKGROUND", (0,0), (-1,0), colors.lightgrey),
            ("GRID", (0,0), (-1,-1), 0.35, colors.grey),
            ("VALIGN", (0,0), (-1,-1), "TOP"),
            ("LEFTPADDING", (0,0), (-1,-1), 4),
            ("RIGHTPADDING", (0,0), (-1,-1), 4),
            ("TOPPADDING", (0,0), (-1,-1), 4),
            ("BOTTOMPADDING", (0,0), (-1,-1), 4),
        ]))
        content_flow.append(correction_table)
    doc.build(content_flow)
    return buffer.getvalue()


def _report_observation_record_ids(report_content: dict | None) -> set[int]:
    """Extract genuine integer record IDs without treating JSON booleans as IDs."""
    return {
        item.get("record_id")
        for item in (report_content or {}).get("observations", [])
        if isinstance(item, dict)
        and isinstance(item.get("record_id"), int)
        and not isinstance(item.get("record_id"), bool)
    }


async def _assert_report_not_restricted(db: AsyncSession, report_id: int, report_content: dict | None = None) -> None:
    observation_ids = _report_observation_record_ids(report_content)
    if observation_ids:
        assessments = list((await db.scalars(
            select(EquipmentCalibrationImpactAssessment)
            .where(EquipmentCalibrationImpactAssessment.status.in_(["pending", "reviewed"]))
            .order_by(EquipmentCalibrationImpactAssessment.id)
        )).all())
        _validate_report_calibration_candidate_scope(
            observation_record_ids=observation_ids,
            assessments=assessments,
        )
    now = datetime.now(timezone.utc)
    active = await db.scalar(select(EquipmentCalibrationReportRestriction.id).where(
        EquipmentCalibrationReportRestriction.report_id == report_id,
        or_(
            EquipmentCalibrationReportRestriction.status == "pending",
            and_(
                EquipmentCalibrationReportRestriction.status == "active",
                EquipmentCalibrationReportRestriction.effective_at <= now,
                or_(
                    EquipmentCalibrationReportRestriction.expires_at.is_(None),
                    EquipmentCalibrationReportRestriction.expires_at > now,
                ),
            ),
        ),
    ).limit(1))
    if active is not None:
        raise HTTPException(423, "This report has a pending or active use restriction; PDF export and customer delivery are blocked")


@router.get("/{report_id}/pdf")
async def export_approved_report_pdf(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    # Lock correction records before the report row, matching correction review's
    # correction -> complaint -> report lock order.
    await _assert_no_unapplied_approved_correction(db, report_id)
    candidate = await db.get(LaboratoryOptocouplerReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    await _validate_report_calibration_quality_gate(db, report_id, candidate.content or {})
    item = await db.scalar(select(LaboratoryOptocouplerReport).where(
        LaboratoryOptocouplerReport.id == report_id
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    check_report_pdf_export(status=item.status)
    await _assert_no_pending_report_revision(db, item.id)
    snapshot_digest = _verify_report_snapshot(item)
    await _assert_report_not_restricted(db, item.id, item.content or {})
    latest_delivery = await db.scalar(select(LaboratoryOptocouplerReportDelivery).where(
        LaboratoryOptocouplerReportDelivery.report_id == item.id
    ).order_by(LaboratoryOptocouplerReportDelivery.delivered_at.desc(),
               LaboratoryOptocouplerReportDelivery.id.desc()).limit(1))
    artifact = await _verified_delivery_artifact(db, latest_delivery, item) if latest_delivery else None
    pdf = artifact.pdf_content if artifact is not None else build_report_pdf(item)
    pdf_digest = hashlib.sha256(pdf).hexdigest()
    await write_audit(db, actor_user_id=_.id, action="laboratory.optocoupler_report.pdf.export", entity_type="laboratory_optocoupler_report", entity_id=str(item.id), details={"report_code": item.report_code, "version": item.version, "snapshot_sha256": snapshot_digest, "pdf_sha256": pdf_digest, "delivery_artifact_id": artifact.id if artifact else None})
    await db.commit()
    return Response(
        content=pdf, media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{item.report_code}-v{item.version}.pdf"'},
    )

async def _ensure_no_open_report_sample_disposition(db: AsyncSession, sample_id: int) -> None:
    """Block report preparation while a whole-sample return/destruction is pending or approved."""
    disposition_id = await db.scalar(select(SampleDisposition.id).where(
        SampleDisposition.sample_id == sample_id,
        SampleDisposition.aliquot_id.is_(None),
        SampleDisposition.status.in_(["requested", "approved"]),
    ).limit(1))
    if disposition_id is not None:
        raise HTTPException(409, "样品存在待处理或已批准的退还/销毁申请，不能准备客户检测报告")


def _validate_report_sample_receipt(sample) -> None:
    """Do not issue a customer report for a sample that was never accepted at receipt."""
    if sample.receipt_status != "accepted":
        raise HTTPException(409, "A sample with an unaccepted or pending receipt disposition cannot enter report preparation")



def _method_change_application_event_matches(*, assessment, event) -> bool:
    if assessment is None or event is None or event.assessment_id != assessment.id:
        return False
    details = event.details if isinstance(event.details, dict) else {}
    return (
        event.event_type == "impact_assessment_applied"
        and details.get("method_document_id") == assessment.method_document_id
        and details.get("from_version") == assessment.from_version
        and details.get("to_version") == assessment.to_version
        and details.get("disposition") == assessment.proposed_disposition
        and details.get("applied_by") == event.actor_id
        and isinstance(details.get("applied_at"), str)
        and bool(details.get("applied_at").strip())
    )


def _validate_report_method_change(*, record_method_version: str, current_method_version: str,
                                   assessment_status: str | None, disposition: str | None,
                                   assessment_created_by: int | None = None,
                                   assessment_reviewed_by: int | None = None,
                                   assessment_reviewed_at: datetime | None = None,
                                   assessment_review_conclusion: str | None = None,
                                   assessment_application_recorded: bool = False) -> None:
    """A report may rely on an older method revision only after a complete independent no-impact review."""
    if record_method_version == current_method_version:
        return
    if assessment_status != "approved" or disposition != "no_impact":
        raise HTTPException(
            409,
            "Report preparation or approval is blocked because a referenced method revision was superseded without an approved no-impact assessment",
        )
    if (assessment_created_by is None or assessment_reviewed_by is None
            or assessment_reviewed_by == assessment_created_by
            or assessment_reviewed_at is None
            or not isinstance(assessment_review_conclusion, str)
            or not assessment_review_conclusion.strip()):
        raise HTTPException(
            409,
            "The method no-impact assessment is missing independent reviewer, review time, or review conclusion evidence",
        )
    if not assessment_application_recorded:
        raise HTTPException(
            409,
            "The approved method no-impact assessment has not been formally applied; report approval and delivery remain blocked",
        )

async def _validate_report_current_method_impacts(db: AsyncSession, content: dict[str, Any]) -> None:
    """Recheck method lineage while acquiring all mutable locks in deterministic order."""
    observations = (content or {}).get("observations")
    if not isinstance(observations, list) or not observations:
        raise HTTPException(409, "The report has no valid method provenance observations")

    method_versions: set[tuple[int, str]] = set()
    document_ids: set[int] = set()
    for observation in observations:
        if not isinstance(observation, dict):
            raise HTTPException(409, "The report contains malformed method provenance")
        document_id = observation.get("method_document_id")
        record_version = observation.get("method_version")
        if (isinstance(document_id, bool) or not isinstance(document_id, int)
                or not isinstance(record_version, str)):
            raise HTTPException(409, "The report is missing controlled method revision provenance")
        document_ids.add(document_id)
        method_versions.add((document_id, record_version))

    # Reports can contain observations in arbitrary order. Lock each distinct
    # controlled method by primary key first, then each applicable impact assessment
    # by (method_document_id, assessment_id), avoiding order-dependent deadlocks
    # when concurrent reports reference the same methods in opposite sequences.
    methods = list((await db.scalars(
        select(ControlledDocument)
        .where(ControlledDocument.id.in_(sorted(document_ids)))
        .order_by(ControlledDocument.id)
        .with_for_update()
    )).all())
    methods_by_id = {method.id: method for method in methods}
    for document_id in sorted(document_ids):
        method = methods_by_id.get(document_id)
        if method is None or method.status != "active":
            raise HTTPException(409, "A report method is no longer active")

    assessment_pairs = sorted(
        (document_id, version)
        for document_id, version in method_versions
        if methods_by_id[document_id].current_version != version
    )
    assessments_by_pair = {}
    assessments = []
    if assessment_pairs:
        pair_filters = [
            (MethodChangeImpactAssessment.method_document_id == document_id)
            & (MethodChangeImpactAssessment.from_version == version)
            & (MethodChangeImpactAssessment.to_version == methods_by_id[document_id].current_version)
            for document_id, version in assessment_pairs
        ]
        assessments = list((await db.scalars(
            select(MethodChangeImpactAssessment)
            .where(or_(*pair_filters))
            .order_by(MethodChangeImpactAssessment.method_document_id, MethodChangeImpactAssessment.id)
            .with_for_update()
        )).all())
        assessments_by_pair = {
            (item.method_document_id, item.from_version): item for item in assessments
        }

    applied_events_by_assessment = {}
    assessment_ids = sorted({item.id for item in assessments})
    if assessment_ids:
        applied_events = list((await db.scalars(
            select(MethodChangeImpactEvent)
            .where(
                MethodChangeImpactEvent.assessment_id.in_(assessment_ids),
                MethodChangeImpactEvent.event_type == "impact_assessment_applied",
            )
            .order_by(MethodChangeImpactEvent.assessment_id, MethodChangeImpactEvent.id)
        )).all())
        for event in applied_events:
            assessment = next((item for item in assessments if item.id == event.assessment_id), None)
            if _method_change_application_event_matches(assessment=assessment, event=event):
                applied_events_by_assessment[event.assessment_id] = event

    for document_id, record_version in sorted(method_versions):
        method = methods_by_id[document_id]
        change_assessment = assessments_by_pair.get((document_id, record_version))
        _validate_report_method_change(
            record_method_version=record_version,
            current_method_version=method.current_version,
            assessment_status=change_assessment.status if change_assessment is not None else None,
            disposition=change_assessment.proposed_disposition if change_assessment is not None else None,
            assessment_created_by=change_assessment.created_by if change_assessment is not None else None,
            assessment_reviewed_by=change_assessment.reviewed_by if change_assessment is not None else None,
            assessment_reviewed_at=change_assessment.reviewed_at if change_assessment is not None else None,
            assessment_review_conclusion=change_assessment.review_conclusion if change_assessment is not None else None,
            assessment_application_recorded=(
                change_assessment is not None
                and change_assessment.id in applied_events_by_assessment
            ),
        )


def _validate_report_record_provenance(*, record, sample_id: int, product_id: int, method, method_version_record, equipment, import_batch) -> None:
    """Reject report observations whose source links are absent or inconsistent."""
    if record.sample_id != sample_id or record.product_id != product_id:
        raise HTTPException(409, f"Test record #{record.id} does not belong to the report sample and product")
    if method is None or equipment is None or method_version_record is None:
        raise HTTPException(409, f"Test record #{record.id} is missing its controlled method, approved method version or equipment reference")
    if (method_version_record.document_id != method.id
            or method_version_record.version != record.method_version
            or method_version_record.status != "approved"
            or method_version_record.approved_by is None
            or method_version_record.approved_at is None):
        raise HTTPException(409, f"Test record #{record.id} does not reference an independently approved controlled method version")
    if not record.method_version or not record.specification_revision:
        raise HTTPException(409, f"Test record #{record.id} is missing its method or specification revision")

    if import_batch is None:
        if (record.import_batch_id is not None
                or record.measurement_time_basis != "manual_entry"
                or record.source_file_row is not None):
            raise HTTPException(409, f"Test record #{record.id} has incomplete or inconsistent source-file provenance")
        return

    if import_batch.status != "committed" or import_batch.committed_by is None or import_batch.committed_at is None:
        raise HTTPException(409, f"Import batch #{import_batch.id} has no complete committed-state evidence")
    expected = (
        ("sample", import_batch.sample_id, sample_id),
        ("product", import_batch.product_id, product_id),
        ("equipment", import_batch.equipment_id, record.equipment_id),
        ("method document", import_batch.method_document_id, record.method_document_id),
        ("method version", import_batch.method_version, record.method_version),
        ("specification revision", import_batch.specification_revision, record.specification_revision),
    )
    for label, batch_value, record_value in expected:
        if batch_value != record_value:
            raise HTTPException(409, f"Import batch #{import_batch.id} {label} does not match test record #{record.id}")
    if record.import_batch_id != import_batch.id or not isinstance(record.source_file_row, int) or record.source_file_row < 2:
        raise HTTPException(409, f"Test record #{record.id} has no valid source-file row reference")
    raw_file = import_batch.raw_file_data
    digest = hashlib.sha256(raw_file or b"").hexdigest()
    if not import_batch.sha256 or digest != import_batch.sha256:
        raise HTTPException(409, f"Import batch #{import_batch.id} source-file integrity verification failed")
    if record.measurement_time_basis not in {"source_export", "import_time_fallback"}:
        raise HTTPException(409, f"Test record #{record.id} has an invalid imported measurement-time basis")
    source_row = next(
        (item for item in (import_batch.parsed_rows or [])
         if isinstance(item, dict) and item.get("source_row") == record.source_file_row),
        None,
    )
    if source_row is None or not source_row.get("valid"):
        raise HTTPException(409, f"Test record #{record.id} cannot be matched to a valid parsed source-file row")
    expected_row_values = (
        ("unit identifier", source_row.get("unit_identifier"), record.unit_identifier),
        ("parameter", source_row.get("parameter_code"), record.parameter_code),
        ("measured value", source_row.get("measured_value"), record.measured_value),
        ("unit", source_row.get("unit"), record.unit),
        ("raw readings", source_row.get("raw_readings") or [], record.raw_readings or []),
        ("test conditions", source_row.get("test_conditions") or {}, record.test_conditions or {}),
        ("source verdict", source_row.get("source_verdict"), record.source_verdict),
        ("measurement time basis", source_row.get("measurement_time_basis"), record.measurement_time_basis),
    )
    for label, source_value, record_value in expected_row_values:
        if source_value != record_value:
            raise HTTPException(409, f"Test record #{record.id} {label} does not match its immutable import-batch row")
    source_measured_at = source_row.get("measured_at")
    if record.measurement_time_basis == "source_export":
        try:
            parsed_source_time = datetime.fromisoformat(source_measured_at)
        except (TypeError, ValueError) as exc:
            raise HTTPException(409, f"Test record #{record.id} has no valid source-export measurement timestamp") from exc
        record_time = record.measured_at
        if record_time is None:
            raise HTTPException(409, f"Test record #{record.id} is missing its recorded measurement timestamp")
        if record_time.tzinfo is None or record_time.utcoffset() is None:
            record_time = record_time.replace(tzinfo=timezone.utc)
        if parsed_source_time.astimezone(timezone.utc) != record_time.astimezone(timezone.utc):
            raise HTTPException(409, f"Test record #{record.id} measurement timestamp does not match its immutable source-file row")
    elif source_measured_at is not None:
        raise HTTPException(409, f"Test record #{record.id} source timestamp basis is inconsistent with its import row")
    else:
        # Rows without an exported timestamp use the exact commit instant as their
        # recorded time; do not allow that fallback timestamp to drift independently.
        record_time = record.measured_at
        batch_time = import_batch.committed_at
        if record_time is None or batch_time is None:
            raise HTTPException(409, f"Test record #{record.id} is missing its import-time fallback timestamp")
        if record_time.tzinfo is None or record_time.utcoffset() is None:
            record_time = record_time.replace(tzinfo=timezone.utc)
        if batch_time.tzinfo is None or batch_time.utcoffset() is None:
            batch_time = batch_time.replace(tzinfo=timezone.utc)
        if record_time.astimezone(timezone.utc) != batch_time.astimezone(timezone.utc):
            raise HTTPException(409, f"Test record #{record.id} import-time fallback does not match its committed import batch")



def _verify_report_import_batch_integrity(batch) -> None:
    """Re-parse the retained source export before relying on it in an issued report."""
    # Keep this import local: the import API and report API are both route modules.
    from app.api.laboratory_opto_imports import _verify_import_batch_integrity

    _verify_import_batch_integrity(batch)


def _validate_report_live_source_links(*, report, records: list[Any], batches: list[Any]) -> None:
    """Recheck live source records and retained import files immediately before review/approval."""
    content = report.content or {}
    observations = content.get("observations")
    if not isinstance(observations, list) or not observations:
        raise HTTPException(409, "The report has no verifiable source observations")
    record_map = {row.id: row for row in records}
    batch_map = {row.id: row for row in batches}
    record_ids = [row.get("record_id") for row in observations if isinstance(row, dict)]
    if len(record_ids) != len(observations) or any(
        isinstance(value, bool) or not isinstance(value, int) for value in record_ids
    ) or len(record_ids) != len(set(record_ids)):
        raise HTTPException(409, "The report source observation identifiers are malformed or duplicated")
    if set(record_ids) != set(record_map):
        raise HTTPException(409, "The live test-record set no longer matches the report snapshot")
    verified_batch_ids: set[int] = set()
    for observation in observations:
        record_id = observation["record_id"]
        record = record_map[record_id]
        if (record.sample_id != report.sample_id or record.product_id != report.product_id
                or observation.get("import_batch_id") != record.import_batch_id
                or observation.get("source_file_row") != record.source_file_row):
            raise HTTPException(409, f"Test record #{record_id} no longer matches its report source link")
        for field in (
            "unit_identifier", "parameter_code", "test_stage", "raw_readings",
            "unit", "lower_limit", "upper_limit", "test_conditions", "equipment_id",
            "method_document_id", "method_version", "specification_revision",
            "measurement_time_basis", "source_verdict", "task_id", "source_file_row",
        ):
            snapshot_value = observation.get(field)
            live_value = getattr(record, field, None)
            if field == "raw_readings":
                snapshot_value = snapshot_value or []
                live_value = live_value or []
            if field == "test_conditions":
                snapshot_value = snapshot_value or {}
                live_value = live_value or {}
            if snapshot_value != live_value:
                raise HTTPException(409, f"Test record #{record_id} {field} no longer matches the report snapshot")
        measured_at = getattr(record, "measured_at", None)
        live_measured_at = measured_at.isoformat() if measured_at else None
        if observation.get("measured_at") != live_measured_at:
            raise HTTPException(409, f"Test record #{record_id} measurement timestamp no longer matches the report snapshot")
        # An approved correction intentionally changes these two live fields; its
        # immutable correction evidence is retained in the report revision snapshot.
        if not isinstance(observation.get("correction"), dict):
            if (observation.get("measured_value") != record.measured_value
                    or observation.get("verdict") != record.verdict):
                raise HTTPException(409, f"Test record #{record_id} measurement no longer matches the report snapshot")
        batch_id = record.import_batch_id
        if batch_id is None:
            if (record.measurement_time_basis != "manual_entry" or record.source_file_row is not None
                    or observation.get("source_file_sha256") is not None):
                raise HTTPException(409, f"Manual test record #{record_id} has inconsistent source-file evidence")
            continue
        batch = batch_map.get(batch_id)
        if batch is None:
            raise HTTPException(409, f"Import batch #{batch_id} for test record #{record_id} is missing")
        if batch_id not in verified_batch_ids:
            _verify_report_import_batch_integrity(batch)
            verified_batch_ids.add(batch_id)
        if (batch.status != "committed" or batch.sample_id != report.sample_id
                or batch.product_id != report.product_id
                or observation.get("source_file_sha256") != batch.sha256
                or observation.get("source_filename") != batch.original_filename):
            raise HTTPException(409, f"Import batch #{batch_id} no longer matches the report's immutable source evidence")
        source_row = next((
            row for row in (batch.parsed_rows or [])
            if isinstance(row, dict) and row.get("source_row") == record.source_file_row
        ), None)
        if source_row is None or not source_row.get("valid"):
            raise HTTPException(409, f"Test record #{record_id} no longer maps to a valid retained source-file row")
        # A controlled correction changes the live/report value, not the retained
        # original export. Bind the retained row to the approved correction's original
        # value; the correction validator below separately binds the revised value.
        correction_evidence = observation.get("correction")
        if correction_evidence is not None:
            if (not isinstance(correction_evidence, dict)
                    or "original_measured_value" not in correction_evidence):
                raise HTTPException(409, f"Test record #{record_id} has incomplete retained correction evidence")
            expected_source_measured_value = correction_evidence.get("original_measured_value")
        else:
            expected_source_measured_value = record.measured_value
        source_row_values = (
            ("unit identifier", source_row.get("unit_identifier"), record.unit_identifier),
            ("parameter", source_row.get("parameter_code"), record.parameter_code),
            ("measured value", source_row.get("measured_value"), expected_source_measured_value),
            ("unit", source_row.get("unit"), record.unit),
            ("raw readings", source_row.get("raw_readings") or [], record.raw_readings or []),
            ("test conditions", source_row.get("test_conditions") or {}, record.test_conditions or {}),
            ("source verdict", source_row.get("source_verdict"), record.source_verdict),
            ("measurement time basis", source_row.get("measurement_time_basis"), record.measurement_time_basis),
        )
        for label, source_value, record_value in source_row_values:
            if source_value != record_value:
                raise HTTPException(409, f"Test record #{record_id} {label} no longer matches its retained source-file row")
        source_measured_at = source_row.get("measured_at")
        record_time = getattr(record, "measured_at", None)
        batch_time = getattr(batch, "committed_at", None)
        if record.measurement_time_basis == "source_export":
            try:
                parsed_source_time = datetime.fromisoformat(source_measured_at)
            except (TypeError, ValueError) as exc:
                raise HTTPException(409, f"Test record #{record_id} has an invalid retained source timestamp") from exc
            if parsed_source_time.tzinfo is None or parsed_source_time.utcoffset() is None:
                raise HTTPException(409, f"Test record #{record_id} retained source timestamp must include a timezone")
            if record_time is None:
                raise HTTPException(409, f"Test record #{record_id} has no recorded measurement timestamp")
            if record_time.tzinfo is None or record_time.utcoffset() is None:
                record_time = record_time.replace(tzinfo=timezone.utc)
            if parsed_source_time.astimezone(timezone.utc) != record_time.astimezone(timezone.utc):
                raise HTTPException(409, f"Test record #{record_id} timestamp no longer matches its retained source-file row")
        elif (record.measurement_time_basis != "import_time_fallback"
                or source_measured_at is not None or record_time is None or batch_time is None):
            raise HTTPException(409, f"Test record #{record_id} import-time fallback provenance is inconsistent")
        else:
            if record_time.tzinfo is None or record_time.utcoffset() is None:
                record_time = record_time.replace(tzinfo=timezone.utc)
            if batch_time.tzinfo is None or batch_time.utcoffset() is None:
                batch_time = batch_time.replace(tzinfo=timezone.utc)
            if record_time.astimezone(timezone.utc) != batch_time.astimezone(timezone.utc):
                raise HTTPException(409, f"Test record #{record_id} fallback timestamp no longer matches its committed import batch")


def _validate_report_retest_live_links(*, report, records: list[Any], retest_links: list[Any]) -> None:
    """Reconcile every live retest edge with the immutable report observation snapshot."""
    observations = (report.content or {}).get("observations")
    if not isinstance(observations, list) or any(not isinstance(row, dict) for row in observations):
        raise HTTPException(409, "The report retest observations are malformed")
    observation_map = {row.get("record_id"): row for row in observations}
    if (len(observation_map) != len(observations)
            or any(isinstance(key, bool) or not isinstance(key, int) for key in observation_map)):
        raise HTTPException(409, "The report retest source identifiers are invalid or duplicated")
    record_map = {row.id: row for row in records}
    if set(record_map) != set(observation_map):
        raise HTTPException(409, "The live retest records do not match the report source observations")
    links_by_retest = {}
    for link in retest_links:
        if link.retest_test_record_id in links_by_retest:
            raise HTTPException(409, "A retest source record has duplicate live retest relationships")
        if (link.original_test_record_id not in record_map
                or link.retest_test_record_id not in record_map):
            raise HTTPException(409, "A retest relationship crosses the report source-record boundary")
        links_by_retest[link.retest_test_record_id] = link
    for record_id, observation in observation_map.items():
        live_link = links_by_retest.get(record_id)
        snapshot = observation.get("retest_link")
        if live_link is None:
            if snapshot is not None:
                raise HTTPException(409, f"Retest relationship for source record #{record_id} is missing")
            continue
        if not isinstance(snapshot, dict):
            raise HTTPException(409, f"Retest relationship for source record #{record_id} was added after report preparation")
        original = record_map[live_link.original_test_record_id]
        retest = record_map[live_link.retest_test_record_id]
        _validate_report_retest_link(
            retest_record=retest, original_record=original, retest_link=live_link,
        )
        expected = _build_report_retest_snapshot(
            retest_record=retest, original_record=original, retest_link=live_link,
        )
        if snapshot != expected:
            raise HTTPException(409, f"Retest relationship or original failed observation for source record #{record_id} no longer matches the report snapshot")


def _validate_report_correction_snapshot_links(*, report, corrections: list[Any], predecessor=None) -> None:
    """Bind corrected report observations to the separately approved correction record."""
    observations = (report.content or {}).get("observations")
    if not isinstance(observations, list):
        raise HTTPException(409, "The corrected report observations are malformed")
    correction_map = {item.id: item for item in corrections}
    if correction_map:
        predecessor_id = (report.content or {}).get("predecessor_snapshot_report_id")
        predecessor_hash = (report.content or {}).get("predecessor_snapshot_sha256")
        if predecessor is None or predecessor.id != predecessor_id:
            raise HTTPException(409, "The corrected report predecessor snapshot is unavailable")
        actual_predecessor_hash = _verify_report_snapshot(predecessor)
        if not isinstance(predecessor_hash, str) or not hmac.compare_digest(predecessor_hash, actual_predecessor_hash):
            raise HTTPException(409, "The corrected report predecessor snapshot link failed integrity verification")
        if predecessor.status not in {"approved", "superseded", "recalled"}:
            raise HTTPException(409, "The corrected report predecessor is not a valid issued report")
        predecessor_rows = (predecessor.content or {}).get("observations")
        if not isinstance(predecessor_rows, list):
            raise HTTPException(409, "The predecessor report observations are malformed")
        predecessor_map = {
            row.get("record_id"): row for row in predecessor_rows
            if isinstance(row, dict) and isinstance(row.get("record_id"), int)
            and not isinstance(row.get("record_id"), bool)
        }
    else:
        predecessor_map = {}
    seen_ids: set[int] = set()
    for observation in observations:
        if not isinstance(observation, dict):
            raise HTTPException(409, "The corrected report observation is malformed")
        evidence = observation.get("correction")
        if evidence is None:
            continue
        if not isinstance(evidence, dict):
            raise HTTPException(409, "The report correction evidence is malformed")
        correction_id = evidence.get("correction_request_id")
        if isinstance(correction_id, bool) or not isinstance(correction_id, int) or correction_id in seen_ids:
            raise HTTPException(409, "The report correction request identifiers are invalid or duplicated")
        seen_ids.add(correction_id)
        correction = correction_map.get(correction_id)
        if correction is None or correction.status != "approved":
            raise HTTPException(409, f"Approved correction request #{correction_id} is missing or no longer approved")
        predecessor_id = (report.content or {}).get("predecessor_snapshot_report_id")
        if (correction.report_id != predecessor_id
                or correction.test_record_id != observation.get("record_id")
                or correction.complaint_id != evidence.get("complaint_id")):
            raise HTTPException(409, f"Correction request #{correction_id} no longer matches its report, complaint or source record")
        previous = correction.previous_values or {}
        corrected = correction.corrected_values or {}
        predecessor_observation = predecessor_map.get(observation.get("record_id"))
        if (predecessor_observation is None
                or previous.get("measured_value") != predecessor_observation.get("measured_value")
                or previous.get("verdict") != predecessor_observation.get("verdict")):
            raise HTTPException(409, f"Correction request #{correction_id} no longer matches the immutable predecessor observation")
        corrected_value = corrected.get("measured_value")
        original_value = previous.get("measured_value")
        if (evidence.get("original_measured_value") != original_value
                or evidence.get("corrected_measured_value") != corrected_value
                or observation.get("measured_value") != corrected_value
                or evidence.get("reason") != correction.reason
                or evidence.get("evidence_reference") != correction.evidence_reference
                or evidence.get("review_notes") != correction.review_notes
                or evidence.get("approved_by") != correction.reviewed_by
                or evidence.get("approved_at") != (correction.reviewed_at.isoformat() if correction.reviewed_at else None)):
            raise HTTPException(409, f"Correction request #{correction_id} no longer matches the immutable report correction evidence")
        if observation.get("verdict") != calculate_corrected_verdict(
            measured_value=corrected_value,
            lower_limit=observation.get("lower_limit"),
            upper_limit=observation.get("upper_limit"),
        ):
            raise HTTPException(409, f"Corrected verdict for source record #{observation.get('record_id')} no longer matches its approved correction")


def _validate_report_personnel_qualification_links(
    *, observations: list[Any], records: list[Any], audit_logs: list[Any],
) -> None:
    """Match frozen personnel evidence by record identity, never by query/list order."""
    record_map = {record.id: record for record in records}
    if len(record_map) != len(records):
        raise HTTPException(409, "The live report source records contain duplicate identifiers")
    audit_by_record = {}
    for entry in audit_logs:
        key = str(entry.entity_id)
        if key in audit_by_record:
            raise HTTPException(409, "A test record has duplicate immutable personnel audit evidence")
        audit_by_record[key] = entry
    for observation in observations:
        record_id = observation.get("record_id") if isinstance(observation, dict) else None
        if isinstance(record_id, bool) or not isinstance(record_id, int):
            raise HTTPException(409, "The report personnel evidence has an invalid source record identifier")
        record = record_map.get(record_id)
        if record is None:
            raise HTTPException(409, f"Report personnel evidence references missing test record #{record_id}")
        frozen = observation.get("personnel_qualification_snapshot")
        audit = audit_by_record.get(str(record_id))
        audited = (audit.details or {}).get("personnel_qualification_snapshot") if audit else None
        if not isinstance(frozen, dict) or frozen != audited or frozen.get("user_id") != record.recorded_by:
            raise HTTPException(409, f"Report personnel qualification evidence does not match immutable test record #{record_id}")


async def _validate_report_live_source_provenance(db: AsyncSession, report) -> None:
    """Load live source links and verify them before a report enters a controlled decision."""
    observations = (report.content or {}).get("observations")
    if not isinstance(observations, list) or not observations:
        raise HTTPException(409, "The report has no verifiable source observations")
    record_ids = [row.get("record_id") for row in observations if isinstance(row, dict)]
    if len(record_ids) != len(observations):
        raise HTTPException(409, "The report source observations are malformed")
    records = list((await db.scalars(
        select(LaboratoryOptocouplerTestRecord)
        .where(LaboratoryOptocouplerTestRecord.id.in_(record_ids))
        .order_by(LaboratoryOptocouplerTestRecord.id)
    )).all())
    batch_ids = sorted({row.import_batch_id for row in records if row.import_batch_id is not None})
    batches = list((await db.scalars(
        select(LaboratoryOptocouplerImportBatch)
        .where(LaboratoryOptocouplerImportBatch.id.in_(batch_ids))
        .order_by(LaboratoryOptocouplerImportBatch.id)
    )).all()) if batch_ids else []
    _validate_report_live_source_links(report=report, records=records, batches=batches)
    audit_logs = list(await db.scalars(
        select(AuditLog).where(
            AuditLog.entity_type == "laboratory_optocoupler_test_record",
            AuditLog.entity_id.in_([str(value) for value in record_ids]),
            AuditLog.action == "laboratory.optocoupler_test.record",
        )
    ))
    _validate_report_personnel_qualification_links(
        observations=observations, records=records, audit_logs=audit_logs,
    )
    retest_links = list((await db.scalars(
        select(LaboratoryOptocouplerRetest)
        .where(
            LaboratoryOptocouplerRetest.original_test_record_id.in_(record_ids)
            | LaboratoryOptocouplerRetest.retest_test_record_id.in_(record_ids)
        )
        .order_by(LaboratoryOptocouplerRetest.id)
    )).all())
    _validate_report_retest_live_links(
        report=report, records=records, retest_links=retest_links,
    )
    correction_ids = sorted({
        row["correction"]["correction_request_id"]
        for row in observations
        if isinstance(row, dict) and isinstance(row.get("correction"), dict)
        and isinstance(row["correction"].get("correction_request_id"), int)
        and not isinstance(row["correction"].get("correction_request_id"), bool)
    })
    if any(isinstance(row.get("correction"), dict) and (
        isinstance(row["correction"].get("correction_request_id"), bool)
        or not isinstance(row["correction"].get("correction_request_id"), int)
    ) for row in observations if isinstance(row, dict)):
        raise HTTPException(409, "The report correction request identifiers are malformed")
    corrections = list((await db.scalars(
        select(LaboratoryOptocouplerDataCorrection)
        .where(LaboratoryOptocouplerDataCorrection.id.in_(correction_ids))
        .order_by(LaboratoryOptocouplerDataCorrection.id)
    )).all()) if correction_ids else []
    predecessor = None
    if corrections:
        predecessor_id = (report.content or {}).get("predecessor_snapshot_report_id")
        if isinstance(predecessor_id, bool) or not isinstance(predecessor_id, int):
            raise HTTPException(409, "The corrected report predecessor identifier is malformed")
        predecessor = await db.get(LaboratoryOptocouplerReport, predecessor_id)
    _validate_report_correction_snapshot_links(
        report=report, corrections=corrections, predecessor=predecessor,
    )


def _retest_report_time_label(link: dict[str, Any]) -> str:
    """Prefer the actual measurement time; retain compatibility with older snapshots."""
    return str(link.get("measured_at") or link.get("created_at") or "")



def _validate_report_task_link(*, record, task, template, sample_id: int) -> dict[str, Any] | None:
    """Validate and snapshot the controlled task behind a result; legacy direct entries remain identifiable."""
    if record.task_id is None:
        return None
    if task is None or template is None:
        raise HTTPException(409, "The controlled task or its test template is missing from the report source")
    if task.id != record.task_id or task.sample_id != sample_id or task.sample_id != record.sample_id:
        raise HTTPException(409, "The result task does not belong to the report sample")
    if task.status != "completed" or task.completed_at is None or task.started_at is None:
        raise HTTPException(409, "A report cannot include task-linked results until the controlled task has a valid completed execution window")
    measured_at = record.measured_at
    if measured_at is None:
        raise HTTPException(409, "A task-linked result must retain its measurement timestamp")
    def _utc(value):
        return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)
    if _utc(measured_at) < _utc(task.started_at) or _utc(measured_at) > _utc(task.completed_at):
        raise HTTPException(409, "The result measurement timestamp must fall within the controlled task execution window")
    if task.external_provider_id is not None:
        raise HTTPException(409, "Outsourced tasks cannot be represented as internal laboratory task evidence")
    if task.equipment_id != record.equipment_id:
        raise HTTPException(409, "The result equipment does not match its controlled task")
    if task.assigned_to is not None and task.assigned_to != record.recorded_by:
        raise HTTPException(409, "The result operator does not match the controlled task assignee")
    if template.id != task.template_id or not template.is_active:
        raise HTTPException(409, "The task template is missing, mismatched or inactive")
    if template.method_document_id != record.method_document_id:
        raise HTTPException(409, "The result method does not match the controlled task template")
    if task.method_version != record.method_version or template.method_version != record.method_version:
        raise HTTPException(409, "The result method version does not match its controlled task")
    if template.test_type != record.test_stage:
        raise HTTPException(409, "The result test category does not match its controlled task template")
    return {
        "task_id": task.id,
        "task_code": task.task_code,
        "task_status": task.status,
        "task_started_at": task.started_at.isoformat() if task.started_at else None,
        "task_completed_at": task.completed_at.isoformat(),
        "task_assigned_to": task.assigned_to,
        "task_created_by": task.created_by,
        "task_template_id": template.id,
        "task_template_code": template.template_code,
        "task_test_type": template.test_type,
        "task_method_version": task.method_version,
    }



def _build_report_retest_snapshot(*, retest_record, original_record, retest_link) -> dict[str, Any] | None:
    """Freeze both sides of the retest edge into the report's immutable observation snapshot."""
    if retest_link is None:
        return None
    _validate_report_retest_link(
        retest_record=retest_record, original_record=original_record,
        retest_link=retest_link,
    )
    return {
        "original_test_record_id": original_record.id,
        "original_verdict": original_record.verdict,
        "original_measured_at": original_record.measured_at.isoformat(),
        "original_method_document_id": original_record.method_document_id,
        "original_method_version": original_record.method_version,
        "original_equipment_id": original_record.equipment_id,
        "original_specification_revision": original_record.specification_revision,
        "original_measured_value": original_record.measured_value,
        "original_unit": original_record.unit,
        "original_lower_limit": original_record.lower_limit,
        "original_upper_limit": original_record.upper_limit,
        "retest_test_record_id": retest_record.id,
        "reason": retest_link.reason,
        "initiated_by": retest_link.initiated_by,
        "created_at": retest_link.created_at.isoformat(),
        "measured_at": retest_record.measured_at.isoformat(),
    }

def _validate_report_retest_import_provenance(*, retest_link, import_batch) -> None:
    """Keep the report's retest edge consistent with its retained import-batch declaration."""
    if import_batch is None:
        return
    batch_original_id = import_batch.retest_of_record_id
    if retest_link is None:
        if batch_original_id is not None:
            raise HTTPException(409, "The import batch declares a retest target but the report observation has no retest relationship")
        return
    if batch_original_id != retest_link.original_test_record_id:
        raise HTTPException(409, "The retest relationship does not match the original record declared by its import batch")
    batch_reason = import_batch.retest_reason
    if not isinstance(batch_reason, str) or batch_reason.strip() != (retest_link.reason or "").strip():
        raise HTTPException(409, "The retest reason does not match the immutable import-batch declaration")


def _validate_report_retest_link(*, retest_record, original_record, retest_link) -> None:
    """Ensure a report's retest history points to the exact failed source observation."""
    if retest_link is None:
        return
    if original_record is None:
        raise HTTPException(409, "The original failed observation is missing from the report sample")
    if retest_link.original_test_record_id != original_record.id or retest_link.retest_test_record_id != retest_record.id:
        raise HTTPException(409, "The retest relationship does not match the report observation identifiers")
    if original_record.verdict != "fail":
        raise HTTPException(409, "A retest report link must reference an original failed observation")
    identity_fields = ("sample_id", "product_id", "unit_identifier", "parameter_code", "specification_revision")
    if any(getattr(original_record, field) != getattr(retest_record, field) for field in identity_fields):
        raise HTTPException(409, "The original and retest observations must retain the same sample, product, unit, parameter and specification")
    if not isinstance(retest_link.reason, str) or len(retest_link.reason.strip()) < 10:
        raise HTTPException(409, "The retest report link is missing its documented reason")
    original_time = original_record.measured_at
    retest_time = retest_record.measured_at
    if original_time is None or retest_time is None:
        raise HTTPException(409, "The original and retest observations must both have measurement timestamps")
    if original_time.tzinfo is None:
        original_time = original_time.replace(tzinfo=timezone.utc)
    if retest_time.tzinfo is None:
        retest_time = retest_time.replace(tzinfo=timezone.utc)
    if retest_time.astimezone(timezone.utc) < original_time.astimezone(timezone.utc):
        raise HTTPException(409, "The retest measurement timestamp cannot precede the original failed observation")


@router.get("/templates")
async def list_report_templates(
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    rows = list((await db.scalars(
        select(LaboratoryOptocouplerReportTemplate)
        .order_by(LaboratoryOptocouplerReportTemplate.template_code, LaboratoryOptocouplerReportTemplate.version.desc())
    )).all())
    return [{
        "id": row.id, "template_code": row.template_code, "version": row.version,
        "name": row.name, "status": row.status, "config": row.config,
        "include_accreditation_mark_placeholder": row.include_accreditation_mark_placeholder,
        "accreditation_mark_policy": "placeholder_only_no_claim" if row.include_accreditation_mark_placeholder else "disabled",
    } for row in rows]


@router.post("/templates", status_code=201)
async def create_report_template(
    payload: ReportTemplateCreate,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    latest_version = await db.scalar(select(func.max(LaboratoryOptocouplerReportTemplate.version)).where(
        LaboratoryOptocouplerReportTemplate.template_code == payload.template_code,
    )) or 0
    item = LaboratoryOptocouplerReportTemplate(
        template_code=payload.template_code,
        version=latest_version + 1,
        name=payload.name,
        status="draft",
        config=payload.config,
        include_accreditation_mark_placeholder=payload.include_accreditation_mark_placeholder,
        created_by=actor.id,
    )
    db.add(item)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Report template version changed concurrently; retry creation") from exc
    await db.refresh(item)
    return item


@router.post("/templates/{template_id}/activate")
async def activate_report_template(
    template_id: int,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(
        select(LaboratoryOptocouplerReportTemplate)
        .where(LaboratoryOptocouplerReportTemplate.id == template_id)
        .with_for_update()
    )
    if item is None:
        raise HTTPException(404, "Report template not found")
    if item.status != "draft":
        raise HTTPException(409, "Only a draft report template can be activated")
    if item.created_by == actor.id:
        raise HTTPException(403, "Report template activation must be independently approved by another user")
    active = await db.scalar(
        select(LaboratoryOptocouplerReportTemplate)
        .where(
            LaboratoryOptocouplerReportTemplate.template_code == item.template_code,
            LaboratoryOptocouplerReportTemplate.status == "active",
        )
        .with_for_update()
    )
    now = datetime.now(timezone.utc)
    if active is not None:
        active.status = "retired"
        active.retired_by = actor.id
        active.retired_at = now
        await db.flush()
    item.status = "active"
    item.activated_by = actor.id
    item.activated_at = now
    await db.commit()
    await db.refresh(item)
    return item


@router.post("", status_code=201)
async def create_report(
    payload: ReportCreate,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    sample = await db.scalar(select(Sample).where(
        Sample.id == payload.sample_id
    ).with_for_update())
    if sample is None:
        raise HTTPException(404, "Customer laboratory sample not found")
    _validate_report_sample_receipt(sample)
    await _ensure_no_open_report_sample_disposition(db, sample.id)
    contract = await db.scalar(select(Contract).where(
        Contract.id == sample.contract_id
    ).with_for_update())
    customer = await db.scalar(_locked_report_snapshot_source_query(Customer, sample.customer_id))
    if contract is None or customer is None or contract.customer_id != customer.id or contract.review_status != "accepted":
        raise HTTPException(409, "An accepted customer contract is required before report preparation")
    template_query = select(LaboratoryOptocouplerReportTemplate).where(
        LaboratoryOptocouplerReportTemplate.template_code == payload.template_code,
        LaboratoryOptocouplerReportTemplate.status == "active",
    )
    if payload.template_version is not None:
        template_query = template_query.where(LaboratoryOptocouplerReportTemplate.version == payload.template_version)
    report_template = await db.scalar(template_query.with_for_update())
    if report_template is None:
        raise HTTPException(409, "The requested report template version is not active")

    # The sample lock serializes manual and file-import result creation. Read the
    # current record set first so equipment can be locked before its test records,
    # matching the equipment calibration-impact workflow's equipment -> record order.
    candidate_records = list((await db.scalars(
        select(LaboratoryOptocouplerTestRecord)
        .where(LaboratoryOptocouplerTestRecord.sample_id == sample.id)
        .order_by(LaboratoryOptocouplerTestRecord.id)
    )).all())
    if not candidate_records:
        raise HTTPException(409, "At least one original test record is required before report preparation")
    product_ids = {row.product_id for row in candidate_records}
    revisions = {row.specification_revision for row in candidate_records}
    if len(product_ids) != 1 or len(revisions) != 1:
        raise HTTPException(409, "A report can only contain records for one product and one specification revision")
    product = await db.scalar(_locked_report_snapshot_source_query(ICProduct, next(iter(product_ids))))
    if product is None:
        raise HTTPException(409, "The product referenced by test records no longer exists")
    specification = await db.scalar(
        select(ICOptocouplerSpecification).where(
            ICOptocouplerSpecification.product_id == product.id,
            ICOptocouplerSpecification.specification_revision == next(iter(revisions)),
        ).with_for_update()
    )
    specification_snapshot = _build_report_specification_snapshot(specification)
    if specification.product_id != product.id or specification.specification_revision != next(iter(revisions)):
        raise HTTPException(409, "The approved specification does not match the report product and revision")
    equipment_ids = {row.equipment_id for row in candidate_records if row.equipment_id is not None}
    locked_equipments = list((await db.scalars(
        _locked_report_equipments_query(equipment_ids)
    )).all())
    equipments_by_id = {item.id: item for item in locked_equipments}
    calibration_rows = list((await db.scalars(
        select(EquipmentCalibration)
        .where(EquipmentCalibration.equipment_id.in_(sorted(equipment_ids)))
        .order_by(EquipmentCalibration.equipment_id, EquipmentCalibration.calibrated_at, EquipmentCalibration.id)
    )).all()) if equipment_ids else []
    # Reuse the equipment certificate verifier so a plausible DB digest cannot
    # stand in for the actual archived PDF bytes during report preparation.
    from app.api.equipment import _verify_calibration_certificate_file
    certificate_storage_root = Path(settings.attachment_storage_root).expanduser().resolve() / "equipment-calibration"
    calibration_ids = [row.id for row in calibration_rows]
    certificate_files = list((await db.scalars(
        select(EquipmentCalibrationCertificateFile)
        .where(EquipmentCalibrationCertificateFile.calibration_id.in_(calibration_ids))
        .order_by(EquipmentCalibrationCertificateFile.calibration_id, EquipmentCalibrationCertificateFile.id)
        .with_for_update()
    )).all()) if calibration_ids else []
    certificates_by_calibration = {row.calibration_id: row for row in certificate_files}
    calibrations_by_equipment: dict[int, list[dict[str, Any]]] = {}
    for calibration in calibration_rows:
        certificate = certificates_by_calibration.get(calibration.id)
        calibrations_by_equipment.setdefault(calibration.equipment_id, []).append({
            "id": calibration.id,
            "certificate_number": calibration.certificate_number,
            "calibrated_at": calibration.calibrated_at.isoformat() if calibration.calibrated_at else None,
            "valid_until": calibration.valid_until.isoformat() if calibration.valid_until else None,
            "result": calibration.result,
            "certificate_archive": ({
                "file_id": certificate.id,
                "file_name": certificate.file_name,
                "content_type": certificate.content_type,
                "size_bytes": certificate.size_bytes,
                "sha256": certificate.sha256,
                "uploaded_at": certificate.uploaded_at.isoformat() if certificate.uploaded_at else None,
                "integrity_verified": _verify_calibration_certificate_file(
                    item=certificate, storage_root=certificate_storage_root,
                ),
            } if certificate is not None else None),
        })
    records = list((await db.scalars(
        select(LaboratoryOptocouplerTestRecord)
        .where(LaboratoryOptocouplerTestRecord.sample_id == sample.id)
        .order_by(LaboratoryOptocouplerTestRecord.id)
        .with_for_update()
    )).all())
    if (
        {row.id for row in records} != {row.id for row in candidate_records}
        or {row.equipment_id for row in records} != equipment_ids
    ):
        raise HTTPException(409, "The sample's test records changed during report preparation; retry the operation")
    if await db.scalar(select(LaboratoryOptocouplerReport.id).where(
        LaboratoryOptocouplerReport.report_code == payload.report_code,
    )) is not None:
        raise HTTPException(409, "Report code already exists; use a new report code")

    active_scopes = list((await db.scalars(
        select(LaboratoryTechnicalScope)
        .where(LaboratoryTechnicalScope.status == "active")
        .order_by(LaboratoryTechnicalScope.scope_code, LaboratoryTechnicalScope.revision.desc())
        .with_for_update()
    )).all())
    scope_assessment = _build_report_scope_assessment(
        records=records, product_family=product.device_family, active_scopes=active_scopes,
    )
    # A sample can contain records measured with multiple methods. Lock the
    # complete method set by ID before per-record provenance/assessment reads.
    # This prevents two report preparations with opposite method sequences
    # from acquiring method locks in opposite orders.
    method_ids = {row.method_document_id for row in records if row.method_document_id is not None}
    locked_methods = list((await db.scalars(_locked_report_methods_query(method_ids))).all())
    methods_by_id = {method.id: method for method in locked_methods}
    observations = []
    verified_import_batch_ids: set[int] = set()
    records_by_id = {item.id: item for item in records}
    record_audits = list((await db.scalars(
        select(AuditLog).where(
            AuditLog.entity_type == "laboratory_optocoupler_test_record",
            AuditLog.entity_id.in_([str(item.id) for item in records]),
            AuditLog.action == "laboratory.optocoupler_test.record",
        ).order_by(AuditLog.id)
    )).all())
    qualification_by_record = {
        int(entry.entity_id): (entry.details or {}).get("personnel_qualification_snapshot")
        for entry in record_audits
    }
    for row in records:
        qualification_snapshot = qualification_by_record.get(row.id)
        if not isinstance(qualification_snapshot, dict) or qualification_snapshot.get("user_id") != row.recorded_by:
            raise HTTPException(409, f"Test record #{row.id} has no matching immutable personnel qualification snapshot")
        method = methods_by_id.get(row.method_document_id)
        method_version_record = await db.scalar(select(DocumentVersion).where(
            DocumentVersion.document_id == row.method_document_id,
            DocumentVersion.version == row.method_version,
        ).with_for_update())
        equipment = equipments_by_id.get(row.equipment_id)
        # Report preparation already holds the sample/record locks. Read task evidence
        # without acquiring a reverse-order task lock (task execution locks task before sample).
        task = await db.scalar(select(TestTask).where(TestTask.id == row.task_id)) if row.task_id is not None else None
        task_template = await db.scalar(select(TestTemplate).where(TestTemplate.id == task.template_id)) if task is not None else None
        task_evidence = _validate_report_task_link(
            record=row, task=task, template=task_template, sample_id=sample.id,
        )
        import_batch = await db.scalar(_locked_report_snapshot_source_query(LaboratoryOptocouplerImportBatch, row.import_batch_id)) if row.import_batch_id else None
        if import_batch is not None and import_batch.id not in verified_import_batch_ids:
            _verify_report_import_batch_integrity(import_batch)
            verified_import_batch_ids.add(import_batch.id)
        retest_link = await db.scalar(select(LaboratoryOptocouplerRetest).where(LaboratoryOptocouplerRetest.retest_test_record_id == row.id).with_for_update())
        original_retest_record = records_by_id.get(retest_link.original_test_record_id) if retest_link else None
        _validate_report_retest_link(
            retest_record=row, original_record=original_retest_record, retest_link=retest_link,
        )
        _validate_report_retest_import_provenance(
            retest_link=retest_link, import_batch=import_batch,
        )
        if method is None:
            raise HTTPException(409, f"Test record #{row.id} has no controlled method")
        change_assessment = None
        if method.current_version != row.method_version:
            change_assessment = await db.scalar(select(MethodChangeImpactAssessment).where(
                MethodChangeImpactAssessment.method_document_id == method.id,
                MethodChangeImpactAssessment.from_version == row.method_version,
                MethodChangeImpactAssessment.to_version == method.current_version,
            ).with_for_update())
        change_application_event = None
        if change_assessment is not None:
            change_application_event = await db.scalar(select(MethodChangeImpactEvent).where(
                MethodChangeImpactEvent.assessment_id == change_assessment.id,
                MethodChangeImpactEvent.event_type == "impact_assessment_applied",
            ).order_by(MethodChangeImpactEvent.id.desc()).limit(1).with_for_update())
        change_application_recorded = _method_change_application_event_matches(
            assessment=change_assessment, event=change_application_event,
        )
        _validate_report_method_change(
            record_method_version=row.method_version,
            current_method_version=method.current_version,
            assessment_status=change_assessment.status if change_assessment is not None else None,
            disposition=change_assessment.proposed_disposition if change_assessment is not None else None,
            assessment_created_by=change_assessment.created_by if change_assessment is not None else None,
            assessment_reviewed_by=change_assessment.reviewed_by if change_assessment is not None else None,
            assessment_reviewed_at=change_assessment.reviewed_at if change_assessment is not None else None,
            assessment_review_conclusion=change_assessment.review_conclusion if change_assessment is not None else None,
            assessment_application_recorded=change_application_recorded,
        )
        method_revalidation = None
        revalidation_assessment = change_assessment
        if revalidation_assessment is None:
            # A result measured with the new/current version still belongs to the
            # approved transition that introduced that version.
            revalidation_assessment = await db.scalar(select(MethodChangeImpactAssessment).where(
                MethodChangeImpactAssessment.method_document_id == method.id,
                MethodChangeImpactAssessment.to_version == method.current_version,
                MethodChangeImpactAssessment.status == "approved",
                MethodChangeImpactAssessment.proposed_disposition == "revalidation_required",
            ).order_by(MethodChangeImpactAssessment.id.desc()).with_for_update())
        if revalidation_assessment is not None and revalidation_assessment.proposed_disposition == "revalidation_required":
            if revalidation_assessment.status != "approved":
                raise HTTPException(409, "The method change assessment must be approved before revised-method results can enter a report")
            validation = await db.scalar(select(MethodValidation).where(
                MethodValidation.method_document_id == method.id,
                MethodValidation.method_version == method.current_version,
                MethodValidation.product_family == product.device_family,
                MethodValidation.test_stage == row.test_stage,
                MethodValidation.activity_type == "validation",
                MethodValidation.status == "approved",
            ).order_by(MethodValidation.reviewed_at.desc(), MethodValidation.id.desc()).with_for_update())
            method_revalidation = _validate_method_revalidation_evidence(
                validation=validation, method_document_id=method.id,
                method_version=method.current_version, product_family=product.device_family,
                test_stage=row.test_stage,
            )
        _validate_report_record_provenance(
            record=row, sample_id=sample.id, product_id=product.id,
            method=method, method_version_record=method_version_record,
            equipment=equipment, import_batch=import_batch,
        )
        observations.append({
            "record_id": row.id,
            "task_evidence": task_evidence,
            "task_id": row.task_id,
            "unit_identifier": row.unit_identifier,
            "parameter_code": row.parameter_code,
            "test_stage": row.test_stage,
            "measured_value": row.measured_value,
            "raw_readings": row.raw_readings or [],
            "data_quality_warnings": (
                ["汇总测量值超出同一记录的原始读数范围，请核对仪器导出规则和数据映射"]
                if row.raw_readings and (
                    row.measured_value < min(row.raw_readings)
                    or row.measured_value > max(row.raw_readings)
                ) else []
            ),
            "import_batch_id": row.import_batch_id,
            "source_filename": import_batch.original_filename if import_batch else None,
            "source_file_sha256": import_batch.sha256 if import_batch else None,
            "source_template": import_batch.template_snapshot if import_batch else {},
            "source_file_row": row.source_file_row,
            "retest_link": _build_report_retest_snapshot(
                retest_record=row, original_record=original_retest_record,
                retest_link=retest_link,
            ),
            "measurement_time_basis": row.measurement_time_basis,
            "source_verdict": row.source_verdict,
            "unit": row.unit,
            "lower_limit": row.lower_limit,
            "upper_limit": row.upper_limit,
            "verdict": row.verdict,
            "test_conditions": row.test_conditions,
            "equipment_id": row.equipment_id,
            "equipment_code": equipment.equipment_code if equipment else None,
            "equipment_calibration": _assess_equipment_calibration_at_measurement(
                calibrations=calibrations_by_equipment.get(row.equipment_id, []),
                measured_at=row.measured_at.isoformat() if row.measured_at else None,
            ) if row.equipment_id is not None else {
                "status": "warning", "reason": "equipment_not_linked", "calibration_id": None,
            },
            "method_document_id": row.method_document_id,
            "method_code": method.document_code if method else None,
            "method_title": method.title if method else None,
            "method_version": row.method_version,
            "method_change_impact": ({
                "assessment_id": change_assessment.id,
                "from_version": change_assessment.from_version,
                "to_version": change_assessment.to_version,
                "disposition": change_assessment.proposed_disposition,
                "reviewed_by": change_assessment.reviewed_by,
                "reviewed_at": change_assessment.reviewed_at.isoformat() if change_assessment.reviewed_at else None,
                "application_event_id": change_application_event.id if change_application_recorded else None,
                "applied_by": change_application_event.actor_id if change_application_recorded else None,
                "applied_at": (change_application_event.details or {}).get("applied_at") if change_application_recorded else None,
            } if change_assessment is not None else None),
            "method_revalidation": ({
                **method_revalidation,
                "method_change_assessment_id": revalidation_assessment.id,
                "from_version": revalidation_assessment.from_version,
                "to_version": revalidation_assessment.to_version,
            } if method_revalidation is not None else None),
            "specification_revision": row.specification_revision,
            "recorded_by": row.recorded_by,
            "personnel_qualification_snapshot": qualification_snapshot,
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
        "specification_snapshot": specification_snapshot,
        "presentation_template": _report_template_snapshot(report_template),
        "observation_count": len(observations),
        "pass_count": sum(row["verdict"] == "pass" for row in observations),
        "fail_count": sum(row["verdict"] == "fail" for row in observations),
        "observations": observations,
        "technical_scope_assessment": scope_assessment,
        "quality_checklist": _build_report_quality_checklist(
            sample={
                "id": sample.id, "code": sample.sample_code, "model": sample.model,
                "lot_number": sample.lot_number, "serial_number": sample.serial_number,
            },
            specification_revision=records[0].specification_revision,
            observations=observations,
            technical_scope_assessment=scope_assessment,
            required_test_parameters=list(getattr(specification, "required_test_parameters", None) or []),
        ),
        "disclaimer": "Results apply only to the customer-submitted sample and tested units described in this report; they do not automatically establish conformity of an entire production lot.",
    }
    _seal_report_content(content)
    item = LaboratoryOptocouplerReport(
        report_code=payload.report_code, version=1, sample_id=sample.id,
        product_id=product.id, specification_revision=records[0].specification_revision,
        status="draft", content=content, created_by=actor.id,
    )
    db.add(item)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "Report code already exists; use a new report code") from exc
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
    )
    if sample_id is not None:
        query = query.where(LaboratoryOptocouplerReport.sample_id == sample_id)
    return await _load_complete_opto_register_rows(db, query)


@router.get("/paged")
async def list_reports_paged(
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    sample_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
):
    """Return a stable report-register page without loading the complete history."""
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(422, "limit must be between 1 and 500 and offset must be non-negative")
    filters = []
    if sample_id is not None:
        if sample_id <= 0:
            raise HTTPException(422, "sample_id must be positive")
        filters.append(LaboratoryOptocouplerReport.sample_id == sample_id)
    page_query = select(LaboratoryOptocouplerReport).where(*filters).order_by(
        LaboratoryOptocouplerReport.created_at.desc(), LaboratoryOptocouplerReport.id.desc()
    ).limit(limit).offset(offset)
    count_query = select(func.count()).select_from(LaboratoryOptocouplerReport).where(*filters)
    items = list((await db.scalars(page_query)).all())
    total = int(await db.scalar(count_query) or 0)
    return {
        "items": items, "total": total, "limit": limit, "offset": offset,
        "has_more": offset + len(items) < total,
    }


def _report_lineage_integrity(reports: list[Any]) -> dict[str, Any]:
    """Validate the predecessor graph for a report-code series without mutating it."""
    by_id = {row.id: row for row in reports}
    warnings: list[dict[str, Any]] = []
    children: dict[int, list[int]] = {}
    for row in reports:
        predecessor_id = row.supersedes_report_id
        if predecessor_id is None:
            continue
        if predecessor_id not in by_id:
            warnings.append({"code": "missing_predecessor", "report_id": row.id,
                             "related_report_id": predecessor_id})
            continue
        predecessor = by_id[predecessor_id]
        if predecessor.report_code != row.report_code:
            warnings.append({"code": "cross_series_predecessor", "report_id": row.id,
                             "related_report_id": predecessor_id})
        if predecessor.version >= row.version:
            warnings.append({"code": "non_increasing_version", "report_id": row.id,
                             "related_report_id": predecessor_id})
        elif row.version != predecessor.version + 1:
            warnings.append({"code": "non_consecutive_version", "report_id": row.id,
                             "related_report_id": predecessor_id,
                             "predecessor_version": predecessor.version,
                             "report_version": row.version})
        if predecessor.status not in {"superseded", "recalled"}:
            warnings.append({"code": "predecessor_not_retired", "report_id": row.id,
                             "related_report_id": predecessor_id,
                             "predecessor_status": predecessor.status})
        children.setdefault(predecessor_id, []).append(row.id)
    for predecessor_id, child_ids in children.items():
        if len(child_ids) > 1:
            warnings.append({"code": "branching_replacement_lineage",
                             "report_id": predecessor_id, "related_report_ids": sorted(child_ids)})
    for row in reports:
        seen: set[int] = set()
        current = row
        while current.supersedes_report_id is not None:
            if current.id in seen:
                warnings.append({"code": "replacement_cycle", "report_id": row.id})
                break
            seen.add(current.id)
            parent = by_id.get(current.supersedes_report_id)
            if parent is None:
                break
            current = parent
    ordered = sorted(reports, key=lambda item: (item.version, item.id))
    return {
        "reports": [{
            "report_id": row.id, "report_code": row.report_code, "version": row.version,
            "status": row.status, "supersedes_report_id": row.supersedes_report_id,
            "created_at": row.created_at,
        } for row in ordered],
        "warnings": warnings,
        "integrity_status": "consistent" if not warnings else "attention_required",
    }


@router.get("/{report_id}")
async def get_report(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Return one report version, including superseded historical versions.

    Supersession changes a report's lifecycle status; it must not erase the
    predecessor record or make its immutable snapshot inaccessible. Access is
    guarded by the same reports.read permission as the report register and
    traceability endpoints.
    """
    return await _report_or_404(db, report_id)


@router.get("/{report_id}/lineage-integrity")
async def get_report_lineage_integrity(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    report = await db.get(LaboratoryOptocouplerReport, report_id)
    if report is None:
        raise HTTPException(404, "Report not found")
    series = list((await db.scalars(
        select(LaboratoryOptocouplerReport)
        .where(LaboratoryOptocouplerReport.report_code == report.report_code)
        .order_by(LaboratoryOptocouplerReport.version, LaboratoryOptocouplerReport.id)
    )).all())
    lineage_rows = {item.id: item for item in series}
    pending_ids = {
        item.supersedes_report_id for item in series
        if item.supersedes_report_id is not None
    }
    while pending_ids - lineage_rows.keys():
        batch_ids = pending_ids - lineage_rows.keys()
        parents = list((await db.scalars(
            select(LaboratoryOptocouplerReport)
            .where(LaboratoryOptocouplerReport.id.in_(batch_ids))
            .order_by(LaboratoryOptocouplerReport.id)
        )).all())
        for parent in parents:
            lineage_rows[parent.id] = parent
        pending_ids = {
            parent.supersedes_report_id for parent in parents
            if parent.supersedes_report_id is not None
        }
    return _report_lineage_integrity(list(lineage_rows.values()))


def _delivery_lineage_integrity(
    deliveries: list[Any], reports: list[Any] | None = None,
) -> list[dict[str, Any]]:
    """Find broken, cross-series, or cyclic links in immutable replacement-delivery history."""
    by_id = {item.id: item for item in deliveries}
    report_by_id = {item.id: item for item in (reports or [])}
    warnings: list[dict[str, Any]] = []
    for item in deliveries:
        predecessor_id = item.replaces_delivery_id
        if predecessor_id is None:
            continue
        if predecessor_id not in by_id:
            warnings.append({"code": "missing_replaced_delivery",
                             "delivery_id": item.id, "related_delivery_id": predecessor_id})
            continue
        predecessor = by_id[predecessor_id]
        if reports is not None and item.report_id != predecessor.report_id:
            current_report = report_by_id.get(item.report_id)
            if (current_report is None
                    or current_report.supersedes_report_id != predecessor.report_id):
                warnings.append({
                    "code": "delivery_replacement_report_lineage_mismatch",
                    "delivery_id": item.id,
                    "related_delivery_id": predecessor_id,
                    "report_id": item.report_id,
                    "predecessor_report_id": predecessor.report_id,
                })
        if predecessor.delivered_at and item.delivered_at and predecessor.delivered_at > item.delivered_at:
            warnings.append({"code": "replacement_delivery_precedes_original",
                             "delivery_id": item.id, "related_delivery_id": predecessor_id})
    for item in deliveries:
        seen: set[int] = set()
        current = item
        while current.replaces_delivery_id is not None:
            if current.id in seen:
                warnings.append({"code": "delivery_replacement_cycle", "delivery_id": item.id})
                break
            seen.add(current.id)
            parent = by_id.get(current.replaces_delivery_id)
            if parent is None:
                break
            current = parent
    return warnings


def _notice_follow_up_history_integrity(
    *, notices: list[Any], events: list[Any],
) -> list[dict[str, Any]]:
    """Check the append-only customer-response timeline for each report notice."""
    by_notice: dict[int, list[Any]] = {}
    for event in events:
        by_notice.setdefault(event.notice_id, []).append(event)
    warnings: list[dict[str, Any]] = []
    for notice in notices:
        history = sorted(
            by_notice.get(notice.id, []),
            key=lambda item: (item.recorded_at, item.id),
        )
        opened = [item for item in history if item.event_type == "opened"]
        responses = [
            item for item in history
            if item.event_type in {"acknowledged", "disputed"}
        ]
        escalations = [item for item in history if item.event_type == "escalated"]
        if history and not opened:
            warnings.append({
                "code": "follow_up_open_event_missing",
                "notice_id": notice.id,
            })
        if len(opened) > 1:
            warnings.append({
                "code": "follow_up_open_event_duplicate",
                "notice_id": notice.id,
                "event_ids": [item.id for item in opened],
            })
        if len(responses) > 1:
            warnings.append({
                "code": "follow_up_multiple_customer_responses",
                "notice_id": notice.id,
                "event_ids": [item.id for item in responses],
            })
        if len(escalations) > 1:
            warnings.append({
                "code": "follow_up_multiple_escalations",
                "notice_id": notice.id,
                "event_ids": [item.id for item in escalations],
            })
        if responses and not opened:
            warnings.append({
                "code": "follow_up_response_without_open",
                "notice_id": notice.id,
                "event_id": responses[0].id,
            })
        if opened and responses and (
            (responses[0].recorded_at, responses[0].id)
            <= (opened[0].recorded_at, opened[0].id)
        ):
            warnings.append({
                "code": "follow_up_response_precedes_open",
                "notice_id": notice.id,
                "event_id": responses[0].id,
                "opened_event_id": opened[0].id,
            })
        for event in history:
            valid_open = (
                event.event_type == "opened"
                and event.response_due_at is not None
                and event.evidence_reference is None
            )
            valid_response = (
                event.event_type in {"acknowledged", "disputed"}
                and event.response_due_at is None
                and isinstance(event.evidence_reference, str)
                and len(event.evidence_reference.strip()) >= 5
            )
            valid_escalation = (
                event.event_type == "escalated"
                and event.response_due_at is None
                and isinstance(event.evidence_reference, str)
                and len(event.evidence_reference.strip()) >= 5
            )
            if not (valid_open or valid_response or valid_escalation):
                warnings.append({
                    "code": "follow_up_event_payload_invalid",
                    "notice_id": notice.id,
                    "event_id": event.id,
                })
        if escalations and not opened:
            warnings.append({
                "code": "follow_up_escalation_without_open",
                "notice_id": notice.id,
                "event_id": escalations[0].id,
            })
        if (
            escalations and opened
            and opened[0].response_due_at is not None
            and escalations[0].recorded_at is not None
            and escalations[0].recorded_at < opened[0].response_due_at
        ):
            warnings.append({
                "code": "follow_up_escalation_before_deadline",
                "notice_id": notice.id,
                "event_id": escalations[0].id,
                "opened_event_id": opened[0].id,
            })
        if len(history) > 1 and responses:
            response_key = (responses[0].recorded_at, responses[0].id)
            for event in history:
                if (event.recorded_at, event.id) > response_key:
                    warnings.append({
                        "code": "follow_up_event_after_customer_response",
                        "notice_id": notice.id,
                        "event_id": event.id,
                        "response_event_id": responses[0].id,
                    })
    return warnings


def _report_notice_integrity(*, notices: list[Any], reports: list[Any], deliveries: list[Any]) -> list[dict[str, Any]]:
    """Validate notice-to-report and notice-to-delivery edges across a report series."""
    report_by_id = {item.id: item for item in reports}
    delivery_by_id = {item.id: item for item in deliveries}
    warnings: list[dict[str, Any]] = []
    notice_pairs = {
        (notice.original_delivery_id, notice.notice_type)
        for notice in notices
    }
    notices_by_delivery_and_type: dict[tuple[int, str], list[Any]] = {}
    for notice in notices:
        key = (notice.original_delivery_id, notice.notice_type)
        notices_by_delivery_and_type.setdefault(key, []).append(notice)
    for (delivery_id, notice_type), matching_notices in notices_by_delivery_and_type.items():
        if len(matching_notices) > 1:
            warnings.append({
                "code": "duplicate_customer_report_notice",
                "notice_id": min(item.id for item in matching_notices),
                "delivery_id": delivery_id,
                "notice_type": notice_type,
                "notice_ids": sorted(item.id for item in matching_notices),
            })
    # Every recorded customer delivery must receive its own controlled notice after
    # report recall/supersession; one recipient's notice cannot cover other deliveries.
    for report_item in reports:
        required_notice_type = (
            "recalled" if getattr(report_item, "status", None) == "recalled"
            else "superseded" if getattr(report_item, "status", None) == "superseded"
            else None
        )
        if required_notice_type is None:
            continue
        for delivery in deliveries:
            if delivery.report_id != report_item.id:
                continue
            if (delivery.id, required_notice_type) not in notice_pairs:
                warnings.append({
                    "code": "missing_customer_report_notice",
                    "report_id": report_item.id,
                    "delivery_id": delivery.id,
                    "notice_type": required_notice_type,
                })
    for notice in notices:
        original_report = report_by_id.get(notice.original_report_id)
        if original_report is None:
            warnings.append({
                "code": "notice_original_report_outside_report_series",
                "notice_id": notice.id,
                "related_record_id": notice.original_report_id,
            })
        original_delivery = delivery_by_id.get(notice.original_delivery_id)
        if original_delivery is None:
            warnings.append({
                "code": "notice_original_delivery_missing",
                "notice_id": notice.id,
                "related_record_id": notice.original_delivery_id,
            })
        elif original_delivery.report_id != notice.original_report_id:
            warnings.append({
                "code": "notice_original_delivery_report_mismatch",
                "notice_id": notice.id,
                "related_record_id": notice.original_delivery_id,
            })
        if original_delivery is not None:
            if (
                (getattr(notice, "recipient_name", None) or "").strip().casefold()
                != (getattr(original_delivery, "recipient_name", None) or "").strip().casefold()
                or (getattr(notice, "recipient_email", None) or "").strip().casefold()
                != (getattr(original_delivery, "recipient_email", None) or "").strip().casefold()
            ):
                warnings.append({
                    "code": "notice_original_delivery_recipient_mismatch",
                    "notice_id": notice.id,
                    "related_record_id": notice.original_delivery_id,
                })
            if (
                getattr(notice, "notified_at", None) is not None
                and getattr(original_delivery, "delivered_at", None) is not None
                and notice.notified_at < original_delivery.delivered_at
            ):
                warnings.append({
                    "code": "notice_precedes_original_delivery",
                    "notice_id": notice.id,
                    "related_record_id": notice.original_delivery_id,
                })

        if notice.notice_type == "recalled":
            if notice.replacement_report_id is not None or notice.replacement_delivery_id is not None:
                warnings.append({
                    "code": "recall_notice_has_replacement_reference",
                    "notice_id": notice.id,
                })
            continue
        if notice.notice_type != "superseded":
            warnings.append({
                "code": "unknown_report_notice_type",
                "notice_id": notice.id,
                "notice_type": notice.notice_type,
            })
        if notice.replacement_report_id is None or notice.replacement_delivery_id is None:
            warnings.append({
                "code": "supersession_notice_replacement_pair_incomplete",
                "notice_id": notice.id,
            })
            continue
        replacement_report = report_by_id.get(notice.replacement_report_id)
        if replacement_report is None:
            warnings.append({
                "code": "notice_replacement_report_outside_report_series",
                "notice_id": notice.id,
                "related_record_id": notice.replacement_report_id,
            })
        elif (
            original_report is not None
            and hasattr(replacement_report, "supersedes_report_id")
            and hasattr(replacement_report, "report_code")
            and hasattr(original_report, "report_code")
            and (
                replacement_report.supersedes_report_id != notice.original_report_id
                or replacement_report.report_code != original_report.report_code
            )
        ):
            warnings.append({
                "code": "notice_replacement_report_lineage_mismatch",
                "notice_id": notice.id,
                "related_record_id": notice.replacement_report_id,
            })
        replacement_delivery = delivery_by_id.get(notice.replacement_delivery_id)
        if replacement_delivery is None:
            warnings.append({
                "code": "notice_replacement_delivery_missing",
                "notice_id": notice.id,
                "related_record_id": notice.replacement_delivery_id,
            })
        elif replacement_delivery.report_id != notice.replacement_report_id:
            warnings.append({
                "code": "notice_replacement_delivery_report_mismatch",
                "notice_id": notice.id,
                "related_record_id": notice.replacement_delivery_id,
            })
        if replacement_delivery is not None and (
            (getattr(notice, "recipient_name", None) or "").strip().casefold()
            != (getattr(replacement_delivery, "recipient_name", None) or "").strip().casefold()
            or (getattr(notice, "recipient_email", None) or "").strip().casefold()
            != (getattr(replacement_delivery, "recipient_email", None) or "").strip().casefold()
        ):
            warnings.append({
                "code": "notice_replacement_delivery_recipient_mismatch",
                "notice_id": notice.id,
                "related_record_id": notice.replacement_delivery_id,
            })
        if (
            original_delivery is not None
            and replacement_delivery is not None
            and hasattr(replacement_delivery, "replaces_delivery_id")
            and replacement_delivery.replaces_delivery_id != original_delivery.id
        ):
            warnings.append({
                "code": "notice_replacement_delivery_predecessor_mismatch",
                "notice_id": notice.id,
                "related_record_id": notice.replacement_delivery_id,
            })
        if replacement_delivery is not None and (
            getattr(notice, "notified_at", None) is not None
            and getattr(replacement_delivery, "delivered_at", None) is not None
            and notice.notified_at < replacement_delivery.delivered_at
        ):
            warnings.append({
                "code": "notice_precedes_replacement_delivery",
                "notice_id": notice.id,
                "related_record_id": notice.replacement_delivery_id,
            })
    return warnings


@router.get("/{report_id}/quality-traceability")
async def get_report_quality_traceability(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Read-only cross-version report, delivery, notice and customer-response traceability."""
    report = await _report_or_404(db, report_id)
    series = list((await db.scalars(
        select(LaboratoryOptocouplerReport).where(
            LaboratoryOptocouplerReport.report_code == report.report_code
        ).order_by(LaboratoryOptocouplerReport.version, LaboratoryOptocouplerReport.id)
    )).all())
    report_ids = [item.id for item in series]
    lineage = _report_lineage_integrity(series)
    signer_audit_logs = list((await db.scalars(
        select(AuditLog).where(
            AuditLog.entity_type == "laboratory_optocoupler_report",
            AuditLog.entity_id.in_([str(value) for value in report_ids]),
            AuditLog.action.in_([
                "laboratory.optocoupler_report.technical_review",
                "laboratory.optocoupler_report.approve",
            ]),
        ).order_by(AuditLog.created_at, AuditLog.id)
    )).all()) if report_ids else []
    signer_traceability = [
        _report_signer_traceability(item, signer_audit_logs) for item in series
    ]
    signer_warnings = [
        warning for item in signer_traceability for warning in item["warnings"]
    ]
    deliveries = list((await db.scalars(
        select(LaboratoryOptocouplerReportDelivery).where(
            LaboratoryOptocouplerReportDelivery.report_id.in_(report_ids)
        ).order_by(LaboratoryOptocouplerReportDelivery.delivered_at,
                   LaboratoryOptocouplerReportDelivery.id)
    )).all()) if report_ids else []
    notices = list((await db.scalars(
        select(LaboratoryOptocouplerReportNotice).where(
            or_(
                LaboratoryOptocouplerReportNotice.original_report_id.in_(report_ids),
                LaboratoryOptocouplerReportNotice.replacement_report_id.in_(report_ids),
            )
        ).order_by(LaboratoryOptocouplerReportNotice.notified_at,
                   LaboratoryOptocouplerReportNotice.id)
    )).all()) if report_ids else []
    notice_ids = [item.id for item in notices]
    events = list((await db.scalars(
        select(LaboratoryOptocouplerReportNoticeFollowUpEvent).where(
            LaboratoryOptocouplerReportNoticeFollowUpEvent.notice_id.in_(notice_ids)
        ).order_by(LaboratoryOptocouplerReportNoticeFollowUpEvent.recorded_at,
                   LaboratoryOptocouplerReportNoticeFollowUpEvent.id)
    )).all()) if notice_ids else []
    links = list((await db.scalars(
        select(LaboratoryOptocouplerReportDisputeQualityLink).where(
            LaboratoryOptocouplerReportDisputeQualityLink.follow_up_event_id.in_(
                [event.id for event in events]
            )
        ).order_by(LaboratoryOptocouplerReportDisputeQualityLink.id)
    )).all()) if events else []
    complaint_ids = sorted({link.complaint_id for link in links})
    complaints = list((await db.scalars(
        select(LaboratoryComplaint).where(LaboratoryComplaint.id.in_(complaint_ids))
    )).all()) if complaint_ids else []
    complaint_by_id = {item.id: item for item in complaints}
    complaint_nonconformity_links = list((await db.scalars(
        select(LaboratoryComplaintNonconformity).where(
            LaboratoryComplaintNonconformity.complaint_id.in_(complaint_ids)
        ).order_by(LaboratoryComplaintNonconformity.id)
    )).all()) if complaint_ids else []
    complaint_nonconformity_pairs = {
        (item.complaint_id, item.nonconformity_id)
        for item in complaint_nonconformity_links
    }
    complaint_events = list((await db.scalars(
        select(LaboratoryComplaintEvent).where(
            LaboratoryComplaintEvent.complaint_id.in_(complaint_ids)
        ).order_by(LaboratoryComplaintEvent.occurred_at, LaboratoryComplaintEvent.id)
    )).all()) if complaint_ids else []
    complaint_audit_logs = list((await db.scalars(
        select(AuditLog).where(
            AuditLog.entity_type == "laboratory_complaint",
            AuditLog.entity_id.in_([str(item) for item in complaint_ids]),
            AuditLog.action.like("laboratory.complaint.%"),
        ).order_by(AuditLog.created_at, AuditLog.id)
    )).all()) if complaint_ids else []
    nc_ids = sorted({link.nonconformity_id for link in links if link.nonconformity_id is not None})
    ncs = list((await db.scalars(
        select(Nonconformity).where(Nonconformity.id.in_(nc_ids))
    )).all()) if nc_ids else []
    nc_by_id = {item.id: item for item in ncs}
    capa_ids = sorted({link.capa_action_id for link in links if link.capa_action_id is not None})
    capas = list((await db.scalars(
        select(CAPAAction).where(CAPAAction.id.in_(capa_ids))
    )).all()) if capa_ids else []
    capa_by_id = {item.id: item for item in capas}
    complaint_history: dict[int, list[Any]] = {}
    for complaint_event in complaint_events:
        complaint_history.setdefault(complaint_event.complaint_id, []).append(complaint_event)
    complaint_history_warnings = _complaint_event_history_integrity(
        complaints=complaints, events=complaint_events,
    )
    complaint_audit_warnings = _complaint_event_audit_integrity(
        complaints=complaints, events=complaint_events, audit_logs=complaint_audit_logs,
    )
    customer_follow_up, customer_follow_up_warnings = _customer_notice_follow_up_summary(
        notices=notices, events=events, now=datetime.now(timezone.utc),
    )
    consistency_warnings = (
        list(lineage["warnings"])
        + customer_follow_up_warnings
        + complaint_history_warnings
        + complaint_audit_warnings
        + signer_warnings
        + _delivery_lineage_integrity(deliveries, reports=series)
        + _report_notice_integrity(notices=notices, reports=series, deliveries=deliveries)
        + _notice_follow_up_history_integrity(notices=notices, events=events)
        + _complaint_quality_link_integrity(
            dispute_links=links,
            complaint_nonconformity_pairs=complaint_nonconformity_pairs,
        )
    )
    follow_up_by_id = {item.id: item for item in events}
    for link in links:
        linked_follow_up = follow_up_by_id.get(link.follow_up_event_id)
        if linked_follow_up is None or linked_follow_up.event_type != "disputed":
            consistency_warnings.append({
                "code": "quality_link_not_attached_to_dispute",
                "related_record_id": link.follow_up_event_id,
            })
        if link.complaint_id not in complaint_by_id:
            consistency_warnings.append({"code": "missing_linked_complaint",
                                         "related_record_id": link.complaint_id})
        else:
            linked_complaint = complaint_by_id[link.complaint_id]
            linked_complaint_report = (
                await db.get(LaboratoryOptocouplerReport, linked_complaint.laboratory_report_id)
                if linked_complaint.laboratory_report_id is not None else None
            )
            if linked_complaint_report is None or linked_complaint_report.report_code != report.report_code:
                consistency_warnings.append({
                    "code": "complaint_report_outside_report_series",
                    "related_record_id": linked_complaint.id,
                    "complaint_report_id": linked_complaint.laboratory_report_id,
                })
            report_customer = report.content.get("customer") if isinstance(report.content, dict) else None
            if not isinstance(report_customer, dict) or linked_complaint.customer_id != report_customer.get("id"):
                consistency_warnings.append({
                    "code": "complaint_customer_mismatch",
                    "related_record_id": linked_complaint.id,
                })
            if linked_complaint.sample_id is not None and linked_complaint.sample_id != report.sample_id:
                consistency_warnings.append({
                    "code": "complaint_sample_mismatch",
                    "related_record_id": linked_complaint.id,
                })
        if link.nonconformity_id is not None and link.nonconformity_id not in nc_by_id:
            consistency_warnings.append({"code": "missing_linked_nonconformity",
                                         "related_record_id": link.nonconformity_id})
        elif link.nonconformity_id is not None and nc_by_id[link.nonconformity_id].sample_id != report.sample_id:
            consistency_warnings.append({
                "code": "nonconformity_sample_mismatch",
                "related_record_id": link.nonconformity_id,
            })
        if link.capa_action_id is not None and link.capa_action_id not in capa_by_id:
            consistency_warnings.append({"code": "missing_linked_capa",
                                         "related_record_id": link.capa_action_id})
        elif link.capa_action_id is not None and capa_by_id[link.capa_action_id].nonconformity_id != link.nonconformity_id:
            consistency_warnings.append({
                "code": "capa_nonconformity_mismatch",
                "related_record_id": link.capa_action_id,
            })
    return {
        "report_id": report.id,
        "report_code": report.report_code,
        "lineage": lineage,
        "signer_traceability": signer_traceability,
        "deliveries": [{
            "delivery_id": item.id, "report_id": item.report_id,
            "channel": item.channel, "recipient_name": item.recipient_name,
            "recipient_email": item.recipient_email, "delivered_at": item.delivered_at,
            "evidence_reference": item.evidence_reference,
            "replaces_delivery_id": item.replaces_delivery_id,
        } for item in deliveries],
        "notices": [{
            "notice_id": item.id, "original_report_id": item.original_report_id,
            "replacement_report_id": item.replacement_report_id,
            "original_delivery_id": item.original_delivery_id,
            "replacement_delivery_id": item.replacement_delivery_id,
            "notice_type": item.notice_type, "notified_at": item.notified_at,
            "evidence_reference": item.evidence_reference,
        } for item in notices],
        "customer_response_events": [{
            "event_id": item.id, "notice_id": item.notice_id,
            "event_type": item.event_type, "response_due_at": item.response_due_at,
            "evidence_reference": item.evidence_reference,
            "recorded_at": item.recorded_at,
        } for item in events],
        "customer_follow_up": customer_follow_up,
        "dispute_quality_links": [{
            "follow_up_event_id": item.follow_up_event_id,
            "complaint_id": item.complaint_id,
            "complaint_status": complaint_by_id[item.complaint_id].status
                if item.complaint_id in complaint_by_id else "missing_record",
            "nonconformity_id": item.nonconformity_id,
            "nonconformity_status": nc_by_id[item.nonconformity_id].status
                if item.nonconformity_id in nc_by_id else None,
            "capa_action_id": item.capa_action_id,
            "capa_status": capa_by_id[item.capa_action_id].status
                if item.capa_action_id in capa_by_id else None,
            "resolution_status": _dispute_traceability_resolution_status(
                event_type=(
                    follow_up_by_id[item.follow_up_event_id].event_type
                    if item.follow_up_event_id in follow_up_by_id else None
                ),
                link=item,
                complaint=complaint_by_id.get(item.complaint_id),
                nonconformity=nc_by_id.get(item.nonconformity_id),
                capa=capa_by_id.get(item.capa_action_id),
                complaint_nonconformity_pairs=complaint_nonconformity_pairs,
            ),
        } for item in links],
        "complaint_workflows": [{
            "complaint_id": complaint.id,
            "complaint_code": complaint.complaint_code,
            "status": complaint.status,
            "closed_at": complaint.closed_at,
            "closed_by": complaint.closed_by,
            "history_integrity_status": (
                "attention_required"
                if any(warning["complaint_id"] == complaint.id for warning in complaint_history_warnings)
                else "consistent"
            ),
            "history_warnings": [
                warning for warning in complaint_history_warnings
                if warning["complaint_id"] == complaint.id
            ],
            "audit_integrity_status": (
                "attention_required"
                if any(warning["complaint_id"] == complaint.id for warning in complaint_audit_warnings)
                else "consistent"
            ),
            "audit_warnings": [
                warning for warning in complaint_audit_warnings
                if warning["complaint_id"] == complaint.id
            ],
            "nonconformity_links": [{
                "nonconformity_id": item.nonconformity_id,
                "linkage_reason": item.linkage_reason,
                "linked_by": item.linked_by,
                "linked_at": item.linked_at,
            } for item in complaint_nonconformity_links
              if item.complaint_id == complaint.id],
            "events": [{
                "event_id": event.id, "action": event.action,
                "from_status": event.from_status, "to_status": event.to_status,
                "notes": event.notes, "actor_user_id": event.actor_user_id,
                "occurred_at": event.occurred_at,
            } for event in complaint_history.get(complaint.id, [])],
        } for complaint in complaints],
        "consistency_warnings": consistency_warnings,
        "integrity_status": "attention_required" if consistency_warnings else "consistent",
        "read_only": True,
    }


@router.post("/{report_id}/submit-technical-review")
async def submit_technical_review(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(LaboratoryOptocouplerReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    # Match approval's method -> impact assessment -> report lock order.
    await _validate_report_current_method_impacts(db, candidate.content or {})
    await _validate_report_calibration_quality_gate(db, report_id, candidate.content or {})
    item = await _locked_report_or_404(db, report_id)
    if item.created_by != actor.id:
        raise HTTPException(403, "Only the report author can submit this draft for technical review")
    if item.status != "draft":
        raise HTTPException(409, "Only draft reports can be submitted for technical review")
    _validate_report_technical_review_snapshot(item)
    await _validate_report_live_source_provenance(db, item)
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
    candidate = await db.get(LaboratoryOptocouplerReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    # Revalidate mutable method/calibration evidence immediately before the reviewer acts.
    await _validate_report_current_method_impacts(db, candidate.content or {})
    await _validate_report_calibration_quality_gate(db, report_id, candidate.content or {})
    item = await _locked_report_or_404(db, report_id)
    check_technical_review(status=item.status, created_by=item.created_by, actor_id=actor.id)
    _validate_report_technical_review_snapshot(item)
    await _validate_report_live_source_provenance(db, item)
    if payload.decision not in {"accepted", "rejected"}:
        raise HTTPException(422, "Technical review decision must be accepted or rejected")
    signer_snapshot = _report_signer_snapshot(actor, decision=f"technical_review:{payload.decision}")
    if payload.decision == "rejected":
        item.status = "draft"
        item.revision_reason = payload.notes
    else:
        item.status = "technically_reviewed"
        item.technical_reviewed_by = actor.id
        item.technical_reviewed_at = datetime.now(timezone.utc)
        item.revision_reason = payload.notes
    await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_report.technical_review", entity_type="laboratory_optocoupler_report", entity_id=str(item.id), details={"decision": payload.decision, "notes": payload.notes, "signer_snapshot": signer_snapshot})
    await db.commit()
    await db.refresh(item)
    return item


async def _assert_no_unapplied_approved_correction(db: AsyncSession, report_id: int) -> None:
    """An approved source-data correction must be issued as a controlled report revision."""
    correction_id = await db.scalar(
        select(LaboratoryOptocouplerDataCorrection.id)
        .where(
            LaboratoryOptocouplerDataCorrection.report_id == report_id,
            LaboratoryOptocouplerDataCorrection.status == "approved",
        )
        .order_by(LaboratoryOptocouplerDataCorrection.id.desc())
        .limit(1)
        .with_for_update()
    )
    if correction_id is not None:
        raise HTTPException(
            409,
            f"Approved data correction {correction_id} has not yet been issued in a replacement report; export or delivery is blocked",
        )


async def _assert_no_pending_report_revision(db: AsyncSession, report_id: int) -> None:
    """A predecessor under revision is not eligible for fresh export or delivery."""
    successor = await db.scalar(
        select(LaboratoryOptocouplerReport.id)
        .where(
            LaboratoryOptocouplerReport.supersedes_report_id == report_id,
            LaboratoryOptocouplerReport.status.notin_([ "approved", "superseded", "recalled" ]),
        )
        .order_by(LaboratoryOptocouplerReport.version.desc(), LaboratoryOptocouplerReport.id.desc())
        .limit(1)
        .with_for_update()
    )
    if successor is not None:
        raise HTTPException(
            409,
            f"This report has a pending revision (report ID {successor}); export or delivery is blocked until the revision is approved or withdrawn",
        )


def _validate_report_calibration_candidate_scope(*, observation_record_ids: set[int], assessments: list[Any]) -> None:
    """A report cannot reuse observations under unresolved/adverse calibration review."""
    for assessment in assessments:
        overlap = observation_record_ids.intersection(
            item_id for item_id in (assessment.candidate_test_record_ids or [])
            if isinstance(item_id, int) and not isinstance(item_id, bool)
        )
        if not overlap:
            continue
        if assessment.status == "pending":
            state = "pending independent review"
        elif assessment.disposition != "no_impact":
            state = f"reviewed disposition {assessment.disposition or 'missing'}"
        else:
            continue
        identifiers = ", ".join(str(item_id) for item_id in sorted(overlap))
        raise HTTPException(
            409,
            f"Report observations {identifiers} are covered by calibration impact assessment "
            f"{assessment.id} ({state}); use unaffected/retested evidence or complete the required disposition",
        )


async def _lock_report_calibration_equipment_context(db: AsyncSession, report_content: dict | None) -> list[int]:
    """Lock all source equipment in stable ID order before calibration assessments.

    Calibration-impact creation/review takes Equipment before assessment and report rows.
    Report decisions must acquire the same equipment parents first to prevent a newly
    created adverse assessment from appearing after the report quality gate was checked.
    """
    record_ids = _report_observation_record_ids(report_content)
    if not record_ids:
        return []
    equipment_ids = sorted({
        equipment_id
        for equipment_id in (await db.scalars(
            select(LaboratoryOptocouplerTestRecord.equipment_id)
            .where(LaboratoryOptocouplerTestRecord.id.in_(record_ids))
            .order_by(LaboratoryOptocouplerTestRecord.equipment_id, LaboratoryOptocouplerTestRecord.id)
        )).all()
        if equipment_id is not None
    })
    if equipment_ids:
        locked_ids = list((await db.scalars(
            select(Equipment.id)
            .where(Equipment.id.in_(equipment_ids))
            .order_by(Equipment.id)
            .with_for_update()
        )).all())
        if sorted(locked_ids) != equipment_ids:
            raise HTTPException(409, "A source equipment record is unavailable during calibration quality review")
    return equipment_ids

async def _validate_report_calibration_quality_gate(db: AsyncSession, report_id: int, report_content: dict | None = None) -> None:
    """Prevent approval while calibration impact or report-use restrictions remain unresolved."""
    await _lock_report_calibration_equipment_context(db, report_content)
    assessments = list((await db.scalars(
        select(EquipmentCalibrationImpactAssessment)
        .where(EquipmentCalibrationImpactAssessment.status.in_(["pending", "reviewed"]))
        .order_by(EquipmentCalibrationImpactAssessment.id)
        .with_for_update()
    )).all())
    pending_assessment_ids = [
        item.id for item in assessments
        if report_id in (item.affected_report_ids or [])
    ]
    if pending_assessment_ids:
        raise HTTPException(
            409,
            "Calibration impact assessment(s) remain pending for this report: "
            + ", ".join(str(item_id) for item_id in pending_assessment_ids),
        )
    if report_content is not None:
        observation_ids = _report_observation_record_ids(report_content)
        _validate_report_calibration_candidate_scope(
            observation_record_ids=observation_ids,
            assessments=assessments,
        )

    restrictions = list((await db.scalars(
        select(EquipmentCalibrationReportRestriction)
        .where(
            EquipmentCalibrationReportRestriction.report_id == report_id,
            EquipmentCalibrationReportRestriction.status.in_([ "pending", "active" ]),
        )
        .order_by(EquipmentCalibrationReportRestriction.id)
        .with_for_update()
    )).all())
    if restrictions:
        restriction_ids = ", ".join(str(item.id) for item in restrictions)
        raise HTTPException(
            409,
            "Report approval is blocked by unresolved calibration report restriction(s): "
            + restriction_ids,
        )


@router.post("/{report_id}/approve")
async def approve_report(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(LaboratoryOptocouplerReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    # Acquire method and impact-assessment locks before report-series locks.
    # Method-change review follows the same method -> assessment -> report order.
    await _validate_report_current_method_impacts(db, candidate.content or {})
    await _validate_report_calibration_quality_gate(db, report_id, candidate.content or {})
    series = list((await db.scalars(_locked_report_series_query(candidate.report_code))).all())
    item = next((row for row in series if row.id == report_id), None)
    if item is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    check_approval(status=item.status, created_by=item.created_by, technical_reviewer_id=item.technical_reviewed_by, actor_id=actor.id)
    _verify_report_snapshot(item)
    await _validate_report_live_source_provenance(db, item)
    if _has_pending_scope_reassessment(item.content or {}):
        raise HTTPException(409, "A corrected observation requires a fresh internal technical-scope assessment before report approval")
    approval_time = datetime.now(timezone.utc)
    signer_snapshot = _report_signer_snapshot(actor, decision="report_approval", captured_at=approval_time)
    item.status = "approved"
    item.approved_by = actor.id
    item.approved_at = approval_time
    if item.supersedes_report_id is not None:
        predecessor = await db.scalar(select(LaboratoryOptocouplerReport).where(LaboratoryOptocouplerReport.id == item.supersedes_report_id).with_for_update())
        if predecessor is None:
            raise HTTPException(404, "Predecessor report not found")
        if predecessor.status != "approved":
            raise HTTPException(409, "The predecessor report is no longer the active approved version")
        predecessor_digest = _verify_report_snapshot(predecessor)
        check_report_revision_snapshot_lineage(
            content=item.content or {}, predecessor_report_id=predecessor.id,
            predecessor_snapshot_sha256=predecessor_digest,
        )
        check_report_revision_observation_continuity(
            predecessor_content=predecessor.content or {},
            revision_content=item.content or {},
        )
        check_report_revision_predecessor(
            report_code=item.report_code, version=item.version,
            sample_id=item.sample_id, product_id=item.product_id,
            specification_revision=item.specification_revision,
            predecessor_report_code=predecessor.report_code,
            predecessor_version=predecessor.version,
            predecessor_sample_id=predecessor.sample_id,
            predecessor_product_id=predecessor.product_id,
            predecessor_specification_revision=predecessor.specification_revision,
        )
        predecessor.status = "superseded"
        await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_report.supersede", entity_type="laboratory_optocoupler_report", entity_id=str(predecessor.id), details={"superseded_by_report_id": item.id, "report_code": predecessor.report_code, "version": predecessor.version})
    await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_report.approve", entity_type="laboratory_optocoupler_report", entity_id=str(item.id), details={"report_code": item.report_code, "version": item.version, "supersedes_report_id": item.supersedes_report_id, "signer_snapshot": signer_snapshot})
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/{report_id}/reassess-technical-scope")
async def reassess_report_technical_scope(
    report_id: int,
    actor: Annotated[User, Depends(require_permission("reports.create"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Reassess corrected observations against the currently approved internal scope."""
    item = await _locked_report_or_404(db, report_id)
    if item.status != "draft" or item.supersedes_report_id is None:
        raise HTTPException(409, "Only a draft revision can receive a fresh technical-scope assessment")
    _verify_report_snapshot(item)
    content = json.loads(json.dumps(item.content or {}, ensure_ascii=False))
    assessment = content.get("technical_scope_assessment")
    if not isinstance(assessment, dict):
        raise HTTPException(409, "This report has no technical-scope assessment to reassess")
    pending = _scope_reassessment_rows(content)
    if not pending:
        raise HTTPException(409, "No corrected observation is awaiting reassessment")
    product = await db.get(ICProduct, item.product_id)
    if product is None:
        raise HTTPException(409, "The report product is unavailable for scope reassessment")
    scopes = list((await db.scalars(select(LaboratoryTechnicalScope).where(
        LaboratoryTechnicalScope.status == "active"
    ).with_for_update())).all())
    for row in pending:
        observation = next(entry for entry in content["observations"]
                            if entry.get("record_id") == row.get("record_id"))
        record = SimpleNamespace(
            test_stage=observation.get("test_stage", row.get("test_stage", "other")),
            parameter_code=observation.get("parameter_code"),
            method_document_id=observation.get("method_document_id"),
            method_version=observation.get("method_version"),
            unit=observation.get("unit"),
            measured_value=observation.get("measured_value"),
        )
        matches = [scope for scope in scopes if _technical_scope_covers_observation(
            scope=scope, product_family=product.device_family, test_stage=record.test_stage,
            parameter_code=record.parameter_code, method_document_id=record.method_document_id,
            method_version=record.method_version, unit=record.unit, measured_value=record.measured_value,
        )]
        row["covered"] = bool(matches)
        row["matched_scopes"] = [{
            "scope_id": scope.id, "scope_code": scope.scope_code, "revision": scope.revision,
            "test_item": scope.test_item, "facility": scope.facility,
            "measurement_uncertainty": scope.measurement_uncertainty,
            "decision_rule": scope.decision_rule,
        } for scope in matches]
        row["reassessment_required"] = False
        row["reassessed_at"] = datetime.now(timezone.utc).isoformat()
        row["reassessed_by"] = actor.id
    rows = assessment.get("observations", [])
    assessment["covered_record_count"] = sum(1 for row in rows if row.get("covered"))
    assessment["uncovered_record_count"] = len(rows) - assessment["covered_record_count"]
    assessment["assessment_status"] = "reassessed"
    assessment["reassessment_note"] = "Corrected observations were rechecked against active internal scopes at reassessment time."
    assessment["accreditation_claim"] = False
    _seal_report_content(content)
    item.content = content
    await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_report.scope_reassess",
        entity_type="laboratory_optocoupler_report", entity_id=str(item.id),
        details={"report_code": item.report_code, "version": item.version,
                 "reassessed_record_ids": [row.get("record_id") for row in pending],
                 "covered_record_count": assessment["covered_record_count"],
                 "uncovered_record_count": assessment["uncovered_record_count"]})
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
    candidate = await db.get(LaboratoryOptocouplerReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    # Keep the correction workflow's lock order: correction -> complaint -> report series.
    correction = await db.scalar(select(LaboratoryOptocouplerDataCorrection).where(
        LaboratoryOptocouplerDataCorrection.id == payload.correction_request_id
    ).with_for_update())
    if correction is None or correction.status != "approved":
        raise HTTPException(409, "A separately approved source-data correction is required before report revision")
    complaint = await db.scalar(select(LaboratoryComplaint).where(
        LaboratoryComplaint.id == correction.complaint_id
    ).with_for_update())
    if complaint is None:
        raise HTTPException(409, "The linked customer complaint is unavailable")
    series = list((await db.scalars(_locked_report_series_query(candidate.report_code))).all())
    original = _require_latest_approved_report(series, report_id)
    check_revision(status=original.status, reason=payload.reason)
    _verify_report_snapshot(original)
    # Revalidate the predecessor's live source records and retained import files
    # before applying a correction to a new report version.
    await _validate_report_live_source_provenance(db, original)
    if correction.report_id != original.id:
        raise HTTPException(422, "Correction request does not belong to the predecessor report")
    if complaint.laboratory_report_id != original.id or complaint.status not in {"response_approved", "response_sent", "closed"}:
        raise HTTPException(409, "The linked customer complaint must have completed investigation and independent response review")
    corrected_content = json.loads(json.dumps(original.content or {}, ensure_ascii=False))
    corrected_content["predecessor_snapshot_report_id"] = original.id
    corrected_content["predecessor_snapshot_sha256"] = _verify_report_snapshot(original)
    observations = corrected_content.get("observations", [])
    target = next((row for row in observations if row.get("record_id") == correction.test_record_id), None)
    if target is None:
        raise HTTPException(409, "The corrected source observation is missing from the predecessor snapshot")
    if (target.get("measured_value") != correction.previous_values.get("measured_value")
            or target.get("verdict") != correction.previous_values.get("verdict")):
        raise HTTPException(409, "The predecessor snapshot no longer matches the approved correction's original value and verdict")
    measured_value = correction.corrected_values.get("measured_value")
    if isinstance(measured_value, bool) or not isinstance(measured_value, (int, float)) or not math.isfinite(measured_value):
        raise HTTPException(422, "Approved corrected measurement must be a finite number")
    verdict = calculate_corrected_verdict(
        measured_value=measured_value,
        lower_limit=target.get("lower_limit"),
        upper_limit=target.get("upper_limit"),
    )
    target["measured_value"] = measured_value
    target["verdict"] = verdict
    target["correction"] = {
        "correction_request_id": correction.id,
        "reason": correction.reason,
        "approved_by": correction.reviewed_by,
        "approved_at": correction.reviewed_at.isoformat() if correction.reviewed_at else None,
        "evidence_reference": correction.evidence_reference,
        "review_notes": correction.review_notes,
        "corrected_measured_value": measured_value,
        "complaint_id": complaint.id,
        "original_measured_value": correction.previous_values.get("measured_value"),
    }
    corrected_content["pass_count"] = sum(row.get("verdict") == "pass" for row in observations)
    corrected_content["fail_count"] = sum(row.get("verdict") == "fail" for row in observations)
    corrected_content["correction_history"] = list(corrected_content.get("correction_history", [])) + [{
        "correction_request_id": correction.id,
        "complaint_id": complaint.id,
        "test_record_id": correction.test_record_id,
        "reason": correction.reason,
        "evidence_reference": correction.evidence_reference,
        "review_notes": correction.review_notes,
        "original_measured_value": correction.previous_values.get("measured_value"),
        "corrected_measured_value": measured_value,
        "reviewed_by": correction.reviewed_by,
        "reviewed_at": correction.reviewed_at.isoformat() if correction.reviewed_at else None,
    }]
    _invalidate_corrected_scope_assessment(corrected_content, correction.test_record_id)
    _seal_report_content(corrected_content)
    item = LaboratoryOptocouplerReport(
        report_code=original.report_code, version=original.version + 1,
        sample_id=original.sample_id, product_id=original.product_id,
        specification_revision=original.specification_revision,
        status="draft", content=corrected_content, revision_reason=payload.reason,
        supersedes_report_id=original.id, created_by=actor.id,
    )
    db.add(item)
    try:
        await db.flush()
        await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_report.revision.create",
            entity_type="laboratory_optocoupler_report", entity_id=str(item.id),
            details={"report_code": item.report_code, "version": item.version,
                     "supersedes_report_id": original.id, "reason": payload.reason,
                     "correction_request_id": correction.id, "complaint_id": complaint.id})
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(409, "This report already has a concurrent revision; refresh the report series before retrying") from exc
    await db.refresh(item)
    return item



def calculate_corrected_verdict(*, measured_value: float, lower_limit: float | None, upper_limit: float | None) -> str:
    if isinstance(measured_value, bool) or not isinstance(measured_value, (int, float)) or not math.isfinite(measured_value):
        raise HTTPException(422, "Corrected measurement must be a finite number")
    if lower_limit is None and upper_limit is None:
        raise HTTPException(409, "The report snapshot has no acceptance limits; corrected result cannot be judged")
    for label, limit in (("lower", lower_limit), ("upper", upper_limit)):
        if limit is not None and (isinstance(limit, bool) or not isinstance(limit, (int, float)) or not math.isfinite(limit)):
            raise HTTPException(409, f"The report snapshot {label} acceptance limit is invalid")
    if lower_limit is not None and upper_limit is not None and lower_limit > upper_limit:
        raise HTTPException(409, "The report snapshot acceptance limit range is invalid")
    if lower_limit is not None and measured_value < lower_limit:
        return "fail"
    if upper_limit is not None and measured_value > upper_limit:
        return "fail"
    return "pass"


def check_report_pdf_export(*, status: str) -> None:
    """Only an approved, current report may be exported as a fresh PDF."""
    if status != "approved":
        raise HTTPException(409, "Only an approved current report can be exported as a fresh PDF; use the retained delivery archive for historical copies")


def check_replacement_delivery(*, report_status: str, supersedes_report_id: int | None,
                               replaces_delivery_id: int | None, predecessor_delivery_report_id: int | None,
                               old_recipient_name: str | None, new_recipient_name: str,
                               old_recipient_email: str | None, new_recipient_email: str | None,
                               already_replaced: bool) -> None:
    if report_status != "approved":
        raise HTTPException(409, "Only approved reports can be delivered to customers")
    if supersedes_report_id is not None:
        if replaces_delivery_id is None:
            raise HTTPException(422, "A replacement report delivery must reference the exact predecessor delivery being replaced")
        if predecessor_delivery_report_id != supersedes_report_id:
            raise HTTPException(422, "The predecessor delivery does not belong to the report being superseded")
        if (old_recipient_name or "").strip().casefold() != new_recipient_name.strip().casefold():
            raise HTTPException(422, "Replacement report recipient must match the predecessor delivery recipient")
        if (old_recipient_email or "").strip().casefold() != (new_recipient_email or "").strip().casefold():
            raise HTTPException(422, "Replacement report recipient email must match the predecessor delivery")
        if already_replaced:
            raise HTTPException(409, "This predecessor delivery already has a replacement delivery")
    elif replaces_delivery_id is not None:
        raise HTTPException(422, "Only a revised report can replace a predecessor delivery")


def check_report_recall(*, status: str, created_by: int, technical_reviewer_id: int | None,
                       approver_id: int | None, actor_id: int, reason: str,
                       has_delivery: bool) -> None:
    if status not in {"approved", "superseded"}:
        raise HTTPException(409, "Only an issued report can be recalled")
    if not has_delivery:
        raise HTTPException(409, "A report must have a recorded customer delivery before it can be recalled")
    if actor_id in {created_by, technical_reviewer_id, approver_id}:
        raise HTTPException(403, "The report author, technical reviewer and approver cannot recall this report")
    if len(reason.strip()) < 10:
        raise HTTPException(422, "A specific report recall reason is required")


def check_notice_contact(*, channel: str, recipient_email: str | None) -> None:
    if channel == "email" and not (recipient_email or "").strip():
        raise HTTPException(422, "An email address must be present on the original delivery before an email recall notice can be recorded")


def check_notice_recipient(*, original_recipient_name: str, original_recipient_email: str | None,
                           replacement_recipient_name: str, replacement_recipient_email: str | None) -> None:
    if (original_recipient_name or "").strip().casefold() != (replacement_recipient_name or "").strip().casefold():
        raise HTTPException(422, "The replacement delivery must target the same customer recipient as the original delivery")
    if (original_recipient_email or "").strip().casefold() != (replacement_recipient_email or "").strip().casefold():
        raise HTTPException(422, "The replacement delivery email must match the original customer delivery")


def check_report_business_identity(*, original_content: dict, replacement_content: dict) -> None:
    for section, field in (("customer", "id"), ("sample", "id"), ("product", "id")):
        original_value = (original_content.get(section) or {}).get(field)
        replacement_value = (replacement_content.get(section) or {}).get(field)
        if original_value is None or replacement_value is None or original_value != replacement_value:
            raise HTTPException(422, f"Replacement report {section} identity does not match the original report")


def check_supersession_report_series(*, original_report_code: str, replacement_report_code: str) -> None:
    if original_report_code != replacement_report_code:
        raise HTTPException(422, "Original and replacement reports must belong to the same report series")


def check_supersession_notice(*, original_status: str, replacement_status: str,
                              original_report_id: int, replacement_predecessor_id: int | None,
                              original_report_code: str, replacement_report_code: str,
                              original_delivery_report_id: int | None,
                              replacement_delivery_exists: bool,
                              replacement_delivery_predecessor_id: int | None,
                              original_delivery_id: int,
                              notice_exists: bool) -> None:
    if original_status != "superseded" or replacement_status != "approved":
        raise HTTPException(409, "The predecessor must be superseded and its replacement report approved")
    if replacement_predecessor_id != original_report_id or replacement_report_code != original_report_code:
        raise HTTPException(422, "Replacement report must be the approved next version of this report")
    if original_delivery_report_id != original_report_id:
        raise HTTPException(422, "Original delivery does not belong to the superseded report")
    if not replacement_delivery_exists:
        raise HTTPException(409, "The replacement report must first be delivered to this exact customer recipient")
    if replacement_delivery_predecessor_id != original_delivery_id:
        raise HTTPException(422, "The replacement delivery must explicitly replace this exact original delivery")
    if notice_exists:
        raise HTTPException(409, "A customer supersession notice is already recorded for this original delivery")



def _validate_method_revalidation_evidence(*, validation, method_document_id: int,
                                           method_version: str, product_family: str,
                                           test_stage: str) -> dict[str, Any]:
    """Require an independently approved validation for the exact revised method and use."""
    if validation is None:
        raise HTTPException(409, "The revised method requires an approved validation record for this product family and test stage before report preparation")
    if (
        validation.method_document_id != method_document_id
        or validation.method_version != method_version
        or validation.product_family.strip().casefold() != product_family.strip().casefold()
        or validation.test_stage.strip().casefold() != test_stage.strip().casefold()
        or validation.activity_type != "validation"
        or validation.status != "approved"
        or not validation.evidence_references
        or not validation.reviewed_by
        or not validation.reviewed_at
    ):
        raise HTTPException(409, "The method validation evidence is not approved or does not match the exact revised method, product family and test stage")
    return {
        "validation_id": validation.id,
        "validation_code": validation.validation_code,
        "method_document_id": validation.method_document_id,
        "method_version": validation.method_version,
        "activity_type": validation.activity_type,
        "product_family": validation.product_family,
        "test_stage": validation.test_stage,
        "reviewed_by": validation.reviewed_by,
        "reviewed_at": validation.reviewed_at.isoformat(),
        "evidence_references": list(validation.evidence_references),
        "conclusion": validation.conclusion,
    }

def _method_change_report_follow_up(*, assessment_status: str, disposition: str | None,
                                      report_status: str, delivery_count: int,
                                      missing_notice_count: int) -> str:
    """Translate a reviewed method disposition into explicit report/customer actions."""
    if assessment_status != "approved" or disposition is None:
        return "hold_customer_delivery_pending_method_impact_resolution"
    if disposition == "no_impact":
        return "none_required_by_method_impact"
    if disposition == "withdraw_method":
        if delivery_count and report_status != "recalled":
            return "recall_report_required_before_customer_notice"
        if delivery_count and missing_notice_count:
            return "customer_recall_notice_required"
        if delivery_count:
            return "customer_recall_notice_recorded_verify_closure"
        return "withdraw_or_cancel_unissued_report"
    if disposition == "retest_required":
        if delivery_count and report_status != "recalled":
            return "recall_report_required_before_retest_and_customer_notice"
        if delivery_count and missing_notice_count:
            return "retest_and_customer_recall_notice_required"
        if delivery_count:
            return "retest_required_customer_notice_recorded_verify_closure"
        return "retest_required_hold_report"
    if disposition == "revalidation_required":
        if delivery_count and report_status != "recalled":
            return "recall_report_required_before_method_revalidation_and_notice"
        if delivery_count and missing_notice_count:
            return "method_revalidation_and_customer_notice_review_required"
        if delivery_count:
            return "method_revalidation_customer_notice_recorded_verify_closure"
        return "method_revalidation_required_hold_report"
    return "manual_quality_review_required"

@router.get("/method-change-impacts/{assessment_id}/customer-follow-up")
async def list_method_change_customer_follow_up(
    assessment_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Show issued customer reports and delivery notices affected by a controlled method change."""
    assessment = await db.get(MethodChangeImpactAssessment, assessment_id)
    if assessment is None:
        raise HTTPException(404, "Method change impact assessment not found")
    reports = list((await db.scalars(
        select(LaboratoryOptocouplerReport).order_by(LaboratoryOptocouplerReport.id)
    )).all())
    affected = []
    for report in reports:
        observations = (report.content or {}).get("observations", [])
        matched = [
            row for row in observations
            if isinstance(row, dict)
            and row.get("method_document_id") == assessment.method_document_id
            and row.get("method_version") == assessment.from_version
        ] if isinstance(observations, list) else []
        if not matched:
            continue
        deliveries = list((await db.scalars(
            select(LaboratoryOptocouplerReportDelivery).where(
                LaboratoryOptocouplerReportDelivery.report_id == report.id
            ).order_by(LaboratoryOptocouplerReportDelivery.delivered_at, LaboratoryOptocouplerReportDelivery.id)
        )).all())
        delivery_ids = [row.id for row in deliveries]
        notices = []
        if delivery_ids:
            notices = list((await db.scalars(
                select(LaboratoryOptocouplerReportNotice).where(
                    LaboratoryOptocouplerReportNotice.original_delivery_id.in_(delivery_ids),
                    LaboratoryOptocouplerReportNotice.notice_type.in_(["recalled", "superseded"]),
                ).order_by(LaboratoryOptocouplerReportNotice.id)
            )).all())
        notices_by_delivery: dict[int, list[Any]] = {}
        for notice in notices:
            notices_by_delivery.setdefault(notice.original_delivery_id, []).append(notice)
        follow_up_events = []
        notice_ids = [notice.id for notice in notices if notice.notice_type == "superseded"]
        if notice_ids:
            follow_up_events = list((await db.scalars(
                select(LaboratoryOptocouplerReportNoticeFollowUpEvent).where(
                    LaboratoryOptocouplerReportNoticeFollowUpEvent.notice_id.in_(notice_ids)
                ).order_by(LaboratoryOptocouplerReportNoticeFollowUpEvent.id)
            )).all())
        events_by_notice: dict[int, list[Any]] = {}
        for event in follow_up_events:
            events_by_notice.setdefault(event.notice_id, []).append(event)
        replacement_deliveries = []
        if delivery_ids:
            replacement_deliveries = list((await db.scalars(
                select(LaboratoryOptocouplerReportDelivery).where(
                    LaboratoryOptocouplerReportDelivery.replaces_delivery_id.in_(delivery_ids)
                ).order_by(LaboratoryOptocouplerReportDelivery.id)
            )).all())
        replacements_by_original_delivery = {
            row.replaces_delivery_id: row for row in replacement_deliveries
        }
        reports_by_id = {row.id: row for row in reports}
        delivery_rows = []
        for delivery in deliveries:
            delivery_notices = notices_by_delivery.get(delivery.id, [])
            recall_recorded = any(notice.notice_type == "recalled" for notice in delivery_notices)
            supersession_recorded = any(notice.notice_type == "superseded" for notice in delivery_notices)
            replacement_delivery = replacements_by_original_delivery.get(delivery.id)
            replacement_report = reports_by_id.get(replacement_delivery.report_id) if replacement_delivery else None
            if not recall_recorded:
                replacement_follow_up = "recall_notice_required_for_original_delivery"
            elif replacement_delivery is None:
                replacement_follow_up = "replacement_delivery_required"
            elif replacement_report is None or replacement_report.status != "approved":
                replacement_follow_up = "replacement_report_approval_or_integrity_review_required"
            elif not supersession_recorded:
                replacement_follow_up = "customer_supersession_notice_required"
            else:
                supersession_notice = next(
                    notice for notice in delivery_notices if notice.notice_type == "superseded"
                )
                response_status, response_deadline, response_event = _notice_follow_up_state(
                    events_by_notice.get(supersession_notice.id, []), datetime.now(timezone.utc)
                )
                replacement_follow_up = _customer_replacement_follow_up_label(response_status)
            if supersession_recorded:
                supersession_notice = next(
                    notice for notice in delivery_notices if notice.notice_type == "superseded"
                )
                response_status, response_deadline, response_event = _notice_follow_up_state(
                    events_by_notice.get(supersession_notice.id, []), datetime.now(timezone.utc)
                )
            else:
                response_status, response_deadline, response_event = "not_applicable", None, None
            delivery_rows.append({
                "delivery_id": delivery.id,
                "channel": delivery.channel,
                "recipient_name": delivery.recipient_name,
                "recipient_email": delivery.recipient_email,
                "delivered_at": delivery.delivered_at,
                "notices": [{
                    "notice_id": notice.id,
                    "notice_type": notice.notice_type,
                    "notified_at": notice.notified_at,
                    "evidence_reference": notice.evidence_reference,
                } for notice in delivery_notices],
                "recall_notice_recorded": recall_recorded,
                "supersession_notice_recorded": supersession_recorded,
                "replacement_delivery_id": replacement_delivery.id if replacement_delivery else None,
                "replacement_report_id": replacement_report.id if replacement_report else None,
                "replacement_report_version": replacement_report.version if replacement_report else None,
                "replacement_report_status": replacement_report.status if replacement_report else None,
                "replacement_follow_up_status": replacement_follow_up,
                "customer_response_status": response_status,
                "customer_response_due_at": response_deadline.response_due_at if response_deadline else None,
                "customer_response_event_id": response_event.id if response_event else None,
                "customer_response_evidence_reference": response_event.evidence_reference if response_event else None,
            })
        disposition = assessment.proposed_disposition if assessment.status == "approved" else None
        # An adverse method disposition requires an explicit recall notice for
        # each delivered copy; a supersession notice alone is not proof of recall.
        missing_notice_count = sum(
            1 for row in delivery_rows
            if not any(notice["notice_type"] == "recalled" for notice in row["notices"])
        )
        follow_up = _method_change_report_follow_up(
            assessment_status=assessment.status,
            disposition=disposition,
            report_status=report.status,
            delivery_count=len(deliveries),
            missing_notice_count=missing_notice_count,
        )
        affected.append({
            "report_id": report.id,
            "report_code": report.report_code,
            "version": report.version,
            "report_status": report.status,
            "affected_test_record_ids": sorted(
                row.get("record_id") for row in matched
                if isinstance(row.get("record_id"), int) and not isinstance(row.get("record_id"), bool)
            ),
            "delivery_count": len(deliveries),
            "deliveries": delivery_rows,
            "follow_up_status": follow_up,
        })
    return {
        "assessment_id": assessment.id,
        "change_code": assessment.change_code,
        "method_document_id": assessment.method_document_id,
        "from_version": assessment.from_version,
        "to_version": assessment.to_version,
        "assessment_status": assessment.status,
        "disposition": assessment.proposed_disposition,
        "affected_customer_report_count": len(affected),
        "reports": affected,
        "disclaimer": "This is a traceability worklist, not an automatic recall or customer notification. Complete required recall or supersession workflows and retain evidence.",
    }


@router.post("/{report_id}/deliveries", status_code=201)
async def record_report_delivery(
    report_id: int,
    payload: ReportDeliveryCreate,
    actor: Annotated[User, Depends(require_permission("reports.deliver"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(LaboratoryOptocouplerReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    # Match correction review lock order: correction before report series.
    await _assert_no_unapplied_approved_correction(db, candidate.id)
    # Match method-change review lock order: methods/assessments before report series.
    await _validate_report_current_method_impacts(db, candidate.content or {})
    await _validate_report_calibration_quality_gate(db, report_id, candidate.content or {})
    series = list((await db.scalars(_locked_report_series_query(candidate.report_code))).all())
    report = _require_latest_approved_report(series, report_id)
    await _assert_no_pending_report_revision(db, report.id)
    await _assert_report_not_restricted(db, report.id, getattr(report, "content", None) or {})
    snapshot_digest = _verify_report_snapshot(report)
    pdf_content = build_report_pdf(report)
    pdf_digest = hashlib.sha256(pdf_content).hexdigest()
    if payload.channel == "email" and not payload.recipient_email:
        raise HTTPException(422, "An email address is required for email delivery")
    old_delivery = await db.get(
        LaboratoryOptocouplerReportDelivery, payload.replaces_delivery_id, with_for_update=True
    ) if payload.replaces_delivery_id else None
    existing_replacement = False
    if old_delivery is not None:
        predecessor_report = await db.scalar(select(LaboratoryOptocouplerReport).where(
            LaboratoryOptocouplerReport.id == old_delivery.report_id
        ).with_for_update())
        if predecessor_report is None:
            raise HTTPException(409, "The predecessor report for this delivery is missing")
        await _verified_delivery_artifact(db, old_delivery, predecessor_report)
        existing_replacement = await db.scalar(select(LaboratoryOptocouplerReportDelivery.id).where(
            LaboratoryOptocouplerReportDelivery.replaces_delivery_id == old_delivery.id
        ).limit(1)) is not None
    check_replacement_delivery(
        report_status=report.status, supersedes_report_id=report.supersedes_report_id,
        replaces_delivery_id=payload.replaces_delivery_id,
        predecessor_delivery_report_id=old_delivery.report_id if old_delivery else None,
        old_recipient_name=old_delivery.recipient_name if old_delivery else None,
        new_recipient_name=payload.recipient_name,
        old_recipient_email=old_delivery.recipient_email if old_delivery else None,
        new_recipient_email=payload.recipient_email, already_replaced=existing_replacement,
    )
    item = LaboratoryOptocouplerReportDelivery(
        report_id=report.id,
        channel=payload.channel,
        recipient_name=payload.recipient_name,
        recipient_email=payload.recipient_email,
        delivered_at=datetime.now(timezone.utc),
        evidence_reference=payload.evidence_reference,
        notes=payload.notes,
        delivered_by=actor.id,
        replaces_delivery_id=payload.replaces_delivery_id,
    )
    db.add(item)
    await db.flush()
    artifact = LaboratoryOptocouplerReportArtifact(
        delivery_id=item.id, report_id=report.id,
        snapshot_sha256=snapshot_digest, pdf_sha256=pdf_digest,
        pdf_content=pdf_content,
    )
    db.add(artifact)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id,
        action="laboratory.optocoupler_report.deliver",
        entity_type="laboratory_optocoupler_report",
        entity_id=str(report.id),
        details={
            "report_code": report.report_code, "version": report.version,
            "delivery_id": item.id, "channel": item.channel,
            "recipient_name": item.recipient_name,
            "recipient_email": item.recipient_email,
            "evidence_reference": item.evidence_reference,
            "replaces_delivery_id": item.replaces_delivery_id,
            "artifact_id": artifact.id, "snapshot_sha256": snapshot_digest,
            "pdf_sha256": pdf_digest,
        },
    )
    await db.commit()
    await db.refresh(item)
    return item


class ReportRecallCreate(BaseModel):
    reason: str = Field(min_length=10, max_length=2000)

    @field_validator("reason")
    @classmethod
    def meaningful_recall_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 10:
            raise ValueError("A specific report recall reason is required")
        return value


class ReportRecallNoticeCreate(BaseModel):
    @field_validator("original_delivery_id", mode="before")
    @classmethod
    def reject_boolean_original_delivery_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("original_delivery_id must be an integer, not a boolean")
        return value

    original_delivery_id: int = Field(gt=0)
    channel: str
    evidence_reference: str = Field(min_length=3, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("channel")
    @classmethod
    def valid_recall_channel(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"email", "portal", "physical"}:
            raise ValueError("Recall notice channel must be email, portal or physical")
        return value

    @field_validator("evidence_reference")
    @classmethod
    def meaningful_recall_evidence(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("Traceable recall notice evidence must contain at least 3 non-whitespace characters")
        return value


class ReportSupersessionNoticeCreate(BaseModel):
    @field_validator("replacement_report_id", "original_delivery_id", "replacement_delivery_id", mode="before")
    @classmethod
    def reject_boolean_supersession_ids(cls, value):
        if isinstance(value, bool):
            raise ValueError("Supersession identifiers must be integers, not booleans")
        return value

    replacement_report_id: int = Field(gt=0)
    original_delivery_id: int = Field(gt=0)
    replacement_delivery_id: int = Field(gt=0)
    notice_type: str = "superseded"
    channel: str
    evidence_reference: str = Field(min_length=3, max_length=1000)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("notice_type")
    @classmethod
    def valid_notice_type(cls, value: str) -> str:
        value = value.strip().lower()
        if value != "superseded":
            raise ValueError("Supersession endpoint only accepts notice_type='superseded'; use the recall-notices endpoint for recalls")
        return value

    @field_validator("channel")
    @classmethod
    def valid_notice_channel(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"email", "portal", "physical"}:
            raise ValueError("Notice channel must be email, portal or physical")
        return value

    @field_validator("evidence_reference")
    @classmethod
    def required_notice_evidence(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("A traceable customer notice evidence reference must contain at least 3 non-whitespace characters")
        return value


class ReportNoticeFollowUpEventCreate(BaseModel):
    event_type: str
    response_due_at: datetime | None = None
    evidence_reference: str | None = Field(default=None, max_length=1000)
    notes: str = Field(min_length=10, max_length=2000)

    @field_validator("event_type")
    @classmethod
    def valid_follow_up_event_type(cls, value: str) -> str:
        value = value.strip().lower()
        if value not in {"opened", "acknowledged", "disputed", "escalated"}:
            raise ValueError("Follow-up event must be opened, acknowledged, disputed or escalated")
        return value

    @field_validator("evidence_reference")
    @classmethod
    def trim_follow_up_evidence(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        return value or None

    @model_validator(mode="after")
    def validate_follow_up_event_payload(self):
        if self.event_type == "opened":
            if self.response_due_at is None or self.response_due_at.tzinfo is None:
                raise ValueError("Opening follow-up requires a timezone-aware response deadline")
            if self.evidence_reference is not None:
                raise ValueError("An opening event must not contain customer response evidence")
        elif self.event_type == "escalated":
            if self.response_due_at is not None:
                raise ValueError("Escalation events cannot change the original response deadline")
            if not self.evidence_reference:
                raise ValueError("Escalation requires a traceable internal escalation reference")
        else:
            if self.response_due_at is not None:
                raise ValueError("Customer response events cannot change the original response deadline")
            if not self.evidence_reference:
                raise ValueError("Acknowledgement or dispute requires traceable customer evidence")
        return self



class ReportDisputeQualityLinkCreate(BaseModel):
    @field_validator("complaint_id", "nonconformity_id", "capa_action_id", mode="before")
    @classmethod
    def reject_boolean_quality_link_ids(cls, value):
        if isinstance(value, bool):
            raise ValueError("Quality linkage identifiers must be integers, not booleans")
        return value

    complaint_id: int = Field(gt=0)
    nonconformity_id: int | None = Field(default=None, gt=0)
    capa_action_id: int | None = Field(default=None, gt=0)
    linkage_reason: str = Field(min_length=10, max_length=4000)

    @field_validator("linkage_reason")
    @classmethod
    def trim_linkage_reason(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 10:
            raise ValueError("A substantive quality linkage reason is required")
        return value



def _complaint_event_history_integrity(
    *, complaints: list[Any], events: list[Any],
) -> list[dict[str, Any]]:
    """Validate append-only complaint status history against each current record."""
    by_complaint: dict[int, list[Any]] = {}
    for event in events:
        by_complaint.setdefault(event.complaint_id, []).append(event)
    warnings: list[dict[str, Any]] = []
    for complaint in complaints:
        history = sorted(
            by_complaint.get(complaint.id, []),
            key=lambda item: (item.occurred_at, item.id),
        )
        if complaint.status == "closed":
            if complaint.closed_at is None or complaint.closed_by is None or not any(
                item.action == "closed" for item in history
            ):
                warnings.append({
                    "code": "complaint_closed_metadata_incomplete",
                    "complaint_id": complaint.id,
                })
            latest_close = next(
                (item for item in reversed(history) if item.action == "closed"),
                None,
            )
            latest_close_actor = (
                getattr(latest_close, "actor_user_id", None)
                if latest_close is not None else None
            )
            if (
                latest_close is not None
                and complaint.closed_by is not None
                and latest_close_actor is not None
                and latest_close_actor != complaint.closed_by
            ):
                warnings.append({
                    "code": "complaint_closed_actor_mismatch",
                    "complaint_id": complaint.id,
                    "event_id": latest_close.id,
                    "event_actor_user_id": latest_close_actor,
                    "closed_by": complaint.closed_by,
                })
        elif complaint.closed_at is not None or complaint.closed_by is not None:
            warnings.append({
                "code": "complaint_open_with_stale_closure_metadata",
                "complaint_id": complaint.id,
            })
        if not history:
            warnings.append({
                "code": "complaint_event_history_missing",
                "complaint_id": complaint.id,
            })
            continue
        first = history[0]
        if first.action != "received" or first.from_status not in {"", None} or first.to_status != "received":
            warnings.append({
                "code": "complaint_event_history_invalid_origin",
                "complaint_id": complaint.id,
                "event_id": first.id,
            })
        for previous, current in zip(history, history[1:]):
            if current.from_status != previous.to_status:
                warnings.append({
                    "code": "complaint_event_status_chain_broken",
                    "complaint_id": complaint.id,
                    "event_id": current.id,
                    "previous_event_id": previous.id,
                    "expected_from_status": previous.to_status,
                    "actual_from_status": current.from_status,
                })
        if history[-1].to_status != complaint.status:
            warnings.append({
                "code": "complaint_event_current_status_mismatch",
                "complaint_id": complaint.id,
                "event_id": history[-1].id,
                "event_status": history[-1].to_status,
                "current_status": complaint.status,
            })
    return warnings



def _complaint_event_audit_integrity(
    *, complaints: list[Any], events: list[Any], audit_logs: list[Any],
) -> list[dict[str, Any]]:
    """Cross-check immutable complaint workflow events against central audit records."""
    complaint_by_id = {item.id: item for item in complaints}
    complaint_ids = set(complaint_by_id)
    events_by_complaint: dict[int, list[Any]] = {}
    audits_by_complaint: dict[int, list[Any]] = {}
    for event in events:
        events_by_complaint.setdefault(event.complaint_id, []).append(event)
    for audit in audit_logs:
        try:
            complaint_id = int(audit.entity_id)
        except (TypeError, ValueError):
            continue
        if audit.entity_type == "laboratory_complaint" and complaint_id in complaint_ids:
            audits_by_complaint.setdefault(complaint_id, []).append(audit)

    warnings: list[dict[str, Any]] = []

    def audit_mismatches(event: Any, audit: Any) -> list[str]:
        details = audit.details if isinstance(audit.details, dict) else {}
        mismatches = []
        if audit.actor_user_id != event.actor_user_id:
            mismatches.append("actor_user_id")
        if details.get("from_status") != event.from_status:
            mismatches.append("from_status")
        if details.get("to_status") != event.to_status:
            mismatches.append("to_status")
        if hasattr(event, "notes") and details.get("notes") != event.notes:
            mismatches.append("notes")
        complaint = complaint_by_id.get(event.complaint_id)
        if (
            complaint is not None
            and hasattr(complaint, "complaint_code")
            and details.get("complaint_code") != complaint.complaint_code
        ):
            mismatches.append("complaint_code")
        return mismatches

    for complaint_id in sorted(complaint_ids):
        ordered_events = sorted(
            events_by_complaint.get(complaint_id, []),
            key=lambda item: (
                getattr(item, "occurred_at", None) or datetime.min.replace(tzinfo=timezone.utc),
                getattr(item, "id", 0),
            ),
        )
        unused_audits = sorted(
            audits_by_complaint.get(complaint_id, []),
            key=lambda audit: (
                getattr(audit, "created_at", None) or datetime.min.replace(tzinfo=timezone.utc),
                getattr(audit, "id", 0),
            ),
        )
        unmatched_events = []

        # First reserve exact matches for every event so an earlier mismatch
        # cannot consume an audit row that exactly belongs to a later event.
        for event in ordered_events:
            expected_action = f"laboratory.complaint.{event.action}"
            exact = next((
                audit for audit in unused_audits
                if audit.action == expected_action
                and not audit_mismatches(event, audit)
            ), None)
            if exact is None:
                unmatched_events.append(event)
            else:
                unused_audits.remove(exact)

        # Remaining same-action rows can explain a mismatch; leftovers are
        # reported as missing event records or orphan audit records.
        for event in unmatched_events:
            expected_action = f"laboratory.complaint.{event.action}"
            candidate = next((
                audit for audit in unused_audits
                if audit.action == expected_action
            ), None)
            if candidate is None:
                warnings.append({
                    "code": "complaint_event_audit_record_missing",
                    "complaint_id": complaint_id,
                    "event_id": event.id,
                    "expected_action": expected_action,
                })
                continue
            unused_audits.remove(candidate)
            warnings.append({
                "code": "complaint_event_audit_record_mismatch",
                "complaint_id": complaint_id,
                "event_id": event.id,
                "audit_log_id": candidate.id,
                "mismatched_fields": audit_mismatches(event, candidate),
            })

        for audit in unused_audits:
            warnings.append({
                "code": "complaint_event_audit_without_event",
                "complaint_id": complaint_id,
                "audit_log_id": audit.id,
                "action": audit.action,
            })
    return warnings

def _complaint_quality_link_integrity(*, dispute_links: list[Any],
                                       complaint_nonconformity_pairs: set[tuple[int, int]]) -> list[dict[str, Any]]:
    """Report missing complaint/NCR history and duplicate dispute-quality associations."""
    warnings = []
    links_by_event: dict[int, list[Any]] = {}
    for link in dispute_links:
        follow_up_event_id = getattr(link, "follow_up_event_id", None)
        if follow_up_event_id is not None:
            links_by_event.setdefault(follow_up_event_id, []).append(link)
        if link.nonconformity_id is not None:
            pair = (link.complaint_id, link.nonconformity_id)
            if pair not in complaint_nonconformity_pairs:
                warnings.append({
                    "code": "complaint_nonconformity_link_missing",
                    "complaint_id": link.complaint_id,
                    "nonconformity_id": link.nonconformity_id,
                    "quality_link_id": link.id,
                })
    for event_id, grouped in sorted(links_by_event.items()):
        if len(grouped) > 1:
            warnings.append({
                "code": "duplicate_dispute_quality_links_for_event",
                "follow_up_event_id": event_id,
                "quality_link_ids": sorted(item.id for item in grouped),
            })
    return warnings


def check_dispute_quality_link(*, event_type: str, complaint_status: str, complaint_report_id: int | None,
                               notice_report_id: int, complaint_customer_id: int,
                               report_customer_id: int, complaint_sample_id: int | None,
                               report_sample_id: int, nonconformity_sample_id: int | None,
                               nonconformity_status: str | None, nonconformity_id: int | None, capa_nonconformity_id: int | None,
                               capa_action_id: int | None, complaint_report_code: str | None = None,
                               notice_report_code: str | None = None) -> None:
    if event_type != "disputed":
        raise HTTPException(409, "Only a recorded customer dispute can be linked to quality records")
    if complaint_status == "closed":
        raise HTTPException(409, "A customer dispute cannot be linked to an already closed complaint")
    same_report_series = (
        complaint_report_code == notice_report_code
        if complaint_report_code is not None and notice_report_code is not None
        else complaint_report_id == notice_report_id
    )
    if not same_report_series or complaint_customer_id != report_customer_id:
        raise HTTPException(422, "Complaint must reference the same report version series and customer as the dispute")
    if complaint_sample_id is not None and complaint_sample_id != report_sample_id:
        raise HTTPException(422, "Complaint sample does not match the disputed report")
    if nonconformity_id is not None and nonconformity_sample_id != report_sample_id:
        raise HTTPException(422, "Linked nonconformity must concern the disputed report sample")
    if nonconformity_id is not None and nonconformity_status == "closed":
        raise HTTPException(409, "A closed nonconformity cannot be reused for a new customer dispute; assess and reopen through the controlled quality process")
    if capa_action_id is not None and (
        nonconformity_id is None or capa_nonconformity_id != nonconformity_id
    ):
        raise HTTPException(422, "CAPA action must belong to the linked nonconformity")

def check_notice_follow_up_transition(*, current_status: str, event_type: str,
                                      response_due_at: datetime | None,
                                      evidence_reference: str | None, notes: str,
                                      now: datetime | None = None) -> None:
    if len((notes or "").strip()) < 10:
        raise HTTPException(422, "Substantive follow-up notes of at least 10 characters are required")
    if event_type == "opened":
        current_time = now or datetime.now(timezone.utc)
        if current_time.tzinfo is None or current_time.utcoffset() is None:
            raise HTTPException(422, "The follow-up opening time must be timezone-aware")
        if (current_status != "not_opened" or response_due_at is None
                or response_due_at.tzinfo is None or response_due_at.utcoffset() is None):
            raise HTTPException(409, "Follow-up can be opened once with a timezone-aware response deadline")
        if response_due_at <= current_time:
            raise HTTPException(422, "The customer response deadline must be in the future")
        if evidence_reference:
            raise HTTPException(422, "Opening follow-up cannot claim customer response evidence")
        return
    if event_type == "escalated":
        if current_status != "overdue":
            raise HTTPException(409, "Customer notice can only be escalated after its response deadline is overdue")
        if response_due_at is not None or len((evidence_reference or "").strip()) < 5:
            raise HTTPException(422, "Escalation requires a traceable internal escalation reference and cannot alter the original deadline")
        return
    if event_type not in {"acknowledged", "disputed"}:
        raise HTTPException(422, "Unsupported customer follow-up event")
    if current_status not in {"pending", "overdue", "escalated"}:
        raise HTTPException(409, "Customer response can only be recorded while follow-up is pending, overdue or escalated")
    if response_due_at is not None or len((evidence_reference or "").strip()) < 5:
        raise HTTPException(422, "Customer response requires evidence and cannot alter the original deadline")


@router.post("/{report_id}/recall", status_code=200)
async def recall_report(
    report_id: int,
    payload: ReportRecallCreate,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(LaboratoryOptocouplerReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    series = list((await db.scalars(_locked_report_series_query(candidate.report_code))).all())
    report = next((row for row in series if row.id == report_id), None)
    if report is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    has_delivery = await db.scalar(select(LaboratoryOptocouplerReportDelivery.id).where(
        LaboratoryOptocouplerReportDelivery.report_id == report.id
    ).limit(1)) is not None
    check_report_recall(
        status=report.status, created_by=report.created_by,
        technical_reviewer_id=report.technical_reviewed_by,
        approver_id=report.approved_by, actor_id=actor.id, reason=payload.reason,
        has_delivery=has_delivery,
    )
    report.status = "recalled"
    report.recall_reason = payload.reason
    await write_audit(
        db, actor_user_id=actor.id, action="laboratory.optocoupler_report.recall",
        entity_type="laboratory_optocoupler_report", entity_id=str(report.id),
        details={"report_code": report.report_code, "version": report.version, "reason": payload.reason},
    )
    await db.commit()
    await db.refresh(report)
    return report


@router.post("/{report_id}/recall-notices", status_code=201)
async def record_report_recall_notice(
    report_id: int,
    payload: ReportRecallNoticeCreate,
    actor: Annotated[User, Depends(require_permission("reports.deliver"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    report = await db.scalar(select(LaboratoryOptocouplerReport).where(
        LaboratoryOptocouplerReport.id == report_id
    ).with_for_update())
    if report is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    if report.status != "recalled":
        raise HTTPException(409, "Recall the report through the controlled recall workflow before notifying recipients")
    delivery = await db.get(
        LaboratoryOptocouplerReportDelivery, payload.original_delivery_id, with_for_update=True
    )
    if delivery is None or delivery.report_id != report.id:
        raise HTTPException(422, "The original delivery must belong to this recalled report")
    artifact = await _verified_delivery_artifact(db, delivery, report)
    existing = await db.scalar(select(LaboratoryOptocouplerReportNotice.id).where(
        LaboratoryOptocouplerReportNotice.original_delivery_id == delivery.id,
        LaboratoryOptocouplerReportNotice.notice_type == "recalled"
    ).limit(1))
    if existing is not None:
        raise HTTPException(409, "A customer notice is already recorded for this original delivery")
    check_notice_contact(channel=payload.channel, recipient_email=delivery.recipient_email)
    item = LaboratoryOptocouplerReportNotice(
        original_report_id=report.id, replacement_report_id=None,
        original_delivery_id=delivery.id, replacement_delivery_id=None,
        notice_type="recalled", channel=payload.channel,
        recipient_name=delivery.recipient_name, recipient_email=delivery.recipient_email,
        notified_at=datetime.now(timezone.utc), evidence_reference=payload.evidence_reference,
        notes=payload.notes, notified_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id, action="laboratory.optocoupler_report.recall_notice",
        entity_type="laboratory_optocoupler_report", entity_id=str(report.id),
        details={"original_delivery_id": delivery.id, "notice_id": item.id,
                 "recipient_name": delivery.recipient_name, "channel": item.channel,
                 "evidence_reference": item.evidence_reference,
                 "artifact_id": artifact.id, "snapshot_sha256": artifact.snapshot_sha256,
                 "pdf_sha256": artifact.pdf_sha256},
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/{report_id}/supersession-notices", status_code=201)
async def record_report_supersession_notice(
    report_id: int,
    payload: ReportSupersessionNoticeCreate,
    actor: Annotated[User, Depends(require_permission("reports.deliver"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    original_candidate = await db.get(LaboratoryOptocouplerReport, report_id)
    if original_candidate is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    replacement_candidate = await db.get(LaboratoryOptocouplerReport, payload.replacement_report_id)
    if replacement_candidate is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    check_supersession_report_series(
        original_report_code=original_candidate.report_code,
        replacement_report_code=replacement_candidate.report_code,
    )
    series = list((await db.scalars(_locked_report_series_query(original_candidate.report_code))).all())
    reports_by_id = {row.id: row for row in series}
    original = reports_by_id.get(report_id)
    replacement = reports_by_id.get(payload.replacement_report_id)
    if original is None or replacement is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    original_delivery = await db.get(
        LaboratoryOptocouplerReportDelivery, payload.original_delivery_id, with_for_update=True
    )
    replacement_delivery = None
    existing = None
    if original_delivery is not None:
        replacement_delivery = await db.scalar(select(LaboratoryOptocouplerReportDelivery).where(
            LaboratoryOptocouplerReportDelivery.id == payload.replacement_delivery_id,
            LaboratoryOptocouplerReportDelivery.replaces_delivery_id == original_delivery.id,
            LaboratoryOptocouplerReportDelivery.report_id == replacement.id,
        ).with_for_update())
        existing = await db.scalar(select(LaboratoryOptocouplerReportNotice.id).where(
            LaboratoryOptocouplerReportNotice.original_delivery_id == original_delivery.id,
            LaboratoryOptocouplerReportNotice.notice_type == "superseded"
        ).limit(1))
    if original_delivery is None or replacement_delivery is None:
        raise HTTPException(409, "Both original and replacement delivery records are required")
    original_artifact = await _verified_delivery_artifact(db, original_delivery, original)
    replacement_artifact = await _verified_delivery_artifact(db, replacement_delivery, replacement)
    check_report_business_identity(original_content=original.content, replacement_content=replacement.content)
    check_notice_contact(channel=payload.channel, recipient_email=original_delivery.recipient_email)
    check_notice_recipient(
        original_recipient_name=original_delivery.recipient_name,
        original_recipient_email=original_delivery.recipient_email,
        replacement_recipient_name=replacement_delivery.recipient_name,
        replacement_recipient_email=replacement_delivery.recipient_email,
    )
    check_supersession_notice(
        original_status=original.status, replacement_status=replacement.status,
        original_report_id=original.id, replacement_predecessor_id=replacement.supersedes_report_id,
        original_report_code=original.report_code, replacement_report_code=replacement.report_code,
        original_delivery_report_id=original_delivery.report_id if original_delivery else None,
        replacement_delivery_exists=replacement_delivery is not None,
        replacement_delivery_predecessor_id=(
            replacement_delivery.replaces_delivery_id if replacement_delivery else None
        ),
        original_delivery_id=original_delivery.id,
        notice_exists=existing is not None,
    )
    item = LaboratoryOptocouplerReportNotice(
        original_report_id=original.id, replacement_report_id=replacement.id,
        original_delivery_id=original_delivery.id, replacement_delivery_id=replacement_delivery.id,
        notice_type=payload.notice_type, channel=payload.channel,
        recipient_name=original_delivery.recipient_name,
        recipient_email=original_delivery.recipient_email,
        notified_at=datetime.now(timezone.utc), evidence_reference=payload.evidence_reference,
        notes=payload.notes, notified_by=actor.id,
    )
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_report.supersession_notice",
        entity_type="laboratory_optocoupler_report", entity_id=str(original.id),
        details={"replacement_report_id": replacement.id, "original_delivery_id": original_delivery.id,
                 "replacement_delivery_id": replacement_delivery.id, "notice_id": item.id,
                 "notice_type": item.notice_type, "recipient_name": item.recipient_name, "channel": item.channel,
                 "evidence_reference": item.evidence_reference,
                 "original_pdf_sha256": original_artifact.pdf_sha256,
                 "replacement_pdf_sha256": replacement_artifact.pdf_sha256,
                 "original_snapshot_sha256": original_artifact.snapshot_sha256,
                 "replacement_snapshot_sha256": replacement_artifact.snapshot_sha256})
    await db.commit()
    await db.refresh(item)
    return item



def _customer_dispute_quality_resolution_status(
    *,
    event_type: str,
    link: Any | None,
    complaint: Any | None,
    nonconformity: Any | None,
    capa: Any | None,
) -> str | None:
    if event_type != "disputed":
        return None
    if link is None:
        return "quality_link_required"
    if complaint is None:
        return "quality_record_missing"
    if complaint.status != "closed":
        return "quality_workflow_open"
    if (
        nonconformity is None
        or nonconformity.status != "closed"
        or nonconformity.effectiveness_outcome != "passed"
        or not (nonconformity.effectiveness_check or "").strip()
        or not (nonconformity.effectiveness_evidence_reference or "").strip()
        or nonconformity.effectiveness_verified_by is None
        or nonconformity.effectiveness_verified_at is None
        or nonconformity.effectiveness_verified_by in {nonconformity.created_by, nonconformity.owner_id}
    ):
        return "quality_verification_incomplete"
    if capa is not None and (
        capa.nonconformity_id != nonconformity.id
        or capa.status != "verified"
        or capa.verification_outcome != "effective"
        or not (capa.verification_evidence or "").strip()
        or not (capa.verification_notes or "").strip()
        or capa.verified_by is None
        or capa.verified_at is None
        or capa.verified_by in {capa.proposed_by, capa.owner_id, capa.implemented_by}
    ):
        return "capa_verification_incomplete"
    return "resolved"


def _dispute_traceability_resolution_status(
    *,
    event_type: str | None,
    link: Any,
    complaint: Any | None,
    nonconformity: Any | None,
    capa: Any | None,
    complaint_nonconformity_pairs: set[tuple[int, int]],
) -> str | None:
    """Combine lifecycle readiness with the integrity of the complaint-to-NCR history."""
    if event_type is None:
        return "quality_link_not_attached_to_dispute"
    if event_type != "disputed":
        return None
    if link is not None and link.nonconformity_id is not None and (
        link.complaint_id, link.nonconformity_id
    ) not in complaint_nonconformity_pairs:
        return "complaint_nonconformity_link_missing"
    return _customer_dispute_quality_resolution_status(
        event_type=event_type, link=link, complaint=complaint,
        nonconformity=nonconformity, capa=capa,
    )



def _aggregate_dispute_resolution_status(statuses: list[str | None]) -> str | None:
    """A notice is resolved only when every recorded customer dispute is resolved."""
    concrete_statuses = [status for status in statuses if status is not None]
    if not concrete_statuses:
        return None
    return next(
        (status for status in concrete_statuses if status != "resolved"),
        "resolved",
    )


def _customer_replacement_follow_up_label(response_status: str) -> str:
    return {
        "not_opened": "customer_response_deadline_not_set",
        "pending": "customer_acknowledgement_pending",
        "overdue": "customer_acknowledgement_overdue",
        "acknowledged": "replacement_delivery_acknowledged",
        "disputed": "customer_dispute_requires_quality_review",
        "escalated": "customer_response_escalated",
    }.get(response_status, "customer_response_status_requires_review")


def _customer_notice_follow_up_summary(
    *, notices: list[Any], events: list[Any], now: datetime,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    events_by_notice: dict[int, list[Any]] = {}
    for event in events:
        events_by_notice.setdefault(event.notice_id, []).append(event)
    summaries: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    for notice in notices:
        history = events_by_notice.get(notice.id, [])
        status, opened, response = _notice_follow_up_state(history, now)
        summary = {
            "notice_id": notice.id,
            "notice_type": notice.notice_type,
            "original_report_id": getattr(notice, "original_report_id", None),
            "replacement_report_id": getattr(notice, "replacement_report_id", None),
            "original_delivery_id": getattr(notice, "original_delivery_id", None),
            "replacement_delivery_id": getattr(notice, "replacement_delivery_id", None),
            "recipient_name": notice.recipient_name,
            "recipient_email": getattr(notice, "recipient_email", None),
            "channel": getattr(notice, "channel", None),
            "notified_at": getattr(notice, "notified_at", None),
            "notice_evidence_reference": getattr(notice, "evidence_reference", None),
            "status": status,
            "response_due_at": opened.response_due_at if opened is not None else None,
            "response_event_id": (
                response.id if response is not None and status in {"acknowledged", "disputed"} else None
            ),
            "evidence_reference": response.evidence_reference if response is not None else None,
            "escalation_event_id": response.id if response is not None and status == "escalated" else None,
            "escalation_evidence_reference": (
                response.evidence_reference if response is not None and status == "escalated" else None
            ),
        }
        summaries.append(summary)
        if status == "overdue":
            warnings.append({
                "code": "customer_notice_response_overdue",
                "notice_id": notice.id,
                "recipient_name": notice.recipient_name,
                "response_due_at": opened.response_due_at.isoformat() if opened else None,
            })
        elif status == "escalated":
            warnings.append({
                "code": "customer_notice_response_escalated",
                "notice_id": notice.id,
                "recipient_name": notice.recipient_name,
                "escalation_evidence_reference": response.evidence_reference if response else None,
            })
        elif status == "not_opened":
            warnings.append({
                "code": "customer_notice_follow_up_not_opened",
                "notice_id": notice.id,
                "recipient_name": notice.recipient_name,
            })
    return summaries, warnings


def _notice_follow_up_state(events: list[Any], now: datetime) -> tuple[str, Any | None, Any | None]:
    # Event IDs are insertion order, not a substitute for the recorded business timeline.
    # Legacy/in-memory event projections may omit audit ordering fields; keep those
    # stable in their supplied order rather than failing the read-only status view.
    fallback_time = datetime.min.replace(tzinfo=timezone.utc)
    history = sorted(events, key=lambda event: (
        getattr(event, "recorded_at", None) or fallback_time,
        getattr(event, "id", None) or 0,
    ))
    opened = next((event for event in history if event.event_type == "opened"), None)
    response = next((event for event in reversed(history)
                     if event.event_type in {"acknowledged", "disputed"}), None)
    escalation = next((event for event in reversed(history)
                       if event.event_type == "escalated"), None)
    latest = history[-1] if history else None
    if response is not None and latest is response:
        return response.event_type, opened, response
    if escalation is not None and latest is escalation:
        return "escalated", opened, escalation
    if opened is None:
        return "not_opened", None, None
    if opened.response_due_at and opened.response_due_at <= now:
        return "overdue", opened, None
    return "pending", opened, None


@router.get("/notices/{notice_id}/follow-up-events")
async def list_report_notice_follow_up_events(
    notice_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    notice = await db.get(LaboratoryOptocouplerReportNotice, notice_id)
    if notice is None:
        raise HTTPException(404, "Customer report notice not found")
    return list((await db.scalars(
        select(LaboratoryOptocouplerReportNoticeFollowUpEvent)
        .where(LaboratoryOptocouplerReportNoticeFollowUpEvent.notice_id == notice.id)
        .order_by(
            LaboratoryOptocouplerReportNoticeFollowUpEvent.recorded_at,
            LaboratoryOptocouplerReportNoticeFollowUpEvent.id,
        )
    )).all())


def _notice_follow_up_event_audit_details(notice: LaboratoryOptocouplerReportNotice, event: LaboratoryOptocouplerReportNoticeFollowUpEvent) -> dict[str, Any]:
    """Capture customer notice identity, source delivery and follow-up accountability."""
    return {
        "notice_id": notice.id,
        "notice_type": notice.notice_type,
        "original_report_id": notice.original_report_id,
        "replacement_report_id": notice.replacement_report_id,
        "original_delivery_id": notice.original_delivery_id,
        "replacement_delivery_id": notice.replacement_delivery_id,
        "recipient_name": notice.recipient_name,
        "recipient_email": notice.recipient_email,
        "event_id": event.id,
        "event_type": event.event_type,
        "recorded_by": event.recorded_by,
        "recorded_at": event.recorded_at.isoformat() if event.recorded_at else None,
        "response_due_at": event.response_due_at.isoformat() if event.response_due_at else None,
        "evidence_reference": event.evidence_reference,
        "notes": event.notes,
    }


@router.get("/notices/{notice_id}/follow-up-events/paged")
async def list_report_notice_follow_up_events_paged(
    notice_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be between 1 and 500 and offset must be non-negative")
    notice = await db.get(LaboratoryOptocouplerReportNotice, notice_id)
    if notice is None:
        raise HTTPException(404, "Customer report notice not found")
    filtered = select(LaboratoryOptocouplerReportNoticeFollowUpEvent).where(
        LaboratoryOptocouplerReportNoticeFollowUpEvent.notice_id == notice.id
    )
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    items = list((await db.scalars(
        filtered.order_by(
            LaboratoryOptocouplerReportNoticeFollowUpEvent.recorded_at.asc(),
            LaboratoryOptocouplerReportNoticeFollowUpEvent.id.asc(),
        ).offset(offset).limit(limit)
    )).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


@router.post("/notices/{notice_id}/follow-up-events", status_code=201)
async def record_report_notice_follow_up_event(
    notice_id: int,
    payload: ReportNoticeFollowUpEventCreate,
    actor: Annotated[User, Depends(require_permission("reports.deliver"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    # Pre-read immutable notice identity, then acquire locks in complaint -> NCR
    # -> notice order, matching the complaint closure path.
    notice = await db.get(LaboratoryOptocouplerReportNotice, notice_id)
    if notice is None or notice.notice_type not in {"superseded", "recalled"}:
        raise HTTPException(404, "Customer report notice not found")
    events = list((await db.scalars(
        select(LaboratoryOptocouplerReportNoticeFollowUpEvent).where(
            LaboratoryOptocouplerReportNoticeFollowUpEvent.notice_id == notice.id
        ).order_by(LaboratoryOptocouplerReportNoticeFollowUpEvent.id)
    )).all())
    now = datetime.now(timezone.utc)
    current_status, _, _ = _notice_follow_up_state(events, now)
    check_notice_follow_up_transition(
        current_status=current_status, event_type=payload.event_type,
        response_due_at=payload.response_due_at,
        evidence_reference=payload.evidence_reference, notes=payload.notes,
    )
    item = LaboratoryOptocouplerReportNoticeFollowUpEvent(
        notice_id=notice.id, event_type=payload.event_type,
        response_due_at=payload.response_due_at,
        evidence_reference=payload.evidence_reference,
        notes=payload.notes, recorded_by=actor.id, recorded_at=now,
    )
    db.add(item)
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id,
        action="laboratory.optocoupler_report.notice_follow_up_event",
        entity_type="laboratory_optocoupler_report_notice", entity_id=str(notice.id),
        details=_notice_follow_up_event_audit_details(notice, item),
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/notices/{notice_id}/follow-up-events/{event_id}/quality-links", status_code=201)
async def link_report_dispute_to_quality_workflow(
    notice_id: int,
    event_id: int,
    payload: ReportDisputeQualityLinkCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.complaints.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Link a customer dispute to its matching complaint and optional NCR/CAPA."""
    notice = await db.get(LaboratoryOptocouplerReportNotice, notice_id, with_for_update=True)
    if notice is None or notice.notice_type not in {"superseded", "recalled"}:
        raise HTTPException(404, "Customer report notice not found")
    follow_up = await db.get(LaboratoryOptocouplerReportNoticeFollowUpEvent, event_id)
    if follow_up is None or follow_up.notice_id != notice.id:
        raise HTTPException(404, "Customer follow-up event not found for this notice")
    if await db.scalar(select(LaboratoryOptocouplerReportDisputeQualityLink.id).where(
        LaboratoryOptocouplerReportDisputeQualityLink.follow_up_event_id == follow_up.id
    )):
        raise HTTPException(409, "This customer dispute already has a quality workflow link")
    complaint = await db.get(LaboratoryComplaint, payload.complaint_id, with_for_update=True)
    if complaint is None:
        raise HTTPException(404, "Customer complaint not found")
    target_report_id = (
        notice.replacement_report_id
        if notice.notice_type == "superseded"
        else notice.original_report_id
    )
    report = await _report_or_404(db, target_report_id)
    complaint_report = (
        await db.get(LaboratoryOptocouplerReport, complaint.laboratory_report_id)
        if complaint.laboratory_report_id is not None else None
    )
    customer_snapshot = report.content.get("customer") if isinstance(report.content, dict) else None
    report_customer_id = customer_snapshot.get("id") if isinstance(customer_snapshot, dict) else None
    if not isinstance(report_customer_id, int) or isinstance(report_customer_id, bool):
        raise HTTPException(409, "Disputed report has no verifiable customer identity")
    # Lock the NCR parent before its CAPA child, matching every CAPA workflow
    # and complaint-closure path. Pre-read only to discover the parent relationship.
    capa_candidate = await db.get(CAPAAction, payload.capa_action_id) if payload.capa_action_id else None
    if payload.capa_action_id and capa_candidate is None:
        raise HTTPException(404, "Linked CAPA action not found")
    if (
        payload.nonconformity_id is not None
        and capa_candidate is not None
        and capa_candidate.nonconformity_id != payload.nonconformity_id
    ):
        raise HTTPException(422, "The selected CAPA action must belong to the selected nonconformity")
    quality_nc_id = payload.nonconformity_id or (
        capa_candidate.nonconformity_id if capa_candidate is not None else None
    )
    nc = await db.scalar(_locked_dispute_nonconformity_query(quality_nc_id)) if quality_nc_id is not None else None
    if quality_nc_id is not None and nc is None:
        raise HTTPException(404, "Linked nonconformity not found")
    locked_notice = await db.scalar(
        select(LaboratoryOptocouplerReportNotice)
        .where(LaboratoryOptocouplerReportNotice.id == notice_id)
        .with_for_update()
    )
    if (
        locked_notice is None
        or locked_notice.notice_type not in {"superseded", "recalled"}
        or (
            locked_notice.replacement_report_id
            if locked_notice.notice_type == "superseded"
            else locked_notice.original_report_id
        ) != target_report_id
    ):
        raise HTTPException(409, "Customer report notice lineage changed while the quality link was being prepared")
    notice = locked_notice
    follow_up = await db.scalar(
        select(LaboratoryOptocouplerReportNoticeFollowUpEvent)
        .where(
            LaboratoryOptocouplerReportNoticeFollowUpEvent.id == event_id,
            LaboratoryOptocouplerReportNoticeFollowUpEvent.notice_id == notice.id,
        )
        .with_for_update()
    )
    if follow_up is None or follow_up.event_type != "disputed":
        raise HTTPException(409, "Only an existing disputed customer response can be linked to the quality workflow")
    if await db.scalar(select(LaboratoryOptocouplerReportDisputeQualityLink.id).where(
        LaboratoryOptocouplerReportDisputeQualityLink.follow_up_event_id == follow_up.id
    )):
        raise HTTPException(409, "This customer dispute already has a quality workflow link")
    capa = await db.scalar(_locked_dispute_capa_action_query(payload.capa_action_id)) if payload.capa_action_id else None
    if payload.capa_action_id and (
        capa is None or nc is None or capa.nonconformity_id != nc.id
    ):
        raise HTTPException(409, "CAPA action relationship changed while the quality link was being created")
    check_dispute_quality_link(
        event_type=follow_up.event_type,
        complaint_status=complaint.status,
        complaint_report_id=complaint.laboratory_report_id,
        notice_report_id=target_report_id,
        complaint_customer_id=complaint.customer_id,
        report_customer_id=report_customer_id,
        complaint_sample_id=complaint.sample_id,
        report_sample_id=report.sample_id,
        nonconformity_sample_id=nc.sample_id if nc else None,
        nonconformity_status=nc.status if nc else None,
        nonconformity_id=nc.id if nc else None,
        capa_nonconformity_id=capa.nonconformity_id if capa else None,
        capa_action_id=capa.id if capa else None,
        complaint_report_code=complaint_report.report_code if complaint_report else None,
        notice_report_code=report.report_code,
    )
    link = LaboratoryOptocouplerReportDisputeQualityLink(
        follow_up_event_id=follow_up.id, complaint_id=complaint.id,
        nonconformity_id=nc.id if nc else None,
        capa_action_id=capa.id if capa else None,
        linkage_reason=payload.linkage_reason, linked_by=actor.id,
        linked_at=datetime.now(timezone.utc),
    )
    db.add(link)
    if nc is not None and await db.scalar(select(LaboratoryComplaintNonconformity.id).where(
        LaboratoryComplaintNonconformity.complaint_id == complaint.id,
        LaboratoryComplaintNonconformity.nonconformity_id == nc.id,
    )) is None:
        db.add(LaboratoryComplaintNonconformity(
            complaint_id=complaint.id, nonconformity_id=nc.id,
            linkage_reason=payload.linkage_reason, linked_by=actor.id,
            linked_at=datetime.now(timezone.utc),
        ))
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id,
        action="laboratory.optocoupler_report.dispute_quality_link",
        entity_type="laboratory_optocoupler_report_notice_follow_up_event",
        entity_id=str(follow_up.id),
        details={
            "notice_id": notice.id,
            "notice_type": notice.notice_type,
            "original_report_id": notice.original_report_id,
            "replacement_report_id": notice.replacement_report_id,
            "target_report_id": target_report_id,
            "target_report_code": report.report_code,
            "original_delivery_id": notice.original_delivery_id,
            "follow_up_event_id": follow_up.id,
            "follow_up_event_type": follow_up.event_type,
            "customer_recipient": notice.recipient_name,
            "complaint_id": complaint.id,
            "complaint_code": complaint.complaint_code,
            "nonconformity_id": nc.id if nc else None,
            "nonconformity_code": nc.nc_code if nc else None,
            "capa_action_id": capa.id if capa else None,
            "linkage_reason": link.linkage_reason,
            "linked_by": actor.id,
            "linked_at": link.linked_at.isoformat(),
        },
    )
    await db.commit()
    await db.refresh(link)
    return {
        "id": link.id, "follow_up_event_id": link.follow_up_event_id,
        "complaint_id": link.complaint_id, "complaint_status": complaint.status,
        "nonconformity_id": link.nonconformity_id,
        "nonconformity_status": nc.status if nc else None,
        "capa_action_id": link.capa_action_id,
        "capa_status": capa.status if capa else None,
        "linkage_reason": link.linkage_reason, "linked_by": link.linked_by,
        "linked_at": link.linked_at,
    }


def _report_notice_follow_up_statement(series_report_ids: list[int]):
    """Include recall and supersession notices across every version in a report series."""
    return select(LaboratoryOptocouplerReportNotice).where(
        LaboratoryOptocouplerReportNotice.original_report_id.in_(series_report_ids),
        LaboratoryOptocouplerReportNotice.notice_type.in_(("superseded", "recalled")),
    ).order_by(LaboratoryOptocouplerReportNotice.id)


@router.get("/{report_id}/notice-follow-up")
async def list_report_notice_follow_up(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Show sent status, response deadlines, overdue items, acknowledgements and disputes."""
    report = await _report_or_404(db, report_id)
    series_report_ids = list((await db.scalars(
        select(LaboratoryOptocouplerReport.id).where(
            LaboratoryOptocouplerReport.report_code == report.report_code
        )
    )).all())
    notices = list((await db.scalars(
        _report_notice_follow_up_statement(series_report_ids)
    )).all())
    notice_ids = [notice.id for notice in notices]
    events = []
    if notice_ids:
        events = list((await db.scalars(
            select(LaboratoryOptocouplerReportNoticeFollowUpEvent).where(
                LaboratoryOptocouplerReportNoticeFollowUpEvent.notice_id.in_(notice_ids)
            ).order_by(LaboratoryOptocouplerReportNoticeFollowUpEvent.id)
        )).all())
    by_notice: dict[int, list[Any]] = {}
    for event in events:
        by_notice.setdefault(event.notice_id, []).append(event)
    event_ids = [event.id for event in events]
    quality_links = []
    if event_ids:
        quality_links = list((await db.scalars(
            select(LaboratoryOptocouplerReportDisputeQualityLink).where(
                LaboratoryOptocouplerReportDisputeQualityLink.follow_up_event_id.in_(event_ids)
            ).order_by(LaboratoryOptocouplerReportDisputeQualityLink.id)
        )).all())
    links_by_event: dict[int, list[Any]] = {}
    for link in quality_links:
        links_by_event.setdefault(link.follow_up_event_id, []).append(link)
    complaint_ids = list({link.complaint_id for link in quality_links})
    complaints_by_id = {}
    if complaint_ids:
        linked_complaints = list((await db.scalars(
            select(LaboratoryComplaint).where(LaboratoryComplaint.id.in_(complaint_ids))
        )).all())
        complaints_by_id = {complaint.id: complaint for complaint in linked_complaints}
    complaint_nonconformity_links = list((await db.scalars(
        select(LaboratoryComplaintNonconformity).where(
            LaboratoryComplaintNonconformity.complaint_id.in_(complaint_ids)
        )
    )).all()) if complaint_ids else []
    complaint_nonconformity_pairs = {
        (item.complaint_id, item.nonconformity_id)
        for item in complaint_nonconformity_links
    }
    nc_ids = list({link.nonconformity_id for link in quality_links if link.nonconformity_id is not None})
    nonconformities_by_id = {}
    if nc_ids:
        linked_ncs = list((await db.scalars(
            select(Nonconformity).where(Nonconformity.id.in_(nc_ids))
        )).all())
        nonconformities_by_id = {nc.id: nc for nc in linked_ncs}
    capa_ids = list({link.capa_action_id for link in quality_links if link.capa_action_id is not None})
    capas_by_id = {}
    if capa_ids:
        linked_capas = list((await db.scalars(
            select(CAPAAction).where(CAPAAction.id.in_(capa_ids))
        )).all())
        capas_by_id = {capa.id: capa for capa in linked_capas}
    now = datetime.now(timezone.utc)
    rows = []
    for notice in notices:
        history = by_notice.get(notice.id, [])
        status, opened, response = _notice_follow_up_state(history, now)
        dispute_events = [event for event in history if event.event_type == "disputed"]
        dispute_resolution_statuses = []
        for dispute_event in dispute_events:
            event_links = links_by_event.get(dispute_event.id, [])
            dispute_link = event_links[0] if event_links else None
            dispute_complaint = complaints_by_id.get(dispute_link.complaint_id) if dispute_link else None
            dispute_nc = nonconformities_by_id.get(dispute_link.nonconformity_id) if dispute_link and dispute_link.nonconformity_id else None
            dispute_capa = capas_by_id.get(dispute_link.capa_action_id) if dispute_link and dispute_link.capa_action_id else None
            dispute_resolution_statuses.append(_dispute_traceability_resolution_status(
                event_type=dispute_event.event_type, link=dispute_link,
                complaint=dispute_complaint, nonconformity=dispute_nc, capa=dispute_capa,
                complaint_nonconformity_pairs=complaint_nonconformity_pairs,
            ))
        rows.append({
            "notice_id": notice.id,
            "notice_type": notice.notice_type,
            "original_report_id": notice.original_report_id,
            "replacement_report_id": notice.replacement_report_id,
            "original_delivery_id": notice.original_delivery_id,
            "replacement_delivery_id": notice.replacement_delivery_id,
            "recipient_name": notice.recipient_name,
            "recipient_email": notice.recipient_email,
            "channel": notice.channel,
            "notified_at": notice.notified_at,
            "notice_evidence_reference": notice.evidence_reference,
            "response_status": status,
            "dispute_resolution_status": _aggregate_dispute_resolution_status(
                dispute_resolution_statuses,
            ),
            "response_due_at": opened.response_due_at if opened else None,
            "response_event_id": response.id if response else None,
            "response_evidence_reference": response.evidence_reference if response else None,
            "response_notes": response.notes if response else None,
            "response_recorded_at": response.recorded_at if response else None,
            "quality_links": [{
                "follow_up_event_id": link.follow_up_event_id,
                "complaint_id": link.complaint_id,
                "complaint_status": complaints_by_id[link.complaint_id].status
                    if link.complaint_id in complaints_by_id else "missing_record",
                "nonconformity_id": link.nonconformity_id,
                "nonconformity_status": nonconformities_by_id[link.nonconformity_id].status
                    if link.nonconformity_id in nonconformities_by_id else None,
                "capa_action_id": link.capa_action_id,
                "capa_status": capas_by_id[link.capa_action_id].status
                    if link.capa_action_id in capas_by_id else None,
                "linkage_reason": link.linkage_reason,
                "linked_at": link.linked_at,
            } for event in history for link in links_by_event.get(event.id, [])],
            "event_history": [{
                "event_id": event.id, "event_type": event.event_type,
                "response_due_at": event.response_due_at,
                "evidence_reference": event.evidence_reference,
                "notes": event.notes, "recorded_by": event.recorded_by,
                "recorded_at": event.recorded_at,
            } for event in history],
        })
    return {"report_id": report_id, "notice_count": len(rows), "items": rows}


def _report_notice_listing_statement(report_id: int, *, supersession_only: bool = False):
    """Build a report-centric notice query that includes both sides of a replacement."""
    query = select(LaboratoryOptocouplerReportNotice).where(
        or_(
            LaboratoryOptocouplerReportNotice.original_report_id == report_id,
            LaboratoryOptocouplerReportNotice.replacement_report_id == report_id,
        )
    )
    if supersession_only:
        query = query.where(LaboratoryOptocouplerReportNotice.notice_type == "superseded")
    return query.order_by(
        LaboratoryOptocouplerReportNotice.notified_at.desc(),
        LaboratoryOptocouplerReportNotice.id.desc(),
    )


@router.get("/{report_id}/notices")
async def list_report_customer_notices(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """List every immutable customer notice for a report, including recalls and replacements."""
    await _report_or_404(db, report_id)
    return list((await db.scalars(_report_notice_listing_statement(report_id))).all())


@router.get("/{report_id}/supersession-notices")
async def list_report_supersession_notices(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    await _report_or_404(db, report_id)
    return list((await db.scalars(
        _report_notice_listing_statement(report_id, supersession_only=True)
    )).all())


@router.get("/{report_id}/deliveries/{delivery_id}/pdf")
async def download_issued_delivery_pdf(
    report_id: int,
    delivery_id: int,
    actor: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    candidate = await db.get(LaboratoryOptocouplerReport, report_id)
    if candidate is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    await _validate_report_calibration_quality_gate(db, report_id, candidate.content or {})
    report = await db.scalar(select(LaboratoryOptocouplerReport).where(
        LaboratoryOptocouplerReport.id == report_id
    ).with_for_update())
    if report is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    delivery = await db.scalar(select(LaboratoryOptocouplerReportDelivery).where(
        LaboratoryOptocouplerReportDelivery.id == delivery_id,
        LaboratoryOptocouplerReportDelivery.report_id == report.id,
    ).with_for_update())
    if delivery is None:
        raise HTTPException(404, "Report delivery record not found")
    await _assert_report_not_restricted(db, report.id, getattr(report, "content", None) or {})
    artifact = await _verified_delivery_artifact(db, delivery, report)
    await write_audit(
        db, actor_user_id=actor.id,
        action="laboratory.optocoupler_report.delivery_pdf.download",
        entity_type="laboratory_optocoupler_report_delivery",
        entity_id=str(delivery.id),
        details={
            "report_id": report.id, "report_code": report.report_code,
            "version": report.version, "artifact_id": artifact.id,
            "snapshot_sha256": artifact.snapshot_sha256,
            "pdf_sha256": artifact.pdf_sha256,
        },
    )
    await db.commit()
    return Response(
        content=artifact.pdf_content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{report.report_code}-v{report.version}-delivery-{delivery.id}.pdf"',
            "X-Report-Snapshot-SHA256": artifact.snapshot_sha256,
            "X-Report-PDF-SHA256": artifact.pdf_sha256,
        },
    )


@router.get("/{report_id}/deliveries")
async def list_report_deliveries(
    report_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    await _report_or_404(db, report_id)
    query = select(LaboratoryOptocouplerReportDelivery).where(
        LaboratoryOptocouplerReportDelivery.report_id == report_id
    ).order_by(LaboratoryOptocouplerReportDelivery.delivered_at.desc(),
               LaboratoryOptocouplerReportDelivery.id.desc())
    return list((await db.scalars(query)).all())


@router.post("/{report_id}/legacy-snapshot-verification", status_code=201)
async def verify_legacy_report_snapshot(
    report_id: int,
    payload: LegacySnapshotVerificationCreate,
    actor: Annotated[User, Depends(require_permission("reports.approve"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Independently attest a historical issued report before sealing its existing content."""
    report = await db.scalar(select(LaboratoryOptocouplerReport).where(
        LaboratoryOptocouplerReport.id == report_id
    ).with_for_update())
    if report is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    content = json.loads(json.dumps(report.content or {}, ensure_ascii=False))
    existing_verification = await db.scalar(select(LaboratoryOptocouplerLegacySnapshotVerification.id).where(
        LaboratoryOptocouplerLegacySnapshotVerification.report_id == report.id
    ).limit(1))
    if existing_verification is not None:
        raise HTTPException(409, "A legacy snapshot verification record already exists")
    check_legacy_snapshot_verification(
        status=report.status,
        snapshot_sha256=content.get("snapshot_sha256"),
        created_by=report.created_by,
        technical_reviewer_id=report.technical_reviewed_by,
        approved_by=report.approved_by,
        actor_id=actor.id,
        evidence_reference=payload.evidence_reference,
        verification_notes=payload.verification_notes,
    )
    # The reviewer attests that the unchanged stored content was compared with the
    # cited controlled historical evidence. This endpoint never rebuilds report data.
    snapshot_digest = _report_content_digest(content)
    verification = LaboratoryOptocouplerLegacySnapshotVerification(
        report_id=report.id,
        snapshot_sha256=snapshot_digest,
        evidence_reference=payload.evidence_reference,
        verification_notes=payload.verification_notes,
        verified_by=actor.id,
        verified_at=datetime.now(timezone.utc),
    )
    db.add(verification)
    content["snapshot_sha256"] = snapshot_digest
    report.content = content
    await db.flush()
    await write_audit(
        db, actor_user_id=actor.id,
        action="laboratory.optocoupler_report.legacy_snapshot_verified",
        entity_type="laboratory_optocoupler_report",
        entity_id=str(report.id),
        details={
            "report_code": report.report_code, "version": report.version,
            "verification_id": verification.id,
            "snapshot_sha256": snapshot_digest,
            "evidence_reference": payload.evidence_reference,
            "verification_notes": payload.verification_notes,
        },
    )
    await db.commit()
    await db.refresh(verification)
    return {
        "verification_id": verification.id,
        "report_id": report.id,
        "snapshot_sha256": snapshot_digest,
        "verification_status": "independently_verified",
        "verified_by": verification.verified_by,
        "verified_at": verification.verified_at,
        "evidence_reference": verification.evidence_reference,
    }

@router.post("/{report_id}/deliveries/{delivery_id}/legacy-pdf-verification", status_code=201)
async def verify_legacy_delivery_pdf(
    report_id: int, delivery_id: int,
    file: Annotated[UploadFile, File()],
    evidence_reference: Annotated[str, Form(min_length=5, max_length=1000)],
    verification_notes: Annotated[str, Form(min_length=30, max_length=4000)],
    actor: Annotated[User, Depends(require_permission("reports.deliver"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    report = await db.scalar(select(LaboratoryOptocouplerReport).where(LaboratoryOptocouplerReport.id == report_id).with_for_update())
    if report is None:
        raise HTTPException(404, "Optocoupler laboratory report not found")
    delivery = await db.scalar(select(LaboratoryOptocouplerReportDelivery).where(LaboratoryOptocouplerReportDelivery.id == delivery_id, LaboratoryOptocouplerReportDelivery.report_id == report.id).with_for_update())
    if delivery is None:
        raise HTTPException(404, "Historical report delivery not found")
    if await db.scalar(select(LaboratoryOptocouplerReportArtifact.id).where(LaboratoryOptocouplerReportArtifact.delivery_id == delivery.id).limit(1)) is not None:
        raise HTTPException(409, "A system-retained original PDF already exists; legacy replacement is not permitted")
    if await db.scalar(select(LaboratoryOptocouplerLegacyDeliveryArtifact.id).where(LaboratoryOptocouplerLegacyDeliveryArtifact.delivery_id == delivery.id).limit(1)) is not None:
        raise HTTPException(409, "A legacy PDF verification record already exists")
    snapshot_digest = _verify_report_snapshot(report)
    pdf_content = await file.read(20 * 1024 * 1024 + 1)
    pdf_digest = check_legacy_delivery_artifact_verification(
        delivery_report_id=delivery.report_id, report_id=report.id, delivered_by=delivery.delivered_by,
        report_created_by=report.created_by, technical_reviewer_id=report.technical_reviewed_by,
        approved_by=report.approved_by, actor_id=actor.id, content_type=file.content_type,
        filename=file.filename, pdf_content=pdf_content, evidence_reference=evidence_reference,
        verification_notes=verification_notes,
    )
    item = LaboratoryOptocouplerLegacyDeliveryArtifact(
        delivery_id=delivery.id, report_id=report.id, snapshot_sha256=snapshot_digest,
        pdf_sha256=pdf_digest, pdf_content=pdf_content, evidence_reference=evidence_reference.strip(),
        verification_notes=verification_notes.strip(), verified_by=actor.id, verified_at=datetime.now(timezone.utc),
    )
    db.add(item)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.optocoupler_report.legacy_delivery_pdf_verified",
        entity_type="laboratory_optocoupler_report_delivery", entity_id=str(delivery.id),
        details={"report_id": report.id, "legacy_artifact_id": item.id, "snapshot_sha256": snapshot_digest,
                 "pdf_sha256": pdf_digest, "evidence_reference": item.evidence_reference,
                 "verification_notes": item.verification_notes})
    await db.commit()
    await db.refresh(item)
    return {"legacy_artifact_id": item.id, "delivery_id": delivery.id, "report_id": report.id,
            "snapshot_sha256": snapshot_digest, "pdf_sha256": pdf_digest,
            "archive_status": "legacy_pdf_independently_verified", "verified_by": item.verified_by,
            "verified_at": item.verified_at, "evidence_reference": item.evidence_reference}

@router.get("/{report_id}/deliveries/{delivery_id}/archive-status")
async def get_report_delivery_archive_status(
    report_id: int, delivery_id: int,
    _: Annotated[User, Depends(require_permission("reports.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    delivery = await db.scalar(select(LaboratoryOptocouplerReportDelivery).where(
        LaboratoryOptocouplerReportDelivery.id == delivery_id,
        LaboratoryOptocouplerReportDelivery.report_id == report_id,
    ))
    if delivery is None:
        raise HTTPException(404, "Report delivery record not found")
    report = await _report_or_404(db, report_id)
    original = await db.scalar(select(LaboratoryOptocouplerReportArtifact).where(
        LaboratoryOptocouplerReportArtifact.delivery_id == delivery.id
    ))
    if original is not None:
        verified = await _verified_delivery_artifact(db, delivery, report)
        return {"delivery_id": delivery.id, "archive_status": "system_original_retained",
                "artifact_id": verified.id, "pdf_sha256": verified.pdf_sha256,
                "snapshot_sha256": verified.snapshot_sha256}
    legacy = await db.scalar(select(LaboratoryOptocouplerLegacyDeliveryArtifact).where(
        LaboratoryOptocouplerLegacyDeliveryArtifact.delivery_id == delivery.id
    ))
    if legacy is not None:
        verified = await _verified_delivery_artifact(db, delivery, report)
        return {"delivery_id": delivery.id, "archive_status": "legacy_pdf_independently_verified",
                "artifact_id": verified.id, "pdf_sha256": verified.pdf_sha256,
                "snapshot_sha256": verified.snapshot_sha256, "verified_by": verified.verified_by,
                "verified_at": verified.verified_at, "evidence_reference": verified.evidence_reference}
    return {"delivery_id": delivery.id, "archive_status": "legacy_pdf_unverified_missing",
            "artifact_id": None, "pdf_sha256": None, "snapshot_sha256": None}
