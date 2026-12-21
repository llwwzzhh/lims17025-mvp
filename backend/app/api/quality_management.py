"""ISO/IEC 17025 internal audit and management review endpoints."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.encoders import jsonable_encoder
from sqlalchemy import and_, func, or_, select
from app.models.laboratory_risk import LaboratoryRiskOpportunity, LaboratoryRiskOpportunityEvent
from app.models.quality import Nonconformity, NonconformityEvent
from app.models.quality_objectives import QualityObjective, QualityObjectiveMeasurement, QualityObjectiveNonconformityLink
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.identity import AuditLog, User
from app.models.quality_management import InternalAudit, ManagementReview
from app.models.laboratory_complaints import LaboratoryComplaint, LaboratoryComplaintEvent
from app.models.personnel import PersonnelAuthorization, PersonnelCompetenceAssessment
from app.models.laboratory_external_providers import LaboratoryExternalProvider, LaboratoryExternalProviderEvaluation
from app.models.core import Equipment, EquipmentCalibration, EquipmentCheck, EquipmentMaintenance, Sample
from app.models.laboratory_reliability import LaboratoryReliabilityStudy, LaboratoryReliabilityObservation, LaboratoryReliabilityEvent, LaboratoryReliabilityReport
from app.models.external_test_results import ExternalTestResultSubmission, ExternalTestResultReview
from app.models.optocoupler import LaboratoryOptocouplerTestRecord
from app.models.laboratory_governance import LaboratoryImpartialityRisk, LaboratoryConfidentialityRecord
from app.models.laboratory_scope import LaboratoryTechnicalScope
from app.models.environmental_conditions import EnvironmentalConditionLimit, EnvironmentalConditionReading
from app.models.measurement_uncertainty import MeasurementUncertaintyAssessment
from app.models.method_validation import MethodValidation
from app.models.method_change_impact import MethodChangeImpactAssessment, MethodChangeImpactEvent
from app.models.laboratory_external_assessments import LaboratoryExternalAssessment, LaboratoryExternalAssessmentEvent, LaboratoryExternalAssessmentFindingLink
from app.models.laboratory_proficiency_testing import ProficiencyTestingProgram, ProficiencyTestingSubmission, ProficiencyTestingEvaluation, ProficiencyTestingReview, ProficiencyTestingEvent, ProficiencyTestingNCLink, ProficiencyTestingEvidenceFile
from app.api.management_review_actions import management_review_action_traceability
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


def _management_review_content_sha256(details: dict) -> str:
    canonical = json.dumps(details, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(canonical).hexdigest()


def _management_review_approval_audit_details(item: ManagementReview, source_evidence: dict | None = None) -> dict:
    details = {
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
        "source_evidence": source_evidence,
    }
    details["content_sha256"] = _management_review_content_sha256(details)
    return details


async def _load_complete_management_review_rows(
    db: AsyncSession, query, *, batch_size: int = 500
) -> list:
    """Load a deterministically ordered source query in complete bounded pages."""
    if type(batch_size) is not int or not 1 <= batch_size <= 500:
        raise ValueError("Management review source page size must be between 1 and 500")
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


def _management_review_source_evidence_manifest(
    sources: dict[str, dict], captured_at: datetime
) -> dict:
    """Build a deterministic manifest of the period-bounded management-review inputs."""
    encoded_sources = jsonable_encoder(sources)
    source_digests = {
        name: {
            "content_sha256": _management_review_content_sha256(payload),
            "record_count": (sum(len(value) for value in payload.values() if isinstance(value, list)) if isinstance(payload, dict) else None),
            "traceability_status": (payload.get("traceability_status") if isinstance(payload, dict) else None),
        }
        for name, payload in sorted(encoded_sources.items())
    }
    return {
        "schema_version": 1,
        "captured_at": captured_at.isoformat(),
        "sources": source_digests,
        "bundle_sha256": _management_review_content_sha256(source_digests),
    }


def _management_review_complaint_queries(period_start: datetime, period_end: datetime):
    """Select complaints received and immutable workflow events within the review period."""
    complaints = (
        select(LaboratoryComplaint)
        .where(
            LaboratoryComplaint.received_at >= period_start,
            LaboratoryComplaint.received_at <= period_end,
        )
        .order_by(LaboratoryComplaint.received_at.asc(), LaboratoryComplaint.id.asc())
    )
    events = (
        select(LaboratoryComplaintEvent)
        .where(
            LaboratoryComplaintEvent.occurred_at >= period_start,
            LaboratoryComplaintEvent.occurred_at <= period_end,
        )
        .order_by(LaboratoryComplaintEvent.occurred_at.asc(), LaboratoryComplaintEvent.id.asc())
    )
    return complaints, events


def _management_review_personnel_queries(period_start: datetime, period_end: datetime):
    """Select competence assessments and authorization records relevant to the review period."""
    assessments = (
        select(PersonnelCompetenceAssessment)
        .where(
            PersonnelCompetenceAssessment.assessed_at >= period_start,
            PersonnelCompetenceAssessment.assessed_at <= period_end,
        )
        .order_by(
            PersonnelCompetenceAssessment.assessed_at.asc(),
            PersonnelCompetenceAssessment.id.asc(),
        )
    )
    authorizations = (
        select(PersonnelAuthorization)
        .where(
            PersonnelAuthorization.valid_from <= period_end,
            (PersonnelAuthorization.valid_until.is_(None) |
             (PersonnelAuthorization.valid_until >= period_start)),
        )
        .order_by(
            PersonnelAuthorization.user_id.asc(),
            PersonnelAuthorization.valid_from.asc(),
            PersonnelAuthorization.id.asc(),
        )
    )
    return assessments, authorizations


def _management_review_complaint_snapshot(complaints: list, events: list) -> dict:
    """Build a bounded customer-feedback snapshot with immutable complaint event evidence."""
    complaint_items = [{
        "complaint_id": item.id,
        "complaint_code": item.complaint_code,
        "customer_id": item.customer_id,
        "source": item.source,
        "subject": item.subject,
        "received_at": item.received_at,
        "status_at_capture": item.status,
        "assigned_to": item.assigned_to,
        "response_reviewed_at": item.response_reviewed_at,
        "response_sent_at": item.response_sent_at,
        "closed_at": item.closed_at,
        "linked_sample_id": item.sample_id,
        "linked_report_id": item.report_id,
        "linked_laboratory_report_id": item.laboratory_report_id,
    } for item in complaints]
    event_items = [{
        "event_id": event.id,
        "complaint_id": event.complaint_id,
        "action": event.action,
        "from_status": event.from_status,
        "to_status": event.to_status,
        "notes": event.notes,
        "actor_user_id": event.actor_user_id,
        "occurred_at": event.occurred_at,
    } for event in events]
    status_counts: dict[str, int] = {}
    for item in complaints:
        status_counts[item.status] = status_counts.get(item.status, 0) + 1
    return {
        "complaint_count": len(complaint_items),
        "event_count": len(event_items),
        "status_counts_at_capture": status_counts,
        "open_complaint_count_at_capture": sum(item.status != "closed" for item in complaints),
        "items": complaint_items,
        "events": event_items,
        "traceability_status": "consistent" if all(
            event.complaint_id > 0 and event.actor_user_id > 0 and event.notes.strip()
            for event in events
        ) else "attention_required",
    }


def _management_review_personnel_snapshot(assessments: list, authorizations: list) -> dict:
    """Summarize competence and authorization evidence without treating current status as historical status."""
    assessment_items = [{
        "assessment_id": item.id,
        "user_id": item.user_id,
        "test_type": item.test_type,
        "method_code": item.method_code,
        "assessment_type": item.assessment_type,
        "outcome": item.outcome,
        "assessed_at": item.assessed_at,
        "review_due_at": item.review_due_at,
        "assessor_id": item.assessor_id,
        "evidence_reference": item.evidence_reference,
    } for item in assessments]
    authorization_items = [{
        "authorization_id": item.id,
        "user_id": item.user_id,
        "test_type": item.test_type,
        "method_code": item.method_code,
        "scope_description": item.scope_description,
        "status_at_capture": item.status,
        "valid_from": item.valid_from,
        "valid_until": item.valid_until,
        "authorized_by": item.authorized_by,
        "evidence_reference": item.evidence_reference,
    } for item in authorizations]
    outcome_counts: dict[str, int] = {}
    for item in assessments:
        outcome_counts[item.outcome] = outcome_counts.get(item.outcome, 0) + 1
    return {
        "assessment_count": len(assessment_items),
        "authorization_count": len(authorization_items),
        "competence_outcome_counts": outcome_counts,
        "not_competent_assessment_count": sum(
            item.outcome != "competent" for item in assessments
        ),
        "revoked_authorization_count_at_capture": sum(
            item.status == "revoked" for item in authorizations
        ),
        "assessments": assessment_items,
        "authorizations": authorization_items,
        "traceability_status": "consistent" if all(
            item.user_id > 0 and item.assessor_id > 0 and item.assessor_id != item.user_id
            for item in assessments
        ) and all(
            item.user_id > 0 and item.authorized_by > 0 and item.authorized_by != item.user_id
            for item in authorizations
        ) else "attention_required",
    }


def _management_review_provider_and_equipment_queries(period_start: datetime, period_end: datetime):
    evaluations = (
        select(LaboratoryExternalProviderEvaluation)
        .where(
            LaboratoryExternalProviderEvaluation.evaluation_date >= period_start,
            LaboratoryExternalProviderEvaluation.evaluation_date <= period_end,
        )
        .order_by(
            LaboratoryExternalProviderEvaluation.evaluation_date.asc(),
            LaboratoryExternalProviderEvaluation.id.asc(),
        )
    )
    providers = (
        select(LaboratoryExternalProvider)
        .where(LaboratoryExternalProvider.created_at <= period_end)
        .order_by(LaboratoryExternalProvider.provider_code.asc(), LaboratoryExternalProvider.id.asc())
    )
    equipment = select(Equipment).order_by(Equipment.equipment_code.asc(), Equipment.id.asc())
    calibrations = (
        select(EquipmentCalibration)
        .where(
            EquipmentCalibration.calibrated_at >= period_start,
            EquipmentCalibration.calibrated_at <= period_end,
        )
        .order_by(EquipmentCalibration.calibrated_at.asc(), EquipmentCalibration.id.asc())
    )
    checks = (
        select(EquipmentCheck)
        .where(
            EquipmentCheck.checked_at >= period_start,
            EquipmentCheck.checked_at <= period_end,
        )
        .order_by(EquipmentCheck.checked_at.asc(), EquipmentCheck.id.asc())
    )
    maintenance = (
        select(EquipmentMaintenance)
        .where(
            EquipmentMaintenance.performed_at >= period_start,
            EquipmentMaintenance.performed_at <= period_end,
        )
        .order_by(EquipmentMaintenance.performed_at.asc(), EquipmentMaintenance.id.asc())
    )
    return evaluations, providers, equipment, calibrations, checks, maintenance


def _management_review_provider_snapshot(providers: list, evaluations: list) -> dict:
    provider_items = [{
        "provider_id": item.id,
        "provider_code": item.provider_code,
        "provider_name": item.provider_name,
        "service_category": item.service_category,
        "supplied_scope": item.supplied_scope,
        "risk_level": item.risk_level,
        "status_at_capture": item.status,
        "approved_at": item.approved_at,
        "suspended_at": item.suspended_at,
        "suspension_reason": item.suspension_reason,
    } for item in providers]
    evaluation_items = [{
        "evaluation_id": item.id,
        "provider_id": item.provider_id,
        "result": item.result,
        "evaluation_date": item.evaluation_date,
        "next_review_date": item.next_review_date,
        "criteria_summary": item.criteria_summary,
        "evidence_reference": item.evidence_reference,
        "evaluated_by": item.evaluated_by,
    } for item in evaluations]
    result_counts: dict[str, int] = {}
    for item in evaluations:
        result_counts[item.result] = result_counts.get(item.result, 0) + 1
    return {
        "provider_count": len(provider_items),
        "evaluation_count": len(evaluation_items),
        "provider_status_counts_at_capture": {
            status: sum(item.status == status for item in providers)
            for status in ("pending", "approved", "suspended")
        },
        "evaluation_result_counts": result_counts,
        "unacceptable_or_conditional_evaluation_count": sum(
            item.result != "acceptable" for item in evaluations
        ),
        "providers": provider_items,
        "evaluations": evaluation_items,
        "traceability_status": "consistent" if all(
            item.provider_id > 0 and item.evaluated_by > 0 and bool(item.criteria_summary.strip())
            for item in evaluations
        ) else "attention_required",
    }


def _management_review_equipment_snapshot(
    equipment: list, calibrations: list, checks: list, maintenance: list
) -> dict:
    equipment_items = [{
        "equipment_id": item.id,
        "equipment_code": item.equipment_code,
        "name": item.name,
        "model": item.model,
        "status_at_capture": item.status,
        "calibration_due_at": item.calibration_due_at,
        "maintenance_due_at": item.maintenance_due_at,
    } for item in equipment]
    calibration_items = [{
        "calibration_id": item.id,
        "equipment_id": item.equipment_id,
        "certificate_number": item.certificate_number,
        "calibrated_at": item.calibrated_at,
        "valid_until": item.valid_until,
        "result": item.result,
        "certificate_reference": item.certificate_reference,
    } for item in calibrations]
    check_items = [{
        "check_id": item.id,
        "equipment_id": item.equipment_id,
        "check_type": item.check_type,
        "checked_at": item.checked_at,
        "result": item.result,
        "observations": item.observations,
        "performed_by": item.performed_by,
        "reviewed_by": item.reviewed_by,
    } for item in checks]
    maintenance_items = [{
        "maintenance_id": item.id,
        "equipment_id": item.equipment_id,
        "maintenance_type": item.maintenance_type,
        "description": item.description,
        "performed_at": item.performed_at,
        "next_due_at": item.next_due_at,
        "performed_by": item.performed_by,
    } for item in maintenance]
    return {
        "equipment_count": len(equipment_items),
        "calibration_count": len(calibration_items),
        "equipment_check_count": len(check_items),
        "maintenance_count": len(maintenance_items),
        "equipment_status_counts_at_capture": {
            status: sum(item.status == status for item in equipment)
            for status in sorted({item.status for item in equipment})
        },
        "failed_or_conditional_check_count": sum(
            item.result != "pass" for item in checks
        ),
        "adverse_calibration_count": sum(
            item.result != "pass" for item in calibrations
        ),
        "equipment": equipment_items,
        "calibrations": calibration_items,
        "checks": check_items,
        "maintenance": maintenance_items,
        "traceability_status": "consistent" if all(
            item.equipment_id > 0 for item in calibrations + checks + maintenance
        ) else "attention_required",
    }


def _management_review_external_assessment_queries(period_start: datetime, period_end: datetime):
    assessments = (
        select(LaboratoryExternalAssessment)
        .where(
            LaboratoryExternalAssessment.assessment_date >= period_start,
            LaboratoryExternalAssessment.assessment_date <= period_end,
        )
        .order_by(
            LaboratoryExternalAssessment.assessment_date.asc(),
            LaboratoryExternalAssessment.id.asc(),
        )
    )
    events = (
        select(LaboratoryExternalAssessmentEvent)
        .where(LaboratoryExternalAssessmentEvent.occurred_at <= period_end)
        .order_by(
            LaboratoryExternalAssessmentEvent.occurred_at.asc(),
            LaboratoryExternalAssessmentEvent.id.asc(),
        )
    )
    return assessments, events


def _management_review_external_assessment_snapshot(
    assessments: list, events: list, links: list
) -> dict:
    links_by_assessment: dict[int, dict[str, object]] = {}
    for link in links:
        links_by_assessment.setdefault(link.assessment_id, {})[link.finding_code] = link
    events_by_assessment: dict[int, list] = {}
    for entry in events:
        events_by_assessment.setdefault(entry.assessment_id, []).append(entry)

    items = []
    missing_links = []
    missing_record_events = []
    outcome_counts: dict[str, int] = {}
    for assessment in assessments:
        assessment_links = links_by_assessment.get(assessment.id, {})
        finding_items = []
        for finding in assessment.findings or []:
            code = finding.get("finding_code", "")
            required = finding.get("classification") in {"minor_nc", "major_nc"}
            link = assessment_links.get(code)
            if required and link is None:
                missing_links.append({"assessment_code": assessment.assessment_code, "finding_code": code})
            finding_items.append({
                **finding,
                "formal_nc_required": required,
                "nonconformity_id": link.nonconformity_id if link else None,
                "link_id": link.id if link else None,
                "traceability_status": (
                    "linked" if link else "link_missing" if required else "not_required"
                ),
            })
        assessment_events = events_by_assessment.get(assessment.id, [])
        record_events = [entry for entry in assessment_events if entry.event_type == "recorded"]
        if len(record_events) != 1:
            missing_record_events.append(assessment.assessment_code)
        outcome_counts[assessment.outcome] = outcome_counts.get(assessment.outcome, 0) + 1
        items.append({
            "assessment_id": assessment.id,
            "assessment_code": assessment.assessment_code,
            "assessment_type": assessment.assessment_type,
            "assessing_organization": assessment.assessing_organization,
            "assessment_reference": assessment.assessment_reference,
            "assessment_date": assessment.assessment_date,
            "scope": assessment.scope,
            "criteria": assessment.criteria,
            "outcome": assessment.outcome,
            "summary": assessment.summary,
            "findings": finding_items,
            "event_count_through_period_end": len(assessment_events),
            "traceability_status": (
                "attention_required"
                if len(record_events) != 1 or any(
                    finding["traceability_status"] == "link_missing" for finding in finding_items
                )
                else "consistent"
            ),
        })
    return {
        "assessment_count": len(items),
        "outcome_counts": outcome_counts,
        "finding_count": sum(len(item["findings"]) for item in items),
        "formal_nc_finding_count": sum(
            finding["formal_nc_required"] for item in items for finding in item["findings"]
        ),
        "missing_nc_link_count": len(missing_links),
        "missing_nc_links": missing_links,
        "missing_record_event_assessment_codes": missing_record_events,
        "event_count": len(events),
        "link_count": len(links),
        "items": items,
        "traceability_status": "attention_required" if missing_links or missing_record_events else "consistent",
    }


async def _capture_management_review_external_assessment_inputs(
    db: AsyncSession, review: ManagementReview
) -> dict:
    assessment_query, event_query = _management_review_external_assessment_queries(
        review.period_start, review.period_end
    )
    assessments = await _load_complete_management_review_rows(db, assessment_query)
    if assessments:
        events = await _load_complete_management_review_rows(db, event_query.where(
            LaboratoryExternalAssessmentEvent.assessment_id.in_([item.id for item in assessments])
        ))
        links = await _load_complete_management_review_rows(db, select(
            LaboratoryExternalAssessmentFindingLink
        ).where(
            LaboratoryExternalAssessmentFindingLink.assessment_id.in_([item.id for item in assessments]),
            LaboratoryExternalAssessmentFindingLink.linked_at <= review.period_end,
        ).order_by(
            LaboratoryExternalAssessmentFindingLink.assessment_id.asc(),
            LaboratoryExternalAssessmentFindingLink.id.asc(),
        ))
    else:
        events = []
        links = []
    return {
        "external_assessments": _management_review_external_assessment_snapshot(
            assessments, events, links
        )
    }


def _management_review_governance_queries(period_start: datetime, period_end: datetime):
    impartiality = (
        select(LaboratoryImpartialityRisk)
        .where(LaboratoryImpartialityRisk.created_at <= period_end)
        .order_by(LaboratoryImpartialityRisk.created_at.asc(), LaboratoryImpartialityRisk.id.asc())
    )
    confidentiality = (
        select(LaboratoryConfidentialityRecord)
        .where(
            LaboratoryConfidentialityRecord.created_at <= period_end,
            LaboratoryConfidentialityRecord.effective_at <= period_end,
            or_(
                LaboratoryConfidentialityRecord.expires_at.is_(None),
                LaboratoryConfidentialityRecord.expires_at >= period_start,
            ),
        )
        .order_by(
            LaboratoryConfidentialityRecord.effective_at.asc(),
            LaboratoryConfidentialityRecord.id.asc(),
        )
    )
    return impartiality, confidentiality


def _management_review_governance_audit_query(
    impartiality_ids: list[int], confidentiality_ids: list[int], period_end: datetime
):
    conditions = []
    if impartiality_ids:
        conditions.append(and_(
            AuditLog.entity_type == "laboratory_impartiality_risk",
            AuditLog.entity_id.in_([str(value) for value in impartiality_ids]),
        ))
    if confidentiality_ids:
        conditions.append(and_(
            AuditLog.entity_type == "laboratory_confidentiality_record",
            AuditLog.entity_id.in_([str(value) for value in confidentiality_ids]),
        ))
    if not conditions:
        return select(AuditLog).where(False)
    return (
        select(AuditLog)
        .where(or_(*conditions), AuditLog.created_at <= period_end)
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
    )


def _management_review_governance_snapshot(
    impartiality_risks: list, confidentiality_records: list,
    audit_events: list, period_end: datetime,
) -> dict:
    ordered_events = sorted(
        (entry for entry in audit_events if entry.created_at <= period_end),
        key=lambda entry: (entry.created_at, entry.id or 0),
    )
    risk_items = []
    risk_status_counts: dict[str, int] = {}
    missing_governance_creation_events = []
    for item in impartiality_risks:
        events = [
            entry for entry in ordered_events
            if str(entry.action).startswith("laboratory.impartiality_risk.")
            and str(entry.entity_id) == str(item.id)
        ]
        created_events = [entry for entry in events if str(entry.action) == "laboratory.impartiality_risk.create"]
        review_events = [entry for entry in events if str(entry.action) == "laboratory.impartiality_risk.review"]
        if len(created_events) != 1:
            missing_governance_creation_events.append(f"impartiality:{item.id}")
        latest = review_events[-1] if review_events else None
        details = latest.details or {} if latest is not None else {}
        status_as_of = details.get("decision", "identified") if latest is not None else "identified"
        residual_score = details.get("residual_score") if latest is not None else None
        risk_status_counts[status_as_of] = risk_status_counts.get(status_as_of, 0) + 1
        risk_items.append({
            "risk_id": item.id,
            "risk_code": item.risk_code,
            "category": item.category,
            "activity_scope": item.activity_scope,
            "risk_source": item.risk_source,
            "risk_description": item.risk_description,
            "affected_party": item.affected_party,
            "inherent_score": item.inherent_likelihood * item.inherent_impact,
            "residual_score_as_of_period_end": residual_score,
            "status_as_of_period_end": status_as_of,
            "status_at_capture": item.status,
            "owner_user_id": item.owner_user_id,
            "reviewed_by_as_of_period_end": latest.actor_user_id if latest is not None else None,
            "reviewed_at_as_of_period_end": latest.created_at if latest is not None else None,
            "review_event_count_through_period_end": len(review_events),
            "traceability_status": "consistent" if len(created_events) == 1 else "attention_required",
        })

    confidentiality_items = []
    confidentiality_status_counts: dict[str, int] = {}
    for item in confidentiality_records:
        events = [
            entry for entry in ordered_events
            if str(entry.action).startswith("laboratory.confidentiality_record.")
            and str(entry.entity_id) == str(item.id)
        ]
        created_events = [entry for entry in events if str(entry.action) == "laboratory.confidentiality_record.create"]
        review_events = [entry for entry in events if str(entry.action) == "laboratory.confidentiality_record.review"]
        if len(created_events) != 1:
            missing_governance_creation_events.append(f"confidentiality:{item.id}")
        latest = review_events[-1] if review_events else None
        decision = (latest.details or {}).get("decision") if latest is not None else None
        status_as_of = decision or "draft"
        confidentiality_status_counts[status_as_of] = confidentiality_status_counts.get(status_as_of, 0) + 1
        confidentiality_items.append({
            "record_id": item.id,
            "record_code": item.record_code,
            "record_type": item.record_type,
            "subject_reference": item.subject_reference,
            "information_scope": item.information_scope,
            "effective_at": item.effective_at,
            "expires_at": item.expires_at,
            "status_as_of_period_end": status_as_of,
            "status_at_capture": item.status,
            "reviewed_by_as_of_period_end": latest.actor_user_id if latest is not None else None,
            "reviewed_at_as_of_period_end": latest.created_at if latest is not None else None,
            "review_event_count_through_period_end": len(review_events),
            "traceability_status": "consistent" if len(created_events) == 1 else "attention_required",
        })

    risk_review_event_count = sum(item["review_event_count_through_period_end"] for item in risk_items)
    confidentiality_review_event_count = sum(item["review_event_count_through_period_end"] for item in confidentiality_items)
    return {
        "impartiality_risk_count": len(risk_items),
        "impartiality_status_counts_as_of_period_end": risk_status_counts,
        "inherent_impartiality_score_counts": {
            str(score): sum(item.inherent_likelihood * item.inherent_impact == score for item in impartiality_risks)
            for score in sorted({item.inherent_likelihood * item.inherent_impact for item in impartiality_risks})
        },
        "impartiality_action_required_count_as_of_period_end": sum(
            item["status_as_of_period_end"] == "action_required" for item in risk_items
        ),
        "impartiality_review_event_count": risk_review_event_count,
        "confidentiality_record_count": len(confidentiality_items),
        "confidentiality_status_counts_as_of_period_end": confidentiality_status_counts,
        "confidentiality_records_not_approved_as_of_period_end_count": sum(
            item["status_as_of_period_end"] != "approved" for item in confidentiality_items
        ),
        "confidentiality_review_event_count": confidentiality_review_event_count,
        "audit_event_count": len(audit_events),
        "missing_creation_audit_event_records": missing_governance_creation_events,
        "impartiality_risks": risk_items,
        "confidentiality_records": confidentiality_items,
        "historical_event_reconstruction": True,
        "traceability_status": "consistent" if not missing_governance_creation_events else "attention_required",
    }


async def _capture_management_review_governance_inputs(
    db: AsyncSession, review: ManagementReview
) -> dict:
    impartiality_query, confidentiality_query = _management_review_governance_queries(
        review.period_start, review.period_end
    )
    risks = await _load_complete_management_review_rows(db, impartiality_query)
    records = await _load_complete_management_review_rows(db, confidentiality_query)
    audit_query = _management_review_governance_audit_query(
        [item.id for item in risks], [item.id for item in records], review.period_end
    )
    audit_events = await _load_complete_management_review_rows(db, audit_query)
    return {
        "impartiality_and_confidentiality": _management_review_governance_snapshot(
            risks, records, audit_events, review.period_end
        )
    }


def _management_review_workload_queries(period_start: datetime, period_end: datetime):
    samples = (
        select(Sample)
        .where(
            Sample.received_at >= period_start,
            Sample.received_at <= period_end,
        )
        .order_by(Sample.received_at.asc(), Sample.id.asc())
    )
    activity = (
        select(AuditLog)
        .where(
            AuditLog.entity_type.in_(["sample", "test_task"]),
            AuditLog.created_at >= period_start,
            AuditLog.created_at <= period_end,
        )
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
    )
    return samples, activity


def _management_review_workload_snapshot(samples: list, activity_events: list, period_start: datetime, period_end: datetime) -> dict:
    events = [
        item for item in sorted(activity_events, key=lambda row: (row.created_at, row.id or 0))
        if period_start <= item.created_at <= period_end
    ]
    sample_create_events: dict[str, int] = {}
    task_action_counts: dict[str, int] = {}
    task_events = []
    for item in events:
        if item.entity_type == "sample" and item.action == "sample.create":
            sample_create_events[str(item.entity_id)] = sample_create_events.get(str(item.entity_id), 0) + 1
        if item.entity_type == "test_task":
            task_action_counts[item.action] = task_action_counts.get(item.action, 0) + 1
            task_events.append({
                "event_id": item.id,
                "task_id": int(item.entity_id) if str(item.entity_id).isdigit() else None,
                "action": item.action,
                "actor_user_id": item.actor_user_id,
                "occurred_at": item.created_at,
                "details": dict(item.details or {}),
            })
    missing_sample_create_events = [
        item.id for item in samples if sample_create_events.get(str(item.id), 0) != 1
    ]
    model_quantity: dict[str, int] = {}
    for item in samples:
        model_quantity[item.model] = model_quantity.get(item.model, 0) + item.quantity
    return {
        "sample_received_count": len(samples),
        "sample_quantity_received": sum(item.quantity for item in samples),
        "sample_model_counts": {
            model: sum(item.model == model for item in samples)
            for model in sorted({item.model for item in samples})
        },
        "sample_quantity_by_model": model_quantity,
        "task_activity_event_counts": task_action_counts,
        "task_created_count": task_action_counts.get("task.create", 0),
        "task_started_count": task_action_counts.get("task.start", 0),
        "task_completed_count": task_action_counts.get("task.complete", 0),
        "task_cancelled_count": task_action_counts.get("task.cancel", 0),
        "task_execution_hold_count": task_action_counts.get("task.execution_hold", 0),
        "task_execution_resume_count": task_action_counts.get("task.execution_resume", 0),
        "task_reassignment_count": task_action_counts.get("task.reassign", 0),
        "task_activity_events": task_events,
        "missing_sample_creation_audit_ids": missing_sample_create_events,
        "traceability_status": "consistent" if not missing_sample_create_events and all(
            event["task_id"] is not None and event["actor_user_id"] > 0 for event in task_events
        ) else "attention_required",
    }


def _management_review_pt_ilc_queries(period_end: datetime):
    programs = select(ProficiencyTestingProgram).where(
        ProficiencyTestingProgram.created_at <= period_end
    ).order_by(ProficiencyTestingProgram.created_at.asc(), ProficiencyTestingProgram.id.asc())
    submissions = select(ProficiencyTestingSubmission).where(
        ProficiencyTestingSubmission.submitted_at <= period_end
    ).order_by(ProficiencyTestingSubmission.submitted_at.asc(), ProficiencyTestingSubmission.id.asc())
    evaluations = select(ProficiencyTestingEvaluation).where(
        ProficiencyTestingEvaluation.evaluated_at <= period_end
    ).order_by(ProficiencyTestingEvaluation.evaluated_at.asc(), ProficiencyTestingEvaluation.id.asc())
    reviews = select(ProficiencyTestingReview).where(
        ProficiencyTestingReview.reviewed_at <= period_end
    ).order_by(ProficiencyTestingReview.reviewed_at.asc(), ProficiencyTestingReview.id.asc())
    events = select(ProficiencyTestingEvent).where(
        ProficiencyTestingEvent.occurred_at <= period_end
    ).order_by(ProficiencyTestingEvent.occurred_at.asc(), ProficiencyTestingEvent.id.asc())
    links = select(ProficiencyTestingNCLink).where(
        ProficiencyTestingNCLink.linked_at <= period_end
    ).order_by(ProficiencyTestingNCLink.linked_at.asc(), ProficiencyTestingNCLink.id.asc())
    evidence_files = select(ProficiencyTestingEvidenceFile).where(
        ProficiencyTestingEvidenceFile.uploaded_at <= period_end
    ).order_by(ProficiencyTestingEvidenceFile.uploaded_at.asc(), ProficiencyTestingEvidenceFile.id.asc())
    return programs, submissions, evaluations, reviews, events, links, evidence_files


def _management_review_pt_ilc_snapshot(programs, submissions, evaluations, reviews, events, links, evidence_files, verified_evidence_file_ids, period_end):
    review_by_evaluation = {item.evaluation_id: item for item in reviews}
    link_by_evaluation = {item.evaluation_id: item for item in links}
    submission_by_id = {item.id: item for item in submissions}
    superseded_submission_ids = {
        item.supersedes_submission_id for item in submissions
        if getattr(item, "supersedes_submission_id", None) is not None
    }
    current_submission_ids = {item.id for item in submissions if item.id not in superseded_submission_ids}
    current_evaluations = [item for item in evaluations if item.submission_id in current_submission_ids]
    evaluation_items = [{
        "evaluation_id": item.id, "program_id": item.program_id,
        "submission_id": item.submission_id, "score": item.score,
        "assigned_unit": getattr(item, "assigned_unit", None),
        "evaluation_method": getattr(item, "evaluation_method", "z_score"),
        "proficiency_sd": getattr(item, "proficiency_sd", None),
        "lab_expanded_uncertainty": getattr(item, "lab_expanded_uncertainty", None),
        "provider_expanded_uncertainty": getattr(item, "provider_expanded_uncertainty", None),
        "common_coverage_factor": getattr(item, "common_coverage_factor", None),
        "outcome": item.outcome, "evaluated_by": item.evaluated_by,
        "is_current": item.submission_id in current_submission_ids,
        "supersedes_submission_id": getattr(submission_by_id.get(item.submission_id), "supersedes_submission_id", None),
        "review_id": review_by_evaluation[item.id].id if item.id in review_by_evaluation else None,
        "reviewed_by": review_by_evaluation[item.id].reviewed_by if item.id in review_by_evaluation else None,
        "nonconformity_id": link_by_evaluation[item.id].nonconformity_id if item.id in link_by_evaluation else None,
        "nc_link_status": "linked" if item.id in link_by_evaluation else (
            "required_missing" if item.outcome == "unsatisfactory" else "not_required"
        ),
    } for item in evaluations]
    outcomes = {key: sum(item.outcome == key for item in current_evaluations)
        for key in ("satisfactory", "warning", "unsatisfactory")}
    evidence_by_id = {item.id: item for item in evidence_files}
    missing_evidence_file_count = sum(
        getattr(item, "evidence_file_id", None) is None
        or getattr(item, "evidence_file_id", None) not in evidence_by_id
        or evidence_by_id[getattr(item, "evidence_file_id", None)].program_id != item.program_id
        or evidence_by_id[getattr(item, "evidence_file_id", None)].sha256 != getattr(item, "evidence_sha256", None)
        or evidence_by_id[getattr(item, "evidence_file_id", None)].file_name != getattr(item, "evidence_filename", None)
        or getattr(item, "evidence_file_id", None) not in verified_evidence_file_ids
        for item in submissions
    )
    provider_report_events = [event for event in events
        if getattr(event, "event_type", None) == "provider_report_received"]
    provider_report_integrity_issue_count = 0
    registered_provider_report_ids = set()
    for event in provider_report_events:
        file_id = event.event_data.get("evidence_file_id")
        if type(file_id) is int:
            registered_provider_report_ids.add(file_id)
        evidence = evidence_by_id.get(file_id) if type(file_id) is int else None
        if (evidence is None or evidence.program_id != event.program_id
            or getattr(evidence, "evidence_type", None) != "provider_report"
            or evidence.sha256 != event.event_data.get("sha256")
            or file_id not in verified_evidence_file_ids
            or len((event.event_data.get("report_reference") or "").strip()) < 2
            or len((event.event_data.get("issued_at") or "").strip()) < 10):
            provider_report_integrity_issue_count += 1
    provider_report_integrity_issue_count += sum(
        getattr(item, "evidence_type", None) == "provider_report" and item.id not in registered_provider_report_ids
        for item in evidence_files
    )
    correction_lineage_issue_count = 0
    for item in submissions:
        parent_id = getattr(item, "supersedes_submission_id", None)
        if parent_id is None:
            continue
        parent = submission_by_id.get(parent_id)
        valid_parent = (parent is not None and parent.program_id == item.program_id
            and parent.id < item.id and len((getattr(item, "correction_reason", None) or "").strip()) >= 20)
        valid_event = any(event.event_type == "result_corrected"
            and event.event_data.get("prior_submission_id") == parent_id
            and event.event_data.get("new_submission_id") == item.id
            and event.event_data.get("new_evidence_sha256") == item.evidence_sha256
            and event.event_data.get("correction_reason") == getattr(item, "correction_reason", None)
            and event.actor_user_id == item.submitted_by for event in events)
        if not valid_parent or not valid_event:
            correction_lineage_issue_count += 1
    strategy_review_events = sorted(
        [event for event in events if getattr(event, "event_type", None) == "strategy_reviewed"],
        key=lambda event: (event.occurred_at, event.id)
    )
    program_by_id = {item.id: item for item in programs}
    strategy_review_integrity_issue_count = 0
    for program in programs:
        if hasattr(program, "risk_level"):
            planned_event = next((event for event in events
                if getattr(event, "event_type", None) == "planned" and event.program_id == program.id), None)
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
                strategy_review_integrity_issue_count += 1
    for event in strategy_review_events:
        data = event.event_data
        due_value = data.get("strategy_review_due_at")
        try:
            due_value = datetime.fromisoformat(due_value) if isinstance(due_value, str) else None
        except ValueError:
            due_value = None
        program = program_by_id.get(event.program_id)
        if (program is None or event.actor_user_id == getattr(program, "created_by", None)
            or data.get("risk_level") not in {"low", "medium", "high"}
            or len((data.get("participation_rationale") or "").strip()) < 20
            or type(data.get("participation_frequency_months")) is not int
            or not 1 <= data.get("participation_frequency_months", 0) <= 60
            or len((data.get("interim_monitoring_plan") or "").strip()) < 20
            or due_value is None or due_value.tzinfo is None or due_value <= event.occurred_at):
            strategy_review_integrity_issue_count += 1
    latest_strategy_by_program = {event.program_id: event for event in strategy_review_events}
    def current_strategy_value(program, field):
        event = latest_strategy_by_program.get(program.id)
        if event is not None:
            return event.event_data.get(field)
        return getattr(program, field, None)
    def current_strategy_due(program):
        value = current_strategy_value(program, "strategy_review_due_at")
        if isinstance(value, str):
            try:
                value = datetime.fromisoformat(value)
            except ValueError:
                return None
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            return None
        return value
    risk_level_counts = {key: sum(current_strategy_value(item, "risk_level") == key for item in programs)
        for key in ("low", "medium", "high")}
    risk_plan_missing_count = sum(
        not current_strategy_value(item, "risk_level")
        or len((current_strategy_value(item, "participation_rationale") or "").strip()) < 20
        or not isinstance(current_strategy_value(item, "participation_frequency_months"), int)
        or len((current_strategy_value(item, "interim_monitoring_plan") or "").strip()) < 20
        or current_strategy_due(item) is None
        for item in programs
    )
    overdue_strategy_review_count = sum(
        current_strategy_due(item) is not None
        and current_strategy_due(item) <= period_end and item.status != "closed"
        for item in programs
    )
    strategy_review_due_soon_count = sum(
        current_strategy_due(item) is not None
        and period_end < current_strategy_due(item) <= period_end + timedelta(days=30)
        and item.status != "closed"
        for item in programs
    )
    return {
        "program_count": len(programs), "submission_count": len(submissions),
        "risk_level_counts": risk_level_counts,
        "risk_plan_missing_count": risk_plan_missing_count,
        "strategy_review_count": len(strategy_review_events),
        "strategy_review_integrity_issue_count": strategy_review_integrity_issue_count,
        "strategy_reviews": [{
            "event_id": event.id, "program_id": event.program_id,
            "reviewed_by": event.actor_user_id, "reviewed_at": event.occurred_at,
            **event.event_data, "review_notes": event.notes,
        } for event in strategy_review_events],
        "overdue_strategy_review_count": overdue_strategy_review_count,
        "strategy_review_due_soon_count": strategy_review_due_soon_count,
        "current_submission_count": len(current_submission_ids),
        "superseded_submission_count": len(superseded_submission_ids),
        "correction_count": sum(getattr(item, "supersedes_submission_id", None) is not None for item in submissions),
        "correction_lineage_issue_count": correction_lineage_issue_count,
        "provider_report_count": len(provider_report_events),
        "provider_report_integrity_issue_count": provider_report_integrity_issue_count,
        "evidence_file_count": len(evidence_files),
        "missing_or_mismatched_evidence_file_count": missing_evidence_file_count,
        "evaluation_count": len(evaluations), "current_evaluation_count": len(current_evaluations), "review_count": len(reviews),
        "event_count": len(events), "nonconformity_link_count": len(links),
        "program_type_counts": {key: sum(item.program_type == key for item in programs) for key in ("pt", "ilc")},
        "outcome_counts": outcomes,
        "overdue_unsubmitted_count": sum(
            item.status in {"planned", "in_progress"} and item.due_at < period_end for item in programs
        ),
        "unsatisfactory_without_nc_count": sum(
            item.outcome == "unsatisfactory" and item.id not in link_by_evaluation for item in current_evaluations
        ),
        "evaluation_without_independent_review_count": sum(
            item.id not in review_by_evaluation for item in current_evaluations
        ),
        "evaluations": evaluation_items,
        "traceability_status": "attention_required" if (
            any(item.outcome == "unsatisfactory" and item.id not in link_by_evaluation for item in current_evaluations)
            or any(item.id not in review_by_evaluation for item in current_evaluations)
            or missing_evidence_file_count > 0
            or correction_lineage_issue_count > 0
            or provider_report_integrity_issue_count > 0
            or strategy_review_integrity_issue_count > 0
        ) else "consistent",
    }


async def _capture_management_review_pt_ilc_inputs(db: AsyncSession, review: ManagementReview) -> dict:
    queries = _management_review_pt_ilc_queries(review.period_end)
    rows = [await _load_complete_management_review_rows(db, query) for query in queries]
    programs, submissions, evaluations, reviews, events, links, evidence_files = rows
    from app.api.laboratory_proficiency_testing import _ptilc_evidence_root, _verify_ptilc_evidence_file
    verified_evidence_file_ids = {
        item.id for item in evidence_files
        if _verify_ptilc_evidence_file(item, _ptilc_evidence_root())
    }
    return {"proficiency_testing_and_interlaboratory_comparisons":
        _management_review_pt_ilc_snapshot(programs, submissions, evaluations, reviews, events, links,
            evidence_files, verified_evidence_file_ids, review.period_end)}


async def _capture_management_review_workload_inputs(db: AsyncSession, review: ManagementReview) -> dict:
    samples_query, activity_query = _management_review_workload_queries(
        review.period_start, review.period_end
    )
    samples = await _load_complete_management_review_rows(db, samples_query)
    activity_events = await _load_complete_management_review_rows(db, activity_query)
    return {
        "workload_and_service_volume": _management_review_workload_snapshot(
            samples, activity_events, review.period_start, review.period_end
        )
    }


def _management_review_method_assurance_queries(period_end: datetime):
    validations = (
        select(MethodValidation)
        .where(MethodValidation.created_at <= period_end)
        .order_by(MethodValidation.created_at.asc(), MethodValidation.id.asc())
    )
    changes = (
        select(MethodChangeImpactAssessment)
        .where(MethodChangeImpactAssessment.created_at <= period_end)
        .order_by(MethodChangeImpactAssessment.created_at.asc(), MethodChangeImpactAssessment.id.asc())
    )
    return validations, changes


def _management_review_method_assurance_audit_query(
    validation_ids: list[int], change_ids: list[int], period_end: datetime
):
    conditions = []
    if validation_ids:
        conditions.append(and_(
            AuditLog.entity_type == "method_validation",
            AuditLog.entity_id.in_([str(value) for value in validation_ids]),
        ))
    if change_ids:
        conditions.append(and_(
            AuditLog.entity_type == "method_change_impact",
            AuditLog.entity_id.in_([str(value) for value in change_ids]),
        ))
    if not conditions:
        return select(AuditLog).where(False)
    return (
        select(AuditLog)
        .where(or_(*conditions), AuditLog.created_at <= period_end)
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
    )


def _management_review_method_assurance_snapshot(
    validations: list, changes: list, change_events: list, audit_events: list, period_end: datetime
) -> dict:
    audit_by_entity: dict[tuple[str, str], list] = {}
    for event in sorted(audit_events, key=lambda item: (item.created_at, item.id or 0)):
        if event.created_at <= period_end:
            audit_by_entity.setdefault((event.entity_type, str(event.entity_id)), []).append(event)
    validation_items = []
    validation_status_counts: dict[str, int] = {}
    missing_validation_audit_ids = []
    for item in validations:
        events = audit_by_entity.get(("method_validation", str(item.id)), [])
        creates = [event for event in events if event.action == "laboratory.method_validation.create"]
        reviews = [event for event in events if event.action == "laboratory.method_validation.review"]
        if len(creates) != 1:
            missing_validation_audit_ids.append(item.id)
        latest = reviews[-1] if reviews else None
        status_as_of = (latest.details or {}).get("status", "draft") if latest else "draft"
        if item.reviewed_at is not None and item.reviewed_at <= period_end and len(reviews) != 1:
            missing_validation_audit_ids.append(item.id)
        validation_status_counts[status_as_of] = validation_status_counts.get(status_as_of, 0) + 1
        validation_items.append({
            "validation_id": item.id,
            "validation_code": item.validation_code,
            "method_document_id": item.method_document_id,
            "method_version": item.method_version,
            "activity_type": item.activity_type,
            "intended_use": item.intended_use,
            "product_family": item.product_family,
            "test_stage": item.test_stage,
            "characteristics": item.characteristics,
            "acceptance_criteria": item.acceptance_criteria,
            "protocol_reference": item.protocol_reference,
            "evidence_references": item.evidence_references,
            "status_as_of_period_end": status_as_of,
            "status_at_capture": item.status,
            "conclusion_as_of_period_end": (latest.details or {}).get("conclusion") if latest else None,
            "reviewed_by_as_of_period_end": latest.actor_user_id if latest else None,
            "reviewed_at_as_of_period_end": latest.created_at if latest else None,
        })
    change_events_by_id: dict[int, list] = {}
    for event in sorted(change_events, key=lambda item: (item.created_at, item.id or 0)):
        if event.created_at <= period_end:
            change_events_by_id.setdefault(event.assessment_id, []).append(event)
    change_items = []
    change_status_counts: dict[str, int] = {}
    missing_change_audit_ids = []
    for item in changes:
        events = audit_by_entity.get(("method_change_impact", str(item.id)), [])
        creates = [event for event in events if event.action == "laboratory.method_change_impact.create"]
        reviews = [event for event in events if event.action == "laboratory.method_change_impact.review"]
        applies = [event for event in events if event.action == "laboratory.method_change_impact.apply"]
        if len(creates) != 1:
            missing_change_audit_ids.append(item.id)
        latest = reviews[-1] if reviews else None
        status_as_of = (latest.details or {}).get("status", "pending") if latest else "pending"
        if item.reviewed_at is not None and item.reviewed_at <= period_end and len(reviews) != 1:
            missing_change_audit_ids.append(item.id)
        change_status_counts[status_as_of] = change_status_counts.get(status_as_of, 0) + 1
        change_items.append({
            "assessment_id": item.id,
            "change_code": item.change_code,
            "method_document_id": item.method_document_id,
            "from_version": item.from_version,
            "to_version": item.to_version,
            "change_summary": item.change_summary,
            "technical_change_details": item.technical_change_details,
            "impact_evaluation": item.impact_evaluation,
            "evidence_references": item.evidence_references,
            "affected_template_ids": item.affected_template_ids,
            "affected_task_ids": item.affected_task_ids,
            "affected_report_ids": item.affected_report_ids,
            "proposed_disposition_as_of_period_end": (latest.details or {}).get("disposition") if latest else None,
            "review_conclusion_as_of_period_end": (latest.details or {}).get("review_conclusion") if latest else None,
            "status_as_of_period_end": status_as_of,
            "status_at_capture": item.status,
            "reviewed_by_as_of_period_end": latest.actor_user_id if latest else None,
            "reviewed_at_as_of_period_end": latest.created_at if latest else None,
            "event_count_through_period_end": len(change_events_by_id.get(item.id, [])),
            "applied_event_count_through_period_end": sum(
                event.event_type == "impact_assessment_applied"
                for event in change_events_by_id.get(item.id, [])
            ),
        })
    return {
        "method_validation_count": len(validation_items),
        "method_validation_status_counts_as_of_period_end": validation_status_counts,
        "method_validation_needs_action_count": validation_status_counts.get("needs_action", 0),
        "method_change_assessment_count": len(change_items),
        "method_change_status_counts_as_of_period_end": change_status_counts,
        "method_change_revalidation_required_count": sum(
            item["proposed_disposition_as_of_period_end"] == "revalidation_required" for item in change_items
        ),
        "method_change_retest_required_count": sum(
            item["proposed_disposition_as_of_period_end"] == "retest_required" for item in change_items
        ),
        "method_change_withdraw_method_count": sum(
            item["proposed_disposition_as_of_period_end"] == "withdraw_method" for item in change_items
        ),
        "method_validations": validation_items,
        "method_change_assessments": change_items,
        "method_change_events": [{
            "event_id": event.id,
            "assessment_id": event.assessment_id,
            "event_type": event.event_type,
            "details": event.details,
            "actor_id": event.actor_id,
            "created_at": event.created_at,
        } for rows in change_events_by_id.values() for event in rows],
        "missing_method_validation_audit_ids": sorted(set(missing_validation_audit_ids)),
        "missing_method_change_audit_ids": sorted(set(missing_change_audit_ids)),
        "traceability_status": "consistent" if not missing_validation_audit_ids and not missing_change_audit_ids else "attention_required",
    }


async def _capture_management_review_method_assurance_inputs(db: AsyncSession, review: ManagementReview) -> dict:
    validation_query, change_query = _management_review_method_assurance_queries(review.period_end)
    validations = await _load_complete_management_review_rows(db, validation_query)
    changes = await _load_complete_management_review_rows(db, change_query)
    audit_query = _management_review_method_assurance_audit_query(
        [item.id for item in validations], [item.id for item in changes], review.period_end
    )
    audit_events = await _load_complete_management_review_rows(db, audit_query)
    change_events_query = (
        select(MethodChangeImpactEvent)
        .where(
            MethodChangeImpactEvent.assessment_id.in_([item.id for item in changes]),
            MethodChangeImpactEvent.created_at <= review.period_end,
        )
        .order_by(MethodChangeImpactEvent.created_at.asc(), MethodChangeImpactEvent.id.asc())
        if changes else select(MethodChangeImpactEvent).where(False)
    )
    change_events = await _load_complete_management_review_rows(db, change_events_query)
    return {
        "method_validation_and_change_control": _management_review_method_assurance_snapshot(
            validations, changes, change_events, audit_events, review.period_end
        )
    }


def _management_review_uncertainty_queries(period_end: datetime):
    return (
        select(MeasurementUncertaintyAssessment)
        .where(MeasurementUncertaintyAssessment.created_at <= period_end)
        .order_by(
            MeasurementUncertaintyAssessment.created_at.asc(),
            MeasurementUncertaintyAssessment.id.asc(),
        )
    )


def _management_review_uncertainty_audit_query(assessment_ids: list[int], period_end: datetime):
    if not assessment_ids:
        return select(AuditLog).where(False)
    return (
        select(AuditLog)
        .where(
            AuditLog.entity_type == "measurement_uncertainty",
            AuditLog.entity_id.in_([str(value) for value in assessment_ids]),
            AuditLog.created_at <= period_end,
        )
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
    )


def _management_review_uncertainty_snapshot(assessments: list, audit_events: list, period_end: datetime) -> dict:
    events_by_assessment: dict[str, list] = {}
    for event in sorted(audit_events, key=lambda item: (item.created_at, item.id or 0)):
        if event.created_at <= period_end:
            events_by_assessment.setdefault(str(event.entity_id), []).append(event)
    items = []
    missing_creation_ids = []
    missing_review_ids = []
    status_counts: dict[str, int] = {}
    for item in assessments:
        events = events_by_assessment.get(str(item.id), [])
        creates = [event for event in events if event.action == "laboratory.uncertainty.create"]
        reviews = [event for event in events if event.action == "laboratory.uncertainty.review"]
        if len(creates) != 1:
            missing_creation_ids.append(item.id)
        latest_review = reviews[-1] if reviews else None
        status_as_of = (
            (latest_review.details or {}).get("status", "draft")
            if latest_review else "draft"
        )
        if item.reviewed_at is not None and item.reviewed_at <= period_end and len(reviews) != 1:
            missing_review_ids.append(item.id)
        status_counts[status_as_of] = status_counts.get(status_as_of, 0) + 1
        items.append({
            "assessment_id": item.id,
            "assessment_code": item.assessment_code,
            "method_validation_id": item.method_validation_id,
            "measurand": item.measurand,
            "measurement_range": item.measurement_range,
            "unit": item.unit,
            "budget_components": item.budget_components,
            "combined_standard_uncertainty": item.combined_standard_uncertainty,
            "coverage_factor": item.coverage_factor,
            "expanded_uncertainty": item.expanded_uncertainty,
            "effective_degrees_of_freedom": item.effective_degrees_of_freedom,
            "confidence_level": item.confidence_level,
            "decision_rule": item.decision_rule,
            "status_as_of_period_end": status_as_of,
            "status_at_capture": item.status,
            "conclusion_as_of_period_end": (latest_review.details or {}).get("conclusion") if latest_review else None,
            "reviewed_by_as_of_period_end": latest_review.actor_user_id if latest_review else None,
            "reviewed_at_as_of_period_end": latest_review.created_at if latest_review else None,
        })
    return {
        "uncertainty_assessment_count": len(items),
        "uncertainty_status_counts_as_of_period_end": status_counts,
        "uncertainty_needs_action_count_as_of_period_end": status_counts.get("needs_action", 0),
        "uncertainty_rejected_count_as_of_period_end": status_counts.get("rejected", 0),
        "uncertainty_approved_count_as_of_period_end": status_counts.get("approved", 0),
        "uncertainty_assessments": items,
        "missing_creation_audit_assessment_ids": missing_creation_ids,
        "missing_review_audit_assessment_ids": missing_review_ids,
        "traceability_status": "consistent" if not missing_creation_ids and not missing_review_ids else "attention_required",
    }


async def _capture_management_review_uncertainty_inputs(db: AsyncSession, review: ManagementReview) -> dict:
    assessments = await _load_complete_management_review_rows(
        db, _management_review_uncertainty_queries(review.period_end)
    )
    audit_events = await _load_complete_management_review_rows(
        db, _management_review_uncertainty_audit_query(
            [item.id for item in assessments], review.period_end
        )
    )
    return {
        "measurement_uncertainty": _management_review_uncertainty_snapshot(
            assessments, audit_events, review.period_end
        )
    }


def _management_review_environmental_queries(period_start: datetime, period_end: datetime):
    limits = (
        select(EnvironmentalConditionLimit)
        .where(
            EnvironmentalConditionLimit.created_at <= period_end,
            EnvironmentalConditionLimit.effective_from <= period_end,
            or_(
                EnvironmentalConditionLimit.effective_until.is_(None),
                EnvironmentalConditionLimit.effective_until > period_start,
            ),
        )
        .order_by(
            EnvironmentalConditionLimit.location.asc(),
            EnvironmentalConditionLimit.parameter.asc(),
            EnvironmentalConditionLimit.effective_from.asc(),
            EnvironmentalConditionLimit.id.asc(),
        )
    )
    readings = (
        select(EnvironmentalConditionReading)
        .where(
            EnvironmentalConditionReading.measured_at >= period_start,
            EnvironmentalConditionReading.measured_at <= period_end,
        )
        .order_by(EnvironmentalConditionReading.measured_at.asc(), EnvironmentalConditionReading.id.asc())
    )
    return limits, readings


def _management_review_environmental_audit_query(
    limit_ids: list[int], reading_ids: list[int], period_end: datetime
):
    conditions = []
    if limit_ids:
        conditions.append(and_(
            AuditLog.entity_type == "environmental_limit",
            AuditLog.entity_id.in_([str(value) for value in limit_ids]),
        ))
    if reading_ids:
        conditions.append(and_(
            AuditLog.entity_type == "environmental_reading",
            AuditLog.entity_id.in_([str(value) for value in reading_ids]),
        ))
    if not conditions:
        return select(AuditLog).where(False)
    return (
        select(AuditLog)
        .where(or_(*conditions), AuditLog.created_at <= period_end)
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
    )


def _management_review_environmental_snapshot(limits: list, readings: list, audit_events: list, period_end: datetime, impact_events: list | None = None) -> dict:
    events_by_entity: dict[tuple[str, str], list] = {}
    for event in sorted(audit_events, key=lambda item: (item.created_at, item.id or 0)):
        if event.created_at <= period_end:
            events_by_entity.setdefault((event.entity_type, str(event.entity_id)), []).append(event)
    limit_items = []
    missing_limit_audit_ids = []
    limit_status_counts: dict[str, int] = {}
    for limit in limits:
        events = events_by_entity.get(("environmental_limit", str(limit.id)), [])
        created = [event for event in events if event.action == "laboratory.environment.limit.create"]
        reviews = [event for event in events if event.action == "laboratory.environment.limit.review"]
        if len(created) != 1:
            missing_limit_audit_ids.append(limit.id)
        latest_review = reviews[-1] if reviews else None
        status_as_of = (latest_review.details or {}).get("status", "draft") if latest_review else "draft"
        limit_status_counts[status_as_of] = limit_status_counts.get(status_as_of, 0) + 1
        limit_items.append({
            "limit_id": limit.id,
            "limit_code": limit.limit_code,
            "location": limit.location,
            "parameter": limit.parameter,
            "unit": limit.unit,
            "minimum_value": limit.minimum_value,
            "maximum_value": limit.maximum_value,
            "effective_from": limit.effective_from,
            "effective_until": limit.effective_until,
            "status_as_of_period_end": status_as_of,
            "status_at_capture": limit.status,
            "created_by": limit.created_by,
            "reviewed_by_as_of_period_end": latest_review.actor_user_id if latest_review else None,
            "reviewed_at_as_of_period_end": latest_review.created_at if latest_review else None,
            "method_reference": limit.method_reference,
            "audit_event_count": len(events),
        })
    reading_items = []
    missing_reading_audit_ids = []
    impact_events = impact_events or []
    impact_events_by_nc: dict[int, list] = {}
    for event in sorted(impact_events, key=lambda item: (item.created_at, item.id or 0)):
        if event.created_at <= period_end:
            impact_events_by_nc.setdefault(event.nonconformity_id, []).append(event)
    excursion_nc_ids = sorted({item.nonconformity_id for item in readings if item.nonconformity_id is not None})
    for reading in readings:
        events = events_by_entity.get(("environmental_reading", str(reading.id)), [])
        record_events = [event for event in events if event.action == "laboratory.environment.reading.record"]
        if len(record_events) != 1:
            missing_reading_audit_ids.append(reading.id)
        details = record_events[0].details if len(record_events) == 1 and isinstance(record_events[0].details, dict) else {}
        reading_items.append({
            "reading_id": reading.id,
            "limit_id": reading.limit_id,
            "measured_value": reading.measured_value,
            "measured_at": reading.measured_at,
            "instrument_reference": reading.instrument_reference,
            "within_limits": reading.within_limits,
            "nonconformity_id": reading.nonconformity_id,
            "recorded_by": reading.recorded_by,
            "recorded_at": reading.recorded_at,
            "audit_snapshot_present": bool(details),
            "audit_snapshot_sha256": _management_review_content_sha256(details) if details else None,
        })
    return {
        "environmental_limit_count": len(limit_items),
        "environmental_limit_status_counts_as_of_period_end": limit_status_counts,
        "environmental_reading_count": len(reading_items),
        "environmental_excursion_count": sum(not item.within_limits for item in readings),
        "environmental_excursion_nonconformity_count": len(excursion_nc_ids),
        "environmental_excursion_nonconformity_ids": excursion_nc_ids,
        "environmental_impact_assessment_event_count": sum(len(impact_events_by_nc.get(nc_id, [])) for nc_id in excursion_nc_ids),
        "environmental_impact_assessment_events": [{
            "event_id": event.id,
            "nonconformity_id": event.nonconformity_id,
            "event_type": event.event_type,
            "details": dict(event.details or {}),
            "actor_id": event.actor_id,
            "created_at": event.created_at,
        } for nc_id in excursion_nc_ids for event in impact_events_by_nc.get(nc_id, [])],
        "environmental_limits": limit_items,
        "environmental_readings": reading_items,
        "missing_limit_audit_ids": missing_limit_audit_ids,
        "missing_reading_audit_ids": missing_reading_audit_ids,
        "traceability_status": "consistent" if not missing_limit_audit_ids and not missing_reading_audit_ids else "attention_required",
    }


async def _capture_management_review_environmental_inputs(db: AsyncSession, review: ManagementReview) -> dict:
    limits_query, readings_query = _management_review_environmental_queries(
        review.period_start, review.period_end
    )
    limits = await _load_complete_management_review_rows(db, limits_query)
    readings = await _load_complete_management_review_rows(db, readings_query)
    audit_query = _management_review_environmental_audit_query(
        [item.id for item in limits], [item.id for item in readings], review.period_end
    )
    audit_events = await _load_complete_management_review_rows(db, audit_query)
    excursion_nc_ids = sorted({item.nonconformity_id for item in readings if item.nonconformity_id is not None})
    impact_query = (
        select(NonconformityEvent)
        .where(
            NonconformityEvent.nonconformity_id.in_(excursion_nc_ids),
            NonconformityEvent.event_type == "environmental_impact_assessment_reviewed",
            NonconformityEvent.created_at <= review.period_end,
        )
        .order_by(NonconformityEvent.created_at.asc(), NonconformityEvent.id.asc())
        if excursion_nc_ids else select(NonconformityEvent).where(False)
    )
    impact_events = await _load_complete_management_review_rows(db, impact_query)
    return {
        "environmental_conditions": _management_review_environmental_snapshot(
            limits, readings, audit_events, review.period_end, impact_events
        )
    }


def _management_review_technical_scope_queries(period_end: datetime):
    scopes = (
        select(LaboratoryTechnicalScope)
        .where(LaboratoryTechnicalScope.created_at <= period_end)
        .order_by(
            LaboratoryTechnicalScope.scope_code.asc(),
            LaboratoryTechnicalScope.revision.asc(),
            LaboratoryTechnicalScope.id.asc(),
        )
    )
    return scopes


def _management_review_technical_scope_audit_query(scope_ids: list[int], period_end: datetime):
    if not scope_ids:
        return select(AuditLog).where(False)
    return (
        select(AuditLog)
        .where(
            AuditLog.entity_type == "laboratory_technical_scope",
            AuditLog.entity_id.in_([str(value) for value in scope_ids]),
            AuditLog.created_at <= period_end,
        )
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
    )


def _management_review_technical_scope_snapshot(scopes: list, audit_events: list, period_end: datetime) -> dict:
    events_by_scope: dict[str, list] = {}
    for entry in sorted(audit_events, key=lambda item: (item.created_at, item.id or 0)):
        if entry.created_at <= period_end:
            events_by_scope.setdefault(str(entry.entity_id), []).append(entry)
    items = []
    missing_creation_events = []
    missing_approval_events = []
    status_counts: dict[str, int] = {}
    for scope in scopes:
        events = events_by_scope.get(str(scope.id), [])
        creates = [event for event in events if event.action == "laboratory.technical_scope.create"]
        approvals = [event for event in events if event.action == "laboratory.technical_scope.approve"]
        if len(creates) != 1:
            missing_creation_events.append(scope.id)
        if scope.approved_at is not None and scope.approved_at <= period_end and len(approvals) != 1:
            missing_approval_events.append(scope.id)
        status_as_of = "draft"
        approved_event = approvals[-1] if approvals else None
        if approved_event is not None:
            status_as_of = "active"
        superseded_by = None
        for candidate in audit_events:
            if candidate.created_at > period_end:
                continue
            if candidate.action != "laboratory.technical_scope.approve":
                continue
            superseded_ids = (candidate.details or {}).get("superseded_ids", [])
            if scope.id in superseded_ids:
                status_as_of = "superseded"
                superseded_by = candidate.entity_id
                break
        status_counts[status_as_of] = status_counts.get(status_as_of, 0) + 1
        items.append({
            "scope_id": scope.id,
            "scope_code": scope.scope_code,
            "revision": scope.revision,
            "product_family": scope.product_family,
            "test_stage": scope.test_stage,
            "test_item": scope.test_item,
            "parameter_code": scope.parameter_code,
            "method_document_id": scope.method_document_id,
            "method_version": scope.method_version,
            "range_min": scope.range_min,
            "range_max": scope.range_max,
            "unit": scope.unit,
            "facility": scope.facility,
            "measurement_uncertainty": scope.measurement_uncertainty,
            "decision_rule": scope.decision_rule,
            "change_reason": scope.change_reason,
            "status_as_of_period_end": status_as_of,
            "status_at_capture": scope.status,
            "superseded_by_scope_id": int(superseded_by) if superseded_by and str(superseded_by).isdigit() else None,
            "created_by": scope.created_by,
            "approved_by_as_of_period_end": approved_event.actor_user_id if approved_event else None,
            "approved_at_as_of_period_end": approved_event.created_at if approved_event else None,
        })
    return {
        "scope_revision_count": len(items),
        "scope_status_counts_as_of_period_end": status_counts,
        "active_scope_count_as_of_period_end": status_counts.get("active", 0),
        "draft_scope_count_as_of_period_end": status_counts.get("draft", 0),
        "superseded_scope_count_as_of_period_end": status_counts.get("superseded", 0),
        "missing_creation_audit_scope_ids": missing_creation_events,
        "missing_approval_audit_scope_ids": missing_approval_events,
        "technical_scopes": items,
        "historical_event_reconstruction": True,
        "traceability_status": "consistent" if not missing_creation_events and not missing_approval_events else "attention_required",
    }


async def _capture_management_review_technical_scope_inputs(db: AsyncSession, review: ManagementReview) -> dict:
    query = _management_review_technical_scope_queries(review.period_end)
    scopes = await _load_complete_management_review_rows(db, query)
    audit_query = _management_review_technical_scope_audit_query(
        [item.id for item in scopes], review.period_end
    )
    events = await _load_complete_management_review_rows(db, audit_query)
    return {
        "technical_scope_and_capability": _management_review_technical_scope_snapshot(
            scopes, events, review.period_end
        )
    }


def _management_review_result_validity_queries(period_start: datetime, period_end: datetime):
    measurements = (
        select(LaboratoryOptocouplerTestRecord)
        .where(
            LaboratoryOptocouplerTestRecord.measured_at >= period_start,
            LaboratoryOptocouplerTestRecord.measured_at <= period_end,
        )
        .order_by(
            LaboratoryOptocouplerTestRecord.measured_at.asc(),
            LaboratoryOptocouplerTestRecord.id.asc(),
        )
    )
    reliability_studies = (
        select(LaboratoryReliabilityStudy)
        .where(
            LaboratoryReliabilityStudy.created_at <= period_end,
            LaboratoryReliabilityStudy.started_at <= period_end,
            or_(
                LaboratoryReliabilityStudy.completed_at.is_(None),
                LaboratoryReliabilityStudy.completed_at >= period_start,
            ),
        )
        .order_by(LaboratoryReliabilityStudy.created_at.asc(), LaboratoryReliabilityStudy.id.asc())
    )
    reliability_observations = (
        select(LaboratoryReliabilityObservation)
        .where(
            LaboratoryReliabilityObservation.observed_at >= period_start,
            LaboratoryReliabilityObservation.observed_at <= period_end,
        )
        .order_by(
            LaboratoryReliabilityObservation.observed_at.asc(),
            LaboratoryReliabilityObservation.id.asc(),
        )
    )
    reliability_events = (
        select(LaboratoryReliabilityEvent)
        .where(
            LaboratoryReliabilityEvent.created_at >= period_start,
            LaboratoryReliabilityEvent.created_at <= period_end,
        )
        .order_by(
            LaboratoryReliabilityEvent.created_at.asc(),
            LaboratoryReliabilityEvent.id.asc(),
        )
    )
    reliability_reports = (
        select(LaboratoryReliabilityReport)
        .where(
            LaboratoryReliabilityReport.created_at >= period_start,
            LaboratoryReliabilityReport.created_at <= period_end,
        )
        .order_by(
            LaboratoryReliabilityReport.created_at.asc(),
            LaboratoryReliabilityReport.id.asc(),
        )
    )
    external_submissions = (
        select(ExternalTestResultSubmission)
        .where(
            ExternalTestResultSubmission.received_at >= period_start,
            ExternalTestResultSubmission.received_at <= period_end,
        )
        .order_by(
            ExternalTestResultSubmission.received_at.asc(),
            ExternalTestResultSubmission.id.asc(),
        )
    )
    external_reviews = (
        select(ExternalTestResultReview)
        .where(
            ExternalTestResultReview.reviewed_at >= period_start,
            ExternalTestResultReview.reviewed_at <= period_end,
        )
        .order_by(
            ExternalTestResultReview.reviewed_at.asc(),
            ExternalTestResultReview.id.asc(),
        )
    )
    return (
        measurements, reliability_studies, reliability_observations,
        reliability_events, reliability_reports, external_submissions, external_reviews,
    )


def _management_review_result_validity_snapshot(
    measurements: list, studies: list, observations: list, events: list,
    reports: list, submissions: list, reviews: list,
) -> dict:
    measurement_items = [{
        "record_id": item.id,
        "sample_id": item.sample_id,
        "task_id": item.task_id,
        "unit_identifier": item.unit_identifier,
        "parameter_code": item.parameter_code,
        "measured_value": item.measured_value,
        "unit": item.unit,
        "lower_limit": item.lower_limit,
        "upper_limit": item.upper_limit,
        "verdict": item.verdict,
        "source_verdict": item.source_verdict,
        "failure_category": item.failure_category,
        "equipment_id": item.equipment_id,
        "method_version": item.method_version,
        "specification_revision": item.specification_revision,
        "import_batch_id": item.import_batch_id,
        "source_file_row": item.source_file_row,
        "measured_at": item.measured_at,
    } for item in measurements]
    study_items = [{
        "study_id": item.id,
        "study_number": item.study_number,
        "sample_id": item.sample_id,
        "test_type": item.test_type,
        "test_standard": item.test_standard,
        "status_at_capture": item.status,
        "started_at": item.started_at,
        "completed_at": item.completed_at,
        "equipment_id": item.equipment_id,
        "method_version": item.method_version,
    } for item in studies]
    observation_items = [{
        "observation_id": item.id,
        "study_id": item.study_id,
        "unit_identifier": item.unit_identifier,
        "observation_time_hours": item.observation_time_hours,
        "result": item.result,
        "measurements": item.measurements,
        "measurement_time_basis": item.measurement_time_basis,
        "import_batch_id": item.import_batch_id,
        "source_file_row": item.source_file_row,
        "observed_at": item.observed_at,
    } for item in observations]
    event_items = [{
        "event_id": item.id,
        "study_id": item.study_id,
        "event_type": item.event_type,
        "reason": item.reason,
        "event_data": item.event_data,
        "actor_user_id": item.actor_user_id,
        "created_at": item.created_at,
    } for item in events]
    report_items = [{
        "report_id": item.id,
        "report_code": item.report_code,
        "version": item.version,
        "study_id": item.study_id,
        "status_at_capture": item.status,
        "snapshot_sha256": item.snapshot_sha256,
        "created_at": item.created_at,
        "technical_reviewed_by": item.technical_reviewed_by,
        "approved_by": item.approved_by,
        "approved_at": item.approved_at,
    } for item in reports]
    submission_items = [{
        "submission_id": item.id,
        "task_id": item.task_id,
        "provider_id": item.provider_id,
        "report_number": item.report_number,
        "report_date": item.report_date,
        "file_name": item.file_name,
        "file_sha256": item.file_sha256,
        "result_summary": item.result_summary,
        "received_by": item.received_by,
        "received_at": item.received_at,
    } for item in submissions]
    review_items = [{
        "review_id": item.id,
        "submission_id": item.submission_id,
        "decision": item.decision,
        "review_notes": item.review_notes,
        "reviewed_by": item.reviewed_by,
        "reviewed_at": item.reviewed_at,
    } for item in reviews]
    verdict_counts: dict[str, int] = {}
    for item in measurements:
        verdict_counts[item.verdict] = verdict_counts.get(item.verdict, 0) + 1
    observation_result_counts: dict[str, int] = {}
    for item in observations:
        observation_result_counts[item.result] = observation_result_counts.get(item.result, 0) + 1
    external_decision_counts: dict[str, int] = {}
    for item in reviews:
        external_decision_counts[item.decision] = external_decision_counts.get(item.decision, 0) + 1
    return {
        "measurement_record_count": len(measurement_items),
        "measurement_verdict_counts": verdict_counts,
        "reliability_study_count": len(study_items),
        "reliability_observation_count": len(observation_items),
        "reliability_event_count": len(event_items),
        "reliability_report_count": len(report_items),
        "reliability_observation_result_counts": observation_result_counts,
        "external_result_submission_count": len(submission_items),
        "external_result_review_count": len(review_items),
        "external_result_decision_counts": external_decision_counts,
        "failed_measurement_count": sum(item.verdict not in {"pass", "passed"} for item in measurements),
        "failed_reliability_observation_count": sum(item.result not in {"pass", "passed"} for item in observations),
        "rejected_external_result_count": sum(item.decision == "rejected" for item in reviews),
        "measurements": measurement_items,
        "reliability_studies": study_items,
        "reliability_observations": observation_items,
        "reliability_events": event_items,
        "reliability_reports": report_items,
        "external_result_submissions": submission_items,
        "external_result_reviews": review_items,
        "traceability_status": "consistent" if all(
            item.equipment_id > 0 and item.method_version and item.method_document_id > 0
            for item in measurements
        ) and all(
            item.study_id > 0 and item.actor_user_id > 0 for item in events
        ) else "attention_required",
    }


async def _capture_management_review_result_validity_inputs(
    db: AsyncSession, review: ManagementReview
) -> dict:
    queries = _management_review_result_validity_queries(
        review.period_start, review.period_end
    )
    results = [await _load_complete_management_review_rows(db, query) for query in queries]
    return {
        "measurement_and_result_validity": _management_review_result_validity_snapshot(
            *results
        )
    }


async def _capture_management_review_provider_and_equipment_inputs(
    db: AsyncSession, review: ManagementReview
) -> dict:
    (evaluation_query, provider_query, equipment_query,
     calibration_query, check_query, maintenance_query) = (
        _management_review_provider_and_equipment_queries(
            review.period_start, review.period_end
        )
    )
    evaluations = await _load_complete_management_review_rows(db, evaluation_query)
    providers = await _load_complete_management_review_rows(db, provider_query)
    equipment = await _load_complete_management_review_rows(db, equipment_query)
    calibrations = await _load_complete_management_review_rows(db, calibration_query)
    checks = await _load_complete_management_review_rows(db, check_query)
    maintenance = await _load_complete_management_review_rows(db, maintenance_query)
    return {
        "external_provider_control": _management_review_provider_snapshot(
            providers, evaluations
        ),
        "equipment_resources": _management_review_equipment_snapshot(
            equipment, calibrations, checks, maintenance
        ),
    }


async def _capture_management_review_complaint_and_personnel_inputs(
    db: AsyncSession, review: ManagementReview
) -> dict:
    complaint_query, complaint_event_query = _management_review_complaint_queries(
        review.period_start, review.period_end
    )
    complaints = await _load_complete_management_review_rows(db, complaint_query)
    complaint_events = await _load_complete_management_review_rows(db, complaint_event_query)
    assessment_query, authorization_query = _management_review_personnel_queries(
        review.period_start, review.period_end
    )
    assessments = await _load_complete_management_review_rows(db, assessment_query)
    authorizations = await _load_complete_management_review_rows(db, authorization_query)
    return {
        "customer_complaints_feedback": _management_review_complaint_snapshot(
            complaints, complaint_events
        ),
        "personnel_competence_resources": _management_review_personnel_snapshot(
            assessments, authorizations
        ),
    }


async def _capture_management_review_source_evidence(
    db: AsyncSession, review: ManagementReview, actor: User
) -> dict:
    """Capture complete period-bounded source inputs immediately before review approval."""
    kpi = await management_review_quality_objectives_input(review.id, actor, db)
    audit = await management_review_audit_input_snapshot(review.id, actor, db)
    risk = await management_review_risk_input_snapshot(review.id, actor, db)
    additional_inputs = await _capture_management_review_complaint_and_personnel_inputs(db, review)
    provider_equipment_inputs = await _capture_management_review_provider_and_equipment_inputs(db, review)
    validity_inputs = await _capture_management_review_result_validity_inputs(db, review)
    governance_inputs = await _capture_management_review_governance_inputs(db, review)
    external_assessment_inputs = await _capture_management_review_external_assessment_inputs(db, review)
    technical_scope_inputs = await _capture_management_review_technical_scope_inputs(db, review)
    environmental_inputs = await _capture_management_review_environmental_inputs(db, review)
    uncertainty_inputs = await _capture_management_review_uncertainty_inputs(db, review)
    method_assurance_inputs = await _capture_management_review_method_assurance_inputs(db, review)
    workload_inputs = await _capture_management_review_workload_inputs(db, review)
    pt_ilc_inputs = await _capture_management_review_pt_ilc_inputs(db, review)

    nc_first = await management_review_nonconformity_capa_input(
        review.id, actor, db, limit=500, offset=0
    )
    nc_items = list(nc_first.get("items", []))
    total = int(nc_first.get("event_count", len(nc_items)))
    offset = len(nc_items)
    while offset < total:
        page = await management_review_nonconformity_capa_input(
            review.id, actor, db, limit=500, offset=offset
        )
        page_items = list(page.get("items", []))
        if not page_items:
            raise HTTPException(409, "Unable to capture complete NC/CAPA event history for management review")
        nc_items.extend(page_items)
        offset += len(page_items)
    nc = {
        key: value for key, value in nc_first.items()
        if key not in {"items", "limit", "offset", "has_more"}
    }
    nc["items"] = nc_items
    nc["captured_event_count"] = len(nc_items)
    nc["complete"] = len(nc_items) == total
    if not nc["complete"]:
        raise HTTPException(409, "NC/CAPA evidence pagination did not produce a complete snapshot")

    sources = {
        "quality_objectives": jsonable_encoder(kpi),
        "internal_audits": jsonable_encoder(audit),
        "nonconformity_capa": jsonable_encoder(nc),
        "risk_opportunities": jsonable_encoder(risk),
        **jsonable_encoder(additional_inputs),
        **jsonable_encoder(provider_equipment_inputs),
        **jsonable_encoder(validity_inputs),
        **jsonable_encoder(governance_inputs),
        **jsonable_encoder(external_assessment_inputs),
        **jsonable_encoder(technical_scope_inputs),
        **jsonable_encoder(environmental_inputs),
        **jsonable_encoder(uncertainty_inputs),
        **jsonable_encoder(method_assurance_inputs),
        **jsonable_encoder(workload_inputs),
        **jsonable_encoder(pt_ilc_inputs),
    }
    return _management_review_source_evidence_manifest(sources, datetime.now(timezone.utc))


async def _management_review_action_follow_up_snapshot(
    review_id: int, actor: User, db: AsyncSession
) -> dict:
    """Return current post-approval action execution and event-history reconciliation."""
    first = await management_review_action_traceability(
        review_id, actor, db, limit=500, offset=0
    )
    items = list(first.get("items", []))
    total = int(first.get("total", len(items)))
    offset = len(items)
    while offset < total:
        page = await management_review_action_traceability(
            review_id, actor, db, limit=500, offset=offset
        )
        page_items = list(page.get("items", []))
        if not page_items:
            raise HTTPException(409, "Unable to capture complete management review action history")
        items.extend(page_items)
        offset += len(page_items)
    status_counts: dict[str, int] = {}
    for item in items:
        status = item.get("status", "unknown")
        status_counts[status] = status_counts.get(status, 0) + 1
    as_of = datetime.now(timezone.utc)
    overdue_count = sum(
        item.get("status") in {"open", "in_progress"}
        and item.get("due_at") is not None
        and item["due_at"] < as_of
        for item in items
    )
    attention_count = sum(
        item.get("traceability_status") != "consistent" for item in items
    )
    return {
        "review_id": review_id,
        "as_of": as_of,
        "total_actions": len(items),
        "status_counts": status_counts,
        "overdue_action_count": overdue_count,
        "traceability_attention_count": attention_count,
        "items": items,
        "complete": len(items) == total,
        "read_only": True,
        "note": "此处为批准后的当前行动项执行状态与只追加事件核对，不纳入批准时来源证据摘要；新增行动项属于评审批准后的执行阶段。",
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
    query = select(InternalAudit).order_by(
        InternalAudit.planned_start.desc(), InternalAudit.id.desc()
    )
    return await _load_complete_management_review_rows(db, query)


@router.get("/internal-audits/paged")
async def list_internal_audits_paged(
    _: Annotated[User, Depends(require_permission("laboratory.audit.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Return a stable, count-aware page of the complete internal-audit register."""
    allowed_statuses = {"planned", "completed", "approved"}
    if status_filter is not None and status_filter not in allowed_statuses:
        raise HTTPException(422, "内部审核状态筛选值无效")
    filters = []
    if status_filter is not None:
        filters.append(InternalAudit.status == status_filter)
    total = await db.scalar(
        select(func.count(InternalAudit.id)).where(*filters)
    )
    query = (
        select(InternalAudit)
        .where(*filters)
        .order_by(InternalAudit.planned_start.desc(), InternalAudit.id.desc())
        .offset(offset)
        .limit(limit)
    )
    items = list((await db.scalars(query)).all())
    return {
        "items": items,
        "total": total or 0,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < (total or 0),
    }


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







def _quality_objective_corrective_action_traceability_status(target_met: object, corrective_action_required: bool, linked: bool = False) -> str:
    """Expose follow-up gaps without inferring an NC/CAPA link not stored on KPI rows."""
    if target_met is False or corrective_action_required:
        return "linked" if linked else "linkage_not_recorded"
    if target_met is True:
        return "not_required"
    return "result_unknown"

def _management_review_quality_objective_query(period_start: datetime, period_end: datetime):
    return (
        select(QualityObjective)
        .where(
            QualityObjective.period_start <= period_end,
            QualityObjective.period_end >= period_start,
        )
        .order_by(QualityObjective.objective_code.asc(), QualityObjective.id.asc())
    )


def _management_review_quality_measurement_query(objective_ids: list[int], period_start: datetime, period_end: datetime):
    return (
        select(QualityObjectiveMeasurement)
        .where(
            QualityObjectiveMeasurement.objective_id.in_(objective_ids),
            QualityObjectiveMeasurement.measured_at >= period_start,
            QualityObjectiveMeasurement.measured_at <= period_end,
        )
        .order_by(QualityObjectiveMeasurement.measured_at.asc(), QualityObjectiveMeasurement.id.asc())
    )


def _management_review_nc_capa_event_query(period_start: datetime, period_end: datetime):
    return (
        select(NonconformityEvent, Nonconformity.nc_code)
        .join(Nonconformity, Nonconformity.id == NonconformityEvent.nonconformity_id)
        .where(
            NonconformityEvent.created_at >= period_start,
            NonconformityEvent.created_at <= period_end,
        )
        .order_by(NonconformityEvent.created_at.asc(), NonconformityEvent.id.asc())
    )


def _build_management_review_audit_input(audit: InternalAudit, linked_findings: dict[str, int]) -> dict:
    """Summarize immutable audit findings and their formal NC conversion links."""
    findings = list(audit.findings or [])
    counts = {"conformity": 0, "observation": 0, "minor_nc": 0, "major_nc": 0}
    items = []
    missing_links = []
    for finding in findings:
        classification = finding.get("classification")
        if classification in counts:
            counts[classification] += 1
        code = str(finding.get("finding_code", ""))
        nc_id = linked_findings.get(code)
        if classification in {"minor_nc", "major_nc"} and nc_id is None:
            missing_links.append(code)
        items.append({
            "finding_code": code,
            "classification": classification,
            "requirement": finding.get("requirement"),
            "description": finding.get("description"),
            "objective_evidence": finding.get("objective_evidence"),
            "nonconformity_id": nc_id,
            "conversion_status": (
                "linked" if nc_id is not None else
                "link_missing" if classification in {"minor_nc", "major_nc"} else
                "not_required"
            ),
        })
    return {
        "audit_id": audit.id,
        "audit_code": audit.audit_code,
        "title": audit.title,
        "audit_type": audit.audit_type,
        "status": audit.status,
        "planned_start": audit.planned_start,
        "completed_at": audit.completed_at,
        "approved_at": audit.approved_at,
        "finding_counts": counts,
        "findings": items,
        "missing_nc_link_codes": missing_links,
        "traceability_status": "attention_required" if missing_links else "consistent",
    }


def _management_review_risk_state_as_of(record: LaboratoryRiskOpportunity, events: list[LaboratoryRiskOpportunityEvent], cutoff: datetime) -> dict:
    """Reconstruct risk register state using only immutable events through review cutoff."""
    eligible = sorted(
        (event for event in events if event.created_at <= cutoff),
        key=lambda event: (event.created_at, event.id),
    )
    created = [event for event in eligible if event.event_type == "created"]
    if len(created) != 1:
        return {
            "record_id": record.id,
            "record_code": record.record_code,
            "record_type": record.record_type,
            "process_area": record.process_area,
            "source": record.source,
            "description": record.description,
            "potential_effect": record.potential_effect,
            "initial_score": record.likelihood * record.impact,
            "status_as_of_period_end": None,
            "owner_id_as_of_period_end": None,
            "residual_score_as_of_period_end": None,
            "traceability_status": "attention_required",
            "warnings": ["creation_event_missing_or_duplicated"],
        }
    status = "identified"
    first_reassignment = next(
        (event for event in sorted(events, key=lambda item: (item.created_at, item.id))
         if event.event_type == "owner_reassigned" and isinstance(event.details, dict)
         and type(event.details.get("from_owner_id")) is int),
        None,
    )
    owner_id = first_reassignment.details["from_owner_id"] if first_reassignment else record.owner_id
    residual_likelihood = None
    residual_impact = None
    evidence = None
    warnings: list[str] = []
    for event in eligible:
        details = event.details if isinstance(event.details, dict) else {}
        if event.event_type == "owner_reassigned":
            if type(details.get("to_owner_id")) is int:
                owner_id = details["to_owner_id"]
            else:
                warnings.append("owner_reassignment_event_malformed")
        elif event.event_type == "reviewed":
            status = details.get("to_status", status)
            residual_likelihood = details.get("residual_likelihood")
            residual_impact = details.get("residual_impact")
            evidence = details.get("effectiveness_evidence")
    if eligible and eligible[0].event_type != "created":
        warnings.append("creation_event_not_first")
    residual_score = (
        residual_likelihood * residual_impact
        if type(residual_likelihood) is int and type(residual_impact) is int
        else None
    )
    return {
        "record_id": record.id,
        "record_code": record.record_code,
        "record_type": record.record_type,
        "process_area": record.process_area,
        "source": record.source,
        "description": record.description,
        "potential_effect": record.potential_effect,
        "owner_id_as_of_period_end": owner_id,
        "due_at": record.due_at,
        "initial_score": record.likelihood * record.impact,
        "status_as_of_period_end": status,
        "residual_score_as_of_period_end": residual_score,
        "effectiveness_evidence_as_of_period_end": evidence,
        "event_count_through_period_end": len(eligible),
        "traceability_status": "attention_required" if warnings else "consistent",
        "warnings": warnings,
    }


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


@router.get("/management-reviews/{review_id}/quality-objectives-input")
async def management_review_quality_objectives_input(
    review_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.management_review.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Summarize immutable KPI measurements whose timestamps fall within the review period."""
    review = await db.get(ManagementReview, review_id)
    if review is None:
        raise HTTPException(404, "Management review not found")
    objectives = list((await db.scalars(
        _management_review_quality_objective_query(review.period_start, review.period_end)
    )).all())
    objective_ids = [item.id for item in objectives]
    measurements = []
    if objective_ids:
        measurements = list((await db.scalars(
            _management_review_quality_measurement_query(
                objective_ids, review.period_start, review.period_end
            )
        )).all())
    by_objective: dict[int, list[QualityObjectiveMeasurement]] = {}
    for measurement in measurements:
        by_objective.setdefault(measurement.objective_id, []).append(measurement)
    measurement_ids = [measurement.id for measurement in measurements]
    link_rows = []
    if measurement_ids:
        link_rows = list((await db.execute(
            select(QualityObjectiveNonconformityLink, Nonconformity.nc_code)
            .join(Nonconformity, Nonconformity.id == QualityObjectiveNonconformityLink.nonconformity_id)
            .where(QualityObjectiveNonconformityLink.measurement_id.in_(measurement_ids))
            .order_by(QualityObjectiveNonconformityLink.linked_at.asc(), QualityObjectiveNonconformityLink.id.asc())
        )).all())
    links_by_measurement: dict[int, list[dict]] = {}
    for link, nc_code in link_rows:
        links_by_measurement.setdefault(link.measurement_id, []).append({
            "link_id": link.id,
            "nonconformity_id": link.nonconformity_id,
            "nonconformity_code": nc_code,
            "linked_by": link.linked_by,
            "linked_at": link.linked_at,
            "rationale": link.rationale,
        })
    items = []
    met_count = missed_count = corrective_action_count = corrective_action_traceability_attention_count = measurement_outcome_attention_count = 0
    for objective in objectives:
        rows = by_objective.get(objective.id, [])
        measured_items = []
        for row in rows:
            met = (row.snapshot or {}).get("target_met")
            if met is True:
                met_count += 1
            elif met is False:
                missed_count += 1
            if row.corrective_action_required:
                corrective_action_count += 1
            linked_nonconformities = links_by_measurement.get(row.id, [])
            traceability_status = _quality_objective_corrective_action_traceability_status(
                met, row.corrective_action_required, bool(linked_nonconformities)
            )
            if traceability_status == "linkage_not_recorded":
                corrective_action_traceability_attention_count += 1
            elif traceability_status == "result_unknown":
                measurement_outcome_attention_count += 1
            measured_items.append({
                "measurement_id": row.id,
                "period_label": row.period_label,
                "measured_value": row.measured_value,
                "measured_at": row.measured_at,
                "target_met": met,
                "corrective_action_required": row.corrective_action_required,
                "corrective_action_traceability_status": traceability_status,
                "linked_nonconformities": linked_nonconformities,
                "data_reference": row.data_reference,
                "analysis": row.analysis,
                "recorded_by": row.recorded_by,
                "snapshot": row.snapshot,
            })
        items.append({
            "objective_id": objective.id,
            "objective_code": objective.objective_code,
            "title": objective.title,
            "metric_name": objective.metric_name,
            "unit": objective.unit,
            "target_operator": objective.target_operator,
            "target_value": objective.target_value,
            "owner_id": objective.owner_id,
            "status": objective.status,
            "measurement_count": len(rows),
            "measurements": measured_items,
        })
    return {
        "review_id": review.id,
        "review_code": review.review_code,
        "period_start": review.period_start,
        "period_end": review.period_end,
        "objective_count": len(objectives),
        "measurement_count": len(measurements),
        "target_met_count": met_count,
        "target_missed_count": missed_count,
        "corrective_action_required_count": corrective_action_count,
        "corrective_action_traceability_attention_count": corrective_action_traceability_attention_count,
        "measurement_outcome_attention_count": measurement_outcome_attention_count,
        "objectives_without_measurement_count": sum(not by_objective.get(item.id) for item in objectives),
        "items": items,
        "read_only": True,
        "note": "仅汇总测量时间落在评审周期内的质量目标记录；原始 KPI 测量为只追加记录。未达标或要求纠正措施的测量必须通过受控关联接口连接正式 NC；已关联记录显示 NC 编号，未关联记录列为追溯待补项，缺少有效目标判定的记录列为结果待核查。",
    }


@router.get("/management-reviews/{review_id}/nonconformity-capa-input")
async def management_review_nonconformity_capa_input(
    review_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.management_review.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = 100,
    offset: int = 0,
):
    """Summarize NC/CAPA workflow events that occurred during the review period."""
    if limit < 1 or limit > 500 or offset < 0:
        raise HTTPException(422, "limit must be 1..500 and offset must be non-negative")
    review = await db.get(ManagementReview, review_id)
    if review is None:
        raise HTTPException(404, "Management review not found")
    period_filter = (
        NonconformityEvent.created_at >= review.period_start,
        NonconformityEvent.created_at <= review.period_end,
    )
    base = _management_review_nc_capa_event_query(review.period_start, review.period_end)
    total = int(await db.scalar(
        select(func.count(NonconformityEvent.id)).where(*period_filter)
    ) or 0)
    rows = (await db.execute(
        base.order_by(NonconformityEvent.created_at.asc(), NonconformityEvent.id.asc())
        .limit(limit).offset(offset)
    )).all()
    grouped = await db.execute(
        select(NonconformityEvent.event_type, func.count(NonconformityEvent.id))
        .where(*period_filter)
        .group_by(NonconformityEvent.event_type)
        .order_by(NonconformityEvent.event_type.asc())
    )
    event_counts = {event_type: int(count) for event_type, count in grouped.all()}
    created_nc_count = int(await db.scalar(
        select(func.count(Nonconformity.id)).where(
            Nonconformity.created_at >= review.period_start,
            Nonconformity.created_at <= review.period_end,
        )
    ) or 0)
    capa_event_count = sum(
        count for event_type, count in event_counts.items()
        if event_type.startswith("capa_") or event_type in {
            "calibration_retest_failure_escalated", "external_provider_report_rejected"
        }
    )
    return {
        "review_id": review.id,
        "review_code": review.review_code,
        "period_start": review.period_start,
        "period_end": review.period_end,
        "new_nonconformity_count": created_nc_count,
        "event_count": total,
        "capa_related_event_count": capa_event_count,
        "event_type_counts": event_counts,
        "items": [
            {
                "event_id": event.id,
                "nonconformity_code": nc_code,
                "event_type": event.event_type,
                "details": event.details,
                "actor_id": event.actor_id,
                "created_at": event.created_at,
            }
            for event, nc_code in rows
        ],
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(rows) < total,
        "read_only": True,
        "note": "仅统计评审周期内实际发生的 NC/CAPA 事件；事件历史为只追加记录。",
    }


@router.get("/management-reviews/{review_id}/audit-input-snapshot")
async def management_review_audit_input_snapshot(
    review_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.management_review.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Summarize completed internal audits in the review period and reconcile NC finding links."""
    review = await db.get(ManagementReview, review_id)
    if review is None:
        raise HTTPException(404, "Management review not found")
    audits = list((await db.scalars(
        select(InternalAudit)
        .where(
            InternalAudit.status.in_({"completed", "approved"}),
            InternalAudit.completed_at.is_not(None),
            InternalAudit.completed_at >= review.period_start,
            InternalAudit.completed_at <= review.period_end,
        )
        .order_by(InternalAudit.completed_at.asc(), InternalAudit.id.asc())
    )).all())
    audit_ids = [audit.id for audit in audits]
    link_rows = []
    if audit_ids:
        link_rows = list((await db.execute(
            select(AuditFindingNonconformityLink.audit_id,
                   AuditFindingNonconformityLink.finding_code,
                   AuditFindingNonconformityLink.nonconformity_id)
            .where(AuditFindingNonconformityLink.audit_id.in_(audit_ids))
            .order_by(AuditFindingNonconformityLink.audit_id.asc(),
                      AuditFindingNonconformityLink.finding_code.asc())
        )).all())
    links_by_audit: dict[int, dict[str, int]] = {}
    for audit_id, finding_code, nc_id in link_rows:
        links_by_audit.setdefault(audit_id, {})[finding_code] = nc_id
    items = [
        _build_management_review_audit_input(audit, links_by_audit.get(audit.id, {}))
        for audit in audits
    ]
    totals = {"conformity": 0, "observation": 0, "minor_nc": 0, "major_nc": 0}
    for item in items:
        for classification, count in item["finding_counts"].items():
            totals[classification] += count
    attention = sum(item["traceability_status"] == "attention_required" for item in items)
    return {
        "review_id": review.id,
        "review_code": review.review_code,
        "period_start": review.period_start,
        "period_end": review.period_end,
        "audit_count": len(items),
        "approved_audit_count": sum(item["status"] == "approved" for item in items),
        "finding_counts": totals,
        "traceability_attention_count": attention,
        "items": items,
        "read_only": True,
        "note": "仅统计评审周期内已完成的内部审核；不符合项发现必须关联正式 NC 记录。",
    }


@router.get("/management-reviews/{review_id}/risk-input-snapshot")
async def management_review_risk_input_snapshot(
    review_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.management_review.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Provide a read-only, event-reconstructed risk register input at the review period end."""
    review = await db.get(ManagementReview, review_id)
    if review is None:
        raise HTTPException(404, "Management review not found")
    records = list((await db.scalars(
        select(LaboratoryRiskOpportunity)
        .where(LaboratoryRiskOpportunity.created_at <= review.period_end)
        .order_by(LaboratoryRiskOpportunity.created_at.asc(), LaboratoryRiskOpportunity.id.asc())
    )).all())
    record_ids = [record.id for record in records]
    event_rows = []
    if record_ids:
        event_rows = list((await db.scalars(
            select(LaboratoryRiskOpportunityEvent)
            .where(
                LaboratoryRiskOpportunityEvent.risk_opportunity_id.in_(record_ids),
            )
            .order_by(LaboratoryRiskOpportunityEvent.created_at.asc(), LaboratoryRiskOpportunityEvent.id.asc())
        )).all())
    events_by_record: dict[int, list[LaboratoryRiskOpportunityEvent]] = {}
    for event in event_rows:
        events_by_record.setdefault(event.risk_opportunity_id, []).append(event)
    items = [
        _management_review_risk_state_as_of(record, events_by_record.get(record.id, []), review.period_end)
        for record in records
    ]
    by_status: dict[str, int] = {}
    for item in items:
        status = item["status_as_of_period_end"] or "traceability_attention"
        by_status[status] = by_status.get(status, 0) + 1
    active_risks = [
        item for item in items
        if item["record_type"] == "risk"
        and item["status_as_of_period_end"] in {"identified", "in_progress", "ineffective"}
    ]
    high_risks = [item for item in items if item["record_type"] == "risk" and item["initial_score"] >= 15]
    high_residual_risks = [
        item for item in items
        if item["record_type"] == "risk"
        and item["residual_score_as_of_period_end"] is not None
        and item["residual_score_as_of_period_end"] >= 15
    ]
    overdue_active_risks = [
        item for item in active_risks
        if item.get("due_at") is not None and item["due_at"] < review.period_end
    ]
    by_process_area: dict[str, dict[str, int]] = {}
    for item in items:
        area = item["process_area"]
        summary = by_process_area.setdefault(area, {"risk_count": 0, "opportunity_count": 0})
        summary["risk_count" if item["record_type"] == "risk" else "opportunity_count"] += 1
    attention = sum(item["traceability_status"] == "attention_required" for item in items)
    return {
        "review_id": review.id,
        "review_code": review.review_code,
        "period_start": review.period_start,
        "period_end": review.period_end,
        "reconstructed_as_of": review.period_end,
        "total_records": len(items),
        "risk_count": sum(item["record_type"] == "risk" for item in items),
        "opportunity_count": sum(item["record_type"] == "opportunity" for item in items),
        "active_risk_count": len(active_risks),
        "high_initial_risk_count": len(high_risks),
        "high_residual_risk_count": len(high_residual_risks),
        "overdue_active_risk_action_count": len(overdue_active_risks),
        "status_counts": by_status,
        "by_process_area": by_process_area,
        "traceability_attention_count": attention,
        "items": items,
        "read_only": True,
        "historical_event_reconstruction": True,
        "note": "状态与责任人依据评审期末前的不可变事件重建；事件缺失或异常的记录需人工核查。",
    }


@router.get("/management-reviews", response_model=list[ManagementReviewView])
async def list_management_reviews(_: Annotated[User, Depends(require_permission("laboratory.management_review.read"))], db: Annotated[AsyncSession, Depends(get_db)]):
    query = select(ManagementReview).order_by(
        ManagementReview.review_date.desc(), ManagementReview.id.desc()
    )
    return await _load_complete_management_review_rows(db, query)


@router.get("/management-reviews/paged")
async def list_management_reviews_paged(
    _: Annotated[User, Depends(require_permission("laboratory.management_review.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    """Return a stable, count-aware page of the complete management-review register."""
    allowed_statuses = {"draft", "approved"}
    if status_filter is not None and status_filter not in allowed_statuses:
        raise HTTPException(422, "管理评审状态筛选值无效")
    filters = []
    if status_filter is not None:
        filters.append(ManagementReview.status == status_filter)
    total = await db.scalar(
        select(func.count(ManagementReview.id)).where(*filters)
    )
    query = (
        select(ManagementReview)
        .where(*filters)
        .order_by(ManagementReview.review_date.desc(), ManagementReview.id.desc())
        .offset(offset)
        .limit(limit)
    )
    items = list((await db.scalars(query)).all())
    return {
        "items": items,
        "total": total or 0,
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(items) < (total or 0),
    }




@router.get("/management-reviews/{review_id}/evidence-integrity")
async def management_review_evidence_integrity(
    review_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.management_review.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    """Verify approved management-review content against its immutable approval audit digest."""
    review = await db.get(ManagementReview, review_id)
    if review is None:
        raise HTTPException(404, "Management review not found")
    events = list((await db.scalars(
        select(AuditLog)
        .where(
            AuditLog.action == "quality.management_review.approve",
            AuditLog.entity_type == "management_review",
            AuditLog.entity_id == str(review.id),
        )
        .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
    )).all())
    event = events[0] if len(events) == 1 else None
    recorded_details = event.details if event is not None and isinstance(event.details, dict) else {}
    recorded_digest = recorded_details.get("content_sha256")
    recorded_source_evidence = recorded_details.get("source_evidence")
    current_source_evidence = None
    source_evidence_status = "not_available"
    if review.status == "approved" and event is not None and isinstance(recorded_source_evidence, dict):
        current_source_evidence = await _capture_management_review_source_evidence(db, review, _)
        source_statuses = [
            source.get("traceability_status")
            for source in current_source_evidence.get("sources", {}).values()
            if source.get("traceability_status") is not None
        ]
        source_evidence_status = (
            "consistent"
            if current_source_evidence.get("bundle_sha256") == recorded_source_evidence.get("bundle_sha256")
            and all(status == "consistent" for status in source_statuses)
            else "attention_required"
        )
    action_follow_up = await _management_review_action_follow_up_snapshot(review.id, _, db)
    current_digest = _management_review_approval_audit_details(
        review, recorded_source_evidence if isinstance(recorded_source_evidence, dict) else None
    )["content_sha256"]
    consistent = (
        review.status == "approved"
        and event is not None
        and event.actor_user_id == review.approved_by
        and recorded_details.get("approved_by") == review.approved_by
        and recorded_details.get("approved_at") == (review.approved_at.isoformat() if review.approved_at else None)
        and isinstance(recorded_digest, str)
        and recorded_digest == current_digest
        and source_evidence_status == "consistent"
    )
    return {
        "review_id": review.id,
        "review_code": review.review_code,
        "status": review.status,
        "approval_event_count": len(events),
        "approval_event_id": event.id if event is not None else None,
        "approved_by": review.approved_by,
        "approved_at": review.approved_at,
        "recorded_content_sha256": recorded_digest,
        "current_content_sha256": current_digest,
        "recorded_source_evidence": recorded_source_evidence,
        "current_source_evidence": current_source_evidence,
        "source_evidence_status": source_evidence_status,
        "action_follow_up": action_follow_up,
        "integrity_status": "consistent" if consistent else "attention_required",
        "read_only": True,
        "note": "核对管理评审批准时固化的内容摘要与当前记录；此摘要覆盖评审正文、输入、输出和行动项，不替代各来源业务证据的独立追溯。",
    }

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
    source_evidence = await _capture_management_review_source_evidence(db, item, actor)
    item.status = "approved"
    item.approved_by = actor.id
    item.approved_at = datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="quality.management_review.approve", entity_type="management_review", entity_id=str(item.id), details=_management_review_approval_audit_details(item, source_evidence))
    await db.commit()
    await db.refresh(item)
    return item
