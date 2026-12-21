"""Core LIMS API request and response schemas."""

from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator


def _reject_boolean_integer(value):
    if isinstance(value, bool):
        raise ValueError("Integer identifiers and quantities must not be booleans")
    return value


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class CustomerCreate(BaseModel):
    customer_code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    contact_name: str | None = None
    email: str | None = None
    phone: str | None = None
    address: str | None = None


class CustomerView(CustomerCreate, ORMModel):
    id: int
    created_at: datetime


class ContractCreate(BaseModel):
    contract_code: str = Field(min_length=1, max_length=60)
    @field_validator("customer_id", mode="before")
    @classmethod
    def reject_boolean_customer_id(cls, value):
        return _reject_boolean_integer(value)
    customer_id: int
    scope: str
    method_requirements: dict[str, Any] = Field(default_factory=dict)


CONTRACT_REVIEW_CHECKS = (
    "scope_defined", "method_and_version_available", "personnel_authorized",
    "equipment_and_calibration_available", "sample_requirements_defined",
    "decision_rule_agreed", "subcontracting_addressed", "turnaround_agreed",
    "deviations_and_customer_requirements_recorded",
)


class ContractReview(BaseModel):
    status: str = Field(pattern="^(accepted|rejected|needs_clarification)$")
    notes: str = Field(min_length=1, max_length=4000)
    checklist: dict[str, bool] = Field(default_factory=dict)

    @field_validator("notes", mode="before")
    @classmethod
    def trim_review_notes(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_checklist(self):
        unknown = set(self.checklist) - set(CONTRACT_REVIEW_CHECKS)
        if unknown:
            raise ValueError("Unknown contract review checks")
        if self.status == "accepted":
            missing = [key for key in CONTRACT_REVIEW_CHECKS if self.checklist.get(key) is not True]
            if missing:
                raise ValueError("Contract cannot be accepted until all review checks are confirmed")
        return self


class ContractView(ORMModel):
    id: int
    contract_code: str
    customer_id: int
    scope: str
    method_requirements: dict[str, Any]
    review_status: str
    review_notes: str | None
    review_checklist: dict[str, bool]
    reviewed_by: int | None
    reviewed_at: datetime | None
    created_by: int
    created_at: datetime


class SampleCreate(BaseModel):
    sample_code: str = Field(min_length=1, max_length=80)
    @field_validator("customer_id", "contract_id", "quantity", mode="before")
    @classmethod
    def reject_boolean_identifiers_and_quantity(cls, value):
        return _reject_boolean_integer(value)
    customer_id: int
    contract_id: int
    manufacturer: str | None = None
    model: str = Field(min_length=1, max_length=200)
    lot_number: str | None = None
    serial_number: str | None = None
    quantity: int = Field(gt=0)
    condition_on_receipt: str | None = None



class SampleReceiptInspectionCreate(BaseModel):
    quantity_received: int = Field(gt=0)
    @field_validator("quantity_received", mode="before")
    @classmethod
    def reject_boolean_quantity(cls, value):
        return _reject_boolean_integer(value)
    packaging_condition: str = Field(pattern="^(intact|damaged|unknown)$")
    seal_condition: str | None = Field(default=None, pattern="^(intact|broken|missing|not_applicable|unknown)$")
    identification_match: bool
    decision: str = Field(pattern="^(accepted|conditional|rejected)$")
    condition_notes: str | None = None
    discrepancy_notes: str | None = None

    @model_validator(mode="after")
    def validate_receipt_decision(self):
        if self.decision == "accepted":
            if self.packaging_condition != "intact" or self.seal_condition == "broken":
                raise ValueError("Damaged or unknown packaging cannot be accepted without conditions")
            if not self.identification_match:
                raise ValueError("Sample identification must match before acceptance")
            if self.discrepancy_notes and self.discrepancy_notes.strip():
                raise ValueError("Accepted sample cannot have unresolved discrepancy notes")
        if self.decision in {"conditional", "rejected"} and not (self.discrepancy_notes or "").strip():
            raise ValueError("Conditional acceptance or rejection requires discrepancy notes")
        return self


class SampleReceiptInspectionView(ORMModel):
    id: int
    sample_id: int
    quantity_received: int
    packaging_condition: str
    seal_condition: str | None
    identification_match: bool
    decision: str
    condition_notes: str | None
    discrepancy_notes: str | None
    reviewed_by: int
    reviewed_at: datetime



class SampleCustodianView(BaseModel):
    id: int
    username: str
    full_name: str


class SampleCustodyTransferCreate(BaseModel):
    from_location: str = Field(min_length=1, max_length=200)
    @field_validator("recipient_user_id", mode="before")
    @classmethod
    def reject_boolean_recipient_id(cls, value):
        return _reject_boolean_integer(value)
    to_location: str = Field(min_length=1, max_length=200)
    recipient_user_id: int = Field(gt=0)
    dispatch_condition: str = Field(min_length=1, max_length=2000)

    @field_validator("from_location", "to_location", "dispatch_condition", mode="before")
    @classmethod
    def trim_custody_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_locations(self):
        if self.from_location.casefold() == self.to_location.casefold():
            raise ValueError("Custody transfer source and destination must differ")
        return self


class SampleCustodyTransferDecision(BaseModel):
    decision: str = Field(pattern="^(accepted|rejected)$")
    received_condition: str = Field(min_length=1, max_length=2000)
    decision_notes: str | None = Field(default=None, max_length=2000)

    @field_validator("received_condition", "decision_notes", mode="before")
    @classmethod
    def trim_decision_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def require_rejection_reason(self):
        if self.decision == "rejected" and not (self.decision_notes or "").strip():
            raise ValueError("A rejected handover requires a reason")
        return self


class SampleCustodyTransferView(ORMModel):
    id: int
    sample_id: int
    from_location: str
    to_location: str
    sender_user_id: int
    recipient_user_id: int
    status: str
    dispatch_condition: str
    received_condition: str | None
    decision_notes: str | None
    confirmed_at: datetime | None
    created_at: datetime



class SamplePreparationMethodView(BaseModel):
    id: int
    document_code: str
    title: str
    current_version: str




class SampleDispositionCreate(BaseModel):
    aliquot_id: int | None = Field(default=None, gt=0)
    @field_validator("aliquot_id", "witness_user_id", mode="before")
    @classmethod
    def reject_boolean_optional_ids(cls, value):
        return _reject_boolean_integer(value)
    action: str = Field(pattern="^(return_to_customer|destroy)$")
    reason: str = Field(min_length=1, max_length=2000)
    customer_authorization_reference: str = Field(min_length=1, max_length=500)
    disposition_method: str | None = Field(default=None, max_length=500)
    customer_recipient_name: str | None = Field(default=None, max_length=200)
    witness_user_id: int | None = Field(default=None, gt=0)

    @field_validator("reason", "customer_authorization_reference", "disposition_method", "customer_recipient_name", mode="before")
    @classmethod
    def trim_disposition_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def validate_action_evidence(self):
        if self.action == "return_to_customer" and not (self.customer_recipient_name or "").strip():
            raise ValueError("Customer recipient name is required for sample return")
        if self.action == "destroy":
            if not (self.disposition_method or "").strip():
                raise ValueError("A controlled destruction method is required")
            if self.witness_user_id is None:
                raise ValueError("A witness is required for sample destruction")
        return self


class SampleDispositionReject(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def trim_rejection_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class SampleDispositionComplete(BaseModel):
    completion_evidence: str = Field(min_length=1, max_length=1000)

    @field_validator("completion_evidence", mode="before")
    @classmethod
    def trim_completion_evidence(cls, value):
        return value.strip() if isinstance(value, str) else value


class SampleDispositionView(ORMModel):
    id: int
    sample_id: int
    aliquot_id: int | None
    action: str
    reason: str
    customer_authorization_reference: str
    disposition_method: str | None
    customer_recipient_name: str | None
    witness_user_id: int | None
    status: str
    requested_by: int
    requested_at: datetime
    approved_by: int | None
    approved_at: datetime | None
    completed_by: int | None
    completed_at: datetime | None
    completion_evidence: str | None
    rejected_by: int | None
    rejected_at: datetime | None
    rejection_reason: str | None


class SampleRetentionPlanCreate(BaseModel):
    aliquot_id: int | None = Field(default=None, gt=0)
    @field_validator("aliquot_id", "responsible_user_id", mode="before")
    @classmethod
    def reject_boolean_retention_ids(cls, value):
        return _reject_boolean_integer(value)
    retention_until: datetime
    storage_location: str = Field(min_length=1, max_length=200)
    storage_conditions: str = Field(min_length=1, max_length=2000)
    responsible_user_id: int = Field(gt=0)
    change_reason: str = Field(min_length=1, max_length=2000)

    @field_validator("storage_location", "storage_conditions", "change_reason", mode="before")
    @classmethod
    def trim_retention_fields(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("retention_until")
    @classmethod
    def require_timezone(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Retention deadline must include a timezone")
        return value


def _sample_retention_deadline_state(*, status: str, retention_until: datetime, now: datetime | None = None) -> str:
    """Expose deadline state without mutating the approved retention lifecycle."""
    if status != "active":
        return "not_active"

    def as_utc(value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    current = as_utc(now or datetime.now(timezone.utc))
    return "overdue" if as_utc(retention_until) <= current else "not_due"


class SampleRetentionPlanView(ORMModel):
    id: int
    sample_id: int
    aliquot_id: int | None
    revision: int
    retention_until: datetime
    storage_location: str
    storage_conditions: str
    responsible_user_id: int
    change_reason: str
    status: str
    created_by: int
    created_at: datetime

    @computed_field
    @property
    def deadline_state(self) -> str:
        return _sample_retention_deadline_state(
            status=self.status, retention_until=self.retention_until,
        )

    approved_by: int | None
    approved_at: datetime | None
    release_requested_by: int | None
    release_requested_at: datetime | None
    release_request_reason: str | None
    release_request_evidence: str | None
    released_by: int | None
    released_at: datetime | None
    release_approval_evidence: str | None


class SampleRetentionReleaseRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)
    evidence_reference: str = Field(min_length=1, max_length=1000)

    @field_validator("reason", "evidence_reference", mode="before")
    @classmethod
    def trim_release_request_fields(cls, value):
        return value.strip() if isinstance(value, str) else value


class SampleRetentionReleaseRejection(BaseModel):
    reason: str = Field(min_length=1, max_length=2000)

    @field_validator("reason", mode="before")
    @classmethod
    def trim_release_rejection_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class SampleRetentionReleaseApproval(BaseModel):
    evidence_reference: str = Field(min_length=1, max_length=1000)

    @field_validator("evidence_reference", mode="before")
    @classmethod
    def trim_release_approval_evidence(cls, value):
        return value.strip() if isinstance(value, str) else value


class SampleAliquotCreate(BaseModel):
    aliquot_code: str = Field(min_length=1, max_length=100)
    @field_validator("quantity", "preparation_method_document_id", mode="before")
    @classmethod
    def reject_boolean_aliquot_numbers(cls, value):
        return _reject_boolean_integer(value)
    quantity: int = Field(gt=0)
    unit: str = Field(default="pcs", pattern="^pcs$")
    purpose: str = Field(min_length=1, max_length=240)
    preparation_method_document_id: int = Field(gt=0)
    preparation_method_version: str = Field(min_length=1, max_length=40)
    preparation_condition: str = Field(min_length=1, max_length=2000)
    storage_location: str = Field(min_length=1, max_length=200)

    @field_validator("aliquot_code", "purpose", "preparation_method_version", "preparation_condition", "storage_location", mode="before")
    @classmethod
    def trim_aliquot_fields(cls, value):
        return value.strip() if isinstance(value, str) else value


class SampleAliquotView(ORMModel):
    id: int
    sample_id: int
    aliquot_code: str
    quantity: int
    unit: str
    purpose: str
    preparation_method_document_id: int
    preparation_method_version: str
    preparation_condition: str
    storage_location: str
    status: str
    prepared_by: int
    prepared_at: datetime
    approved_by: int | None
    approved_at: datetime | None


class SampleEventCreate(BaseModel):
    # Lifecycle events are written only by their dedicated controlled workflows.
    # Manual timeline entries are limited to descriptive, non-transition records.
    event_type: str = Field(pattern="^(note|observation|condition_note|location_note|condition_check)$")
    location: str | None = Field(default=None, max_length=200)
    notes: str | None = Field(default=None, max_length=2000)

    @field_validator("event_type", "location", "notes", mode="before")
    @classmethod
    def trim_sample_event_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class SampleView(ORMModel):
    id: int
    sample_code: str
    customer_id: int
    contract_id: int
    manufacturer: str | None
    model: str
    lot_number: str | None
    serial_number: str | None
    quantity: int
    condition_on_receipt: str | None
    receipt_status: str
    current_location: str | None
    status: str
    received_at: datetime
    created_by: int


class SampleEventView(ORMModel):
    id: int
    sample_id: int
    event_type: str
    location: str | None
    notes: str | None
    actor_user_id: int
    occurred_at: datetime


class DocumentCreate(BaseModel):
    document_code: str = Field(min_length=1, max_length=60)
    title: str = Field(min_length=1, max_length=240)
    document_type: str = Field(min_length=1, max_length=40)
    current_version: str = Field(min_length=1, max_length=40)

    @field_validator("document_code", "title", "document_type", "current_version", mode="before")
    @classmethod
    def trim_required_text(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("Value must not be blank")
        return value


class DocumentVersionCreate(BaseModel):
    version: str = Field(min_length=1, max_length=40)
    change_summary: str
    file_reference: str | None = None

    @field_validator("version", "change_summary", mode="before")
    @classmethod
    def trim_required_text(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError("Value must not be blank")
        return value

    @field_validator("file_reference", mode="before")
    @classmethod
    def normalize_file_reference(cls, value):
        if isinstance(value, str):
            value = value.strip()
            return value or None
        return value


class DocumentView(ORMModel):
    id: int
    document_code: str
    title: str
    document_type: str
    current_version: str
    status: str
    created_by: int
    created_at: datetime


class DocumentVersionView(ORMModel):
    id: int
    document_id: int
    version: str
    change_summary: str
    file_reference: str | None
    status: str
    approved_by: int | None
    approved_at: datetime | None
    created_by: int
    created_at: datetime


class DocumentRetirementRequestCreate(BaseModel):
    reason: str = Field(min_length=10, max_length=4000)
    replacement_document_id: int | None = Field(default=None, gt=0)

    @field_validator("replacement_document_id", mode="before")
    @classmethod
    def reject_boolean_replacement_id(cls, value):
        return _reject_boolean_integer(value) if value is not None else value

    @field_validator("reason", mode="before")
    @classmethod
    def trim_retirement_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class DocumentRetirementDecision(BaseModel):
    decision_notes: str = Field(min_length=10, max_length=4000)

    @field_validator("decision_notes", mode="before")
    @classmethod
    def trim_retirement_decision_notes(cls, value):
        return value.strip() if isinstance(value, str) else value


class DocumentRetirementRequestView(ORMModel):
    id: int
    document_id: int
    reason: str
    replacement_document_id: int | None
    requested_by: int
    requested_at: datetime
    status: str
    decided_by: int | None
    decided_at: datetime | None
    decision_notes: str | None


class EquipmentCreate(BaseModel):
    equipment_code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=200)
    model: str | None = None
    serial_number: str | None = None
    location: str | None = None
    calibration_due_at: datetime | None = None
    maintenance_due_at: datetime | None = None
    notes: str | None = None


class EquipmentView(ORMModel):
    id: int
    equipment_code: str
    name: str
    model: str | None
    serial_number: str | None
    location: str | None
    status: str
    calibration_due_at: datetime | None
    maintenance_due_at: datetime | None
    notes: str | None
    created_by: int
    created_at: datetime


class EquipmentStatusUpdate(BaseModel):
    status: str = Field(pattern="^(available|in_use|out_of_service|retired)$")
    notes: str | None = None


class TemplateCreate(BaseModel):
    @field_validator("method_document_id", mode="before")
    @classmethod
    def reject_boolean_method_document_id(cls, value):
        return _reject_boolean_integer(value)

    template_code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=200)
    test_type: str = Field(min_length=1, max_length=100)
    method_document_id: int | None = None
    method_version: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    acceptance_criteria: dict[str, Any] = Field(default_factory=dict)


class TemplateView(ORMModel):
    id: int
    template_code: str
    name: str
    test_type: str
    method_document_id: int | None
    method_version: str | None
    parameters: dict[str, Any]
    acceptance_criteria: dict[str, Any]
    is_active: bool
    created_by: int
    created_at: datetime


class TaskCreate(BaseModel):
    @field_validator("sample_id", "template_id", "equipment_id", "external_provider_id", "assigned_to", mode="before")
    @classmethod
    def reject_boolean_task_identifiers(cls, value):
        return _reject_boolean_integer(value)

    @field_validator("external_due_at")
    @classmethod
    def require_timezone_aware_external_deadline(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("External delivery deadline must include an explicit timezone")
        return value

    task_code: str = Field(min_length=1, max_length=60)
    sample_id: int
    template_id: int
    equipment_id: int | None = None
    external_provider_id: int | None = None
    external_due_at: datetime | None = None
    method_version: str | None = None
    assigned_to: int | None = None
    notes: str | None = None


class TaskReassign(BaseModel):
    @field_validator("assigned_to", mode="before")
    @classmethod
    def reject_boolean_assignee_id(cls, value):
        return _reject_boolean_integer(value)

    assigned_to: int | None
    reason: str = Field(min_length=10, max_length=4000)

    @field_validator("reason", mode="before")
    @classmethod
    def trim_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class TaskExecutionIntervention(BaseModel):
    reason: str = Field(min_length=10, max_length=4000)

    @field_validator("reason", mode="before")
    @classmethod
    def trim_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class TaskComplete(BaseModel):
    completion_evidence: str = Field(min_length=10, max_length=4000)

    @field_validator("completion_evidence", mode="before")
    @classmethod
    def trim_completion_evidence(cls, value):
        return value.strip() if isinstance(value, str) else value


class TaskCancel(BaseModel):
    cancellation_reason: str = Field(min_length=10, max_length=4000)

    @field_validator("cancellation_reason", mode="before")
    @classmethod
    def trim_cancellation_reason(cls, value):
        return value.strip() if isinstance(value, str) else value


class TaskView(ORMModel):
    id: int
    task_code: str
    sample_id: int
    template_id: int
    equipment_id: int | None
    external_provider_id: int | None
    external_due_at: datetime | None
    method_version: str | None
    status: str
    assigned_to: int | None
    created_by: int
    started_at: datetime | None
    completed_at: datetime | None
    completion_evidence: str | None
    cancelled_at: datetime | None
    cancellation_reason: str | None
    notes: str | None
    created_at: datetime
