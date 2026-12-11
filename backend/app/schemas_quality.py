"""Append-only operational records for LIMS workflows."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RawDataCreate(BaseModel):
    task_id: int
    @field_validator("task_id", mode="before")
    @classmethod
    def reject_boolean_task_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("task_id must be an integer, not a boolean")
        return value
    record_type: str = Field(default="measurement", max_length=60)
    values: dict[str, Any]
    source_filename: str | None = None
    source_sha256: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")


    @field_validator("source_filename", mode="before")
    @classmethod
    def normalize_source_filename(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("source_filename must be text")
        value = value.strip()
        if not value or "/" in value or "\\\\" in value or value in {".", ".."}:
            raise ValueError("source_filename must be a safe basename")
        return value

    @field_validator("source_sha256", mode="before")
    @classmethod
    def normalize_source_sha256(cls, value):
        if value is None:
            return None
        if not isinstance(value, str):
            raise ValueError("source_sha256 must be text")
        value = value.strip().lower()
        return value or None

    @model_validator(mode="after")
    def require_source_file_pair(self):
        if (self.source_filename is None) != (self.source_sha256 is None):
            raise ValueError("source_filename and source_sha256 must be supplied together")
        return self


class RawDataView(ORMModel):
    id: int
    task_id: int
    sample_id: int
    record_type: str
    values: dict[str, Any]
    source_filename: str | None
    source_sha256: str | None
    values_sha256: str | None = None
    recorded_by: int
    recorded_at: datetime


class DataCorrectionCreate(BaseModel):
    corrected_values: dict[str, Any]
    reason: str = Field(min_length=3)


class DataCorrectionReview(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    notes: str = Field(min_length=5, max_length=2000)


class DataCorrectionView(ORMModel):
    id: int
    raw_data_id: int
    previous_values: dict[str, Any]
    corrected_values: dict[str, Any]
    previous_values_sha256: str | None = None
    corrected_values_sha256: str | None = None
    reason: str
    corrected_by: int
    corrected_at: datetime
    status: str = "pending"
    reviewed_by: int | None = None
    reviewed_at: datetime | None = None
    review_notes: str | None = None


class ReviewCreate(BaseModel):
    decision: str = Field(pattern="^(accepted|rejected|needs_correction)$")
    comments: str | None = None

    @field_validator("comments", mode="before")
    @classmethod
    def trim_review_comments(cls, value):
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def require_reason_for_negative_decision(self):
        if self.decision in {"rejected", "needs_correction"} and (
            self.comments is None or len(self.comments) < 5
        ):
            raise ValueError("Rejected or returned task reviews require substantive comments")
        return self


class ReviewView(ORMModel):
    id: int
    task_id: int
    stage: str
    decision: str
    comments: str | None
    reviewer_id: int
    reviewed_at: datetime


class ReportCreate(BaseModel):
    report_code: str = Field(min_length=1, max_length=80)
    @field_validator("task_id", mode="before")
    @classmethod
    def reject_boolean_task_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("task_id must be an integer, not a boolean")
        return value
    task_id: int
    content: dict[str, Any]


class ReportRevisionCreate(BaseModel):
    content: dict[str, Any]
    revision_reason: str = Field(min_length=3)


class ReportView(ORMModel):
    id: int
    report_code: str
    task_id: int
    version: int
    status: str
    content: dict[str, Any]
    revision_reason: str | None
    created_by: int
    approved_by: int | None
    created_at: datetime
    approved_at: datetime | None
    superseded_by_report_id: int | None = None


class NonconformityCreate(BaseModel):
    nc_code: str = Field(min_length=1, max_length=80)
    @field_validator("task_id", "sample_id", "report_id", "owner_id", mode="before")
    @classmethod
    def reject_boolean_linked_ids(cls, value):
        if isinstance(value, bool):
            raise ValueError("Nonconformity linked IDs must be integers, not booleans")
        return value
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=1)
    source: str = Field(min_length=1, max_length=100)
    task_id: int | None = None
    sample_id: int | None = None
    report_id: int | None = None
    immediate_action: str | None = None
    owner_id: int | None = None
    due_at: datetime | None = None
    risk_level: str = Field(default="medium", pattern="^(low|medium|high|critical)$")
    risk_assessment: str | None = Field(default=None, max_length=4000)


class NonconformityEffectivenessVerification(BaseModel):
    outcome: str = Field(pattern="^(passed|failed)$")
    evidence_reference: str = Field(min_length=3, max_length=1000)
    notes: str = Field(min_length=3)


class NonconformityReopen(BaseModel):
    reason: str = Field(min_length=10, max_length=4000)


class NonconformityUpdate(BaseModel):
    immediate_action: str | None = None
    root_cause: str | None = None
    corrective_action: str | None = None
    effectiveness_check: str | None = None
    due_at: datetime | None = None
    risk_level: str | None = Field(default=None, pattern="^(low|medium|high|critical)$")
    risk_assessment: str | None = Field(default=None, max_length=4000)
    status: str = Field(pattern="^(open|investigating|action_pending|effectiveness_check|closed)$")


class NonconformityView(ORMModel):
    id: int
    nc_code: str
    title: str
    description: str
    source: str
    task_id: int | None
    sample_id: int | None
    report_id: int | None
    optocoupler_test_record_id: int | None
    immediate_action: str | None
    root_cause: str | None
    corrective_action: str | None
    effectiveness_check: str | None
    due_at: datetime | None
    risk_level: str
    risk_assessment: str | None
    effectiveness_verified_by: int | None
    effectiveness_verified_at: datetime | None
    effectiveness_outcome: str | None
    effectiveness_evidence_reference: str | None
    laboratory_optocoupler_test_record_id: int | None
    laboratory_reliability_observation_id: int | None
    status: str
    owner_id: int | None
    created_by: int
    closed_by: int | None
    created_at: datetime
    closed_at: datetime | None


class NonconformityEventView(ORMModel):
    id: int
    nonconformity_id: int
    event_type: str
    details: dict[str, Any]
    actor_id: int
    created_at: datetime


class ValidationCreate(BaseModel):
    validation_code: str = Field(min_length=1, max_length=80)
    system_version: str = Field(min_length=1, max_length=80)
    scope: str
    test_summary: str
    outcome: str = Field(default="planned", pattern="^(planned|passed|failed|conditionally_accepted)$")
    evidence_reference: str | None = None


class ValidationView(ORMModel):
    id: int
    validation_code: str
    system_version: str
    scope: str
    test_summary: str
    outcome: str
    evidence_reference: str | None
    performed_by: int
    approved_by: int | None
    performed_at: datetime
    approved_at: datetime | None


class AuditView(ORMModel):
    id: int
    actor_user_id: int | None
    action: str
    entity_type: str
    entity_id: str | None
    details: dict[str, Any]
    created_at: datetime


class CAPAActionCreate(BaseModel):
    @field_validator("owner_id", "supersedes_action_id", mode="before")
    @classmethod
    def reject_boolean_action_ids(cls, value):
        if isinstance(value, bool):
            raise ValueError("CAPA action identifiers must be integers, not booleans")
        return value

    action_type: str = Field(pattern="^(correction|corrective|preventive)$")
    description: str = Field(min_length=10, max_length=4000)
    owner_id: int = Field(gt=0)
    due_at: datetime
    supersedes_action_id: int | None = Field(default=None, gt=0)

    @field_validator("due_at")
    @classmethod
    def require_timezone_aware_due_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("CAPA action due_at must include a valid timezone")
        return value


class CAPAActionApproval(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    notes: str = Field(min_length=5, max_length=2000)


class CAPAActionImplementation(BaseModel):
    summary: str = Field(min_length=10, max_length=4000)
    evidence_reference: str = Field(min_length=3, max_length=1000)


class CAPAActionVerification(BaseModel):
    outcome: str = Field(pattern="^(effective|ineffective)$")
    evidence_reference: str = Field(min_length=3, max_length=1000)
    notes: str = Field(min_length=10, max_length=4000)

    @field_validator("evidence_reference", "notes", mode="before")
    @classmethod
    def trim_required_verification_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class CAPAActionView(ORMModel):
    id: int
    nonconformity_id: int
    action_type: str
    description: str
    owner_id: int
    due_at: datetime
    status: str
    proposed_by: int
    proposed_at: datetime
    approved_by: int | None
    approved_at: datetime | None
    approval_notes: str | None
    implementation_summary: str | None
    implementation_evidence: str | None
    implemented_by: int | None
    implemented_at: datetime | None
    verification_outcome: str | None
    verification_evidence: str | None
    verification_notes: str | None
    verified_by: int | None
    verified_at: datetime | None


class NonconformityEvidenceView(ORMModel):
    id: int
    nonconformity_id: int
    event_id: int | None
    original_filename: str
    media_type: str
    size_bytes: int
    sha256: str
    evidence_type: str
    description: str | None
    uploaded_by: int
    uploaded_at: datetime


class CAPADueDateExtensionCreate(BaseModel):
    requested_due_at: datetime
    reason: str = Field(min_length=10, max_length=2000)
    evidence_reference: str = Field(min_length=3, max_length=1000)

    @field_validator("requested_due_at")
    @classmethod
    def require_timezone_aware_requested_due_at(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Requested CAPA due date must include a valid timezone")
        return value


class CAPADueDateExtensionReview(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    notes: str = Field(min_length=5, max_length=2000)


class CAPADueDateExtensionView(ORMModel):
    id: int
    action_id: int
    previous_due_at: datetime
    requested_due_at: datetime
    reason: str
    evidence_reference: str
    status: str
    requested_by: int
    requested_at: datetime
    reviewed_by: int | None
    reviewed_at: datetime | None
    review_notes: str | None


class CAPAEvidenceLinkCreate(BaseModel):
    @field_validator("evidence_id", mode="before")
    @classmethod
    def reject_boolean_evidence_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("evidence_id must be an integer, not a boolean")
        return value

    evidence_id: int = Field(gt=0)
    link_type: str = Field(pattern="^(root_cause|implementation|effectiveness|other)$")
    note: str | None = Field(default=None, max_length=2000)


class CAPAEvidenceLinkView(ORMModel):
    id: int
    action_id: int
    evidence_id: int
    link_type: str
    note: str | None
    linked_by: int
    linked_at: datetime
    original_filename: str
    media_type: str
    size_bytes: int
    sha256: str
    evidence_type: str


class CAPAReminderView(ORMModel):
    id: int
    action_id: int
    recipient_id: int
    reminder_type: str
    due_at_snapshot: datetime
    message: str
    created_at: datetime
    read_at: datetime | None


class CAPAReminderRead(BaseModel):
    read: bool = True


class CAPAEscalationReviewCreate(BaseModel):
    risk_level: str = Field(pattern="^(low|medium|high|critical)$")
    assessment: str = Field(min_length=20, max_length=4000)
    action_plan: str = Field(min_length=10, max_length=4000)
    target_resolution_at: datetime | None = None

    @field_validator("target_resolution_at")
    @classmethod
    def require_timezone_aware_target_resolution(cls, value: datetime | None) -> datetime | None:
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("CAPA escalation target resolution must include a valid timezone")
        return value


class FailureAnalysisRecordCreate(BaseModel):
    @field_validator("evidence_ids", mode="before")
    @classmethod
    def reject_boolean_evidence_ids(cls, value):
        if isinstance(value, list):
            if any(isinstance(item, bool) for item in value):
                raise ValueError("evidence_ids must contain integers, not booleans")
            if any(not isinstance(item, int) or item <= 0 for item in value):
                raise ValueError("evidence_ids must contain positive integer identifiers")
            if len(value) != len(set(value)):
                raise ValueError("evidence_ids must not contain duplicates")
        return value

    analysis_method: str = Field(pattern="^(visual_inspection|electrical_characterization|curve_tracing|thermal_analysis|xray|decapsulation|microscopy|cross_section|material_analysis|other)$")
    failure_mode: str = Field(min_length=5, max_length=1000)
    observed_evidence: str = Field(min_length=20, max_length=6000)
    root_cause_hypothesis: str = Field(min_length=20, max_length=4000)
    hypothesis_verification: str = Field(min_length=20, max_length=4000)
    conclusion: str = Field(min_length=20, max_length=4000)
    evidence_ids: list[int] = Field(default_factory=list, max_length=50)


class FailureAnalysisReviewCreate(BaseModel):
    decision: str = Field(pattern="^(accepted|rejected|needs_more_evidence)$")
    notes: str = Field(min_length=10, max_length=3000)


class FailureAnalysisCapaLinkCreate(BaseModel):
    @field_validator("source_event_id", mode="before")
    @classmethod
    def reject_boolean_source_event_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("source_event_id must be an integer, not a boolean")
        return value

    source_event_id: int = Field(gt=0)
    note: str = Field(min_length=10, max_length=2000)

    @field_validator("note", mode="before")
    @classmethod
    def trim_note(cls, value):
        return value.strip() if isinstance(value, str) else value
