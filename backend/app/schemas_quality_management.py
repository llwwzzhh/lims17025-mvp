"""Schemas for internal audits and management reviews."""
from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class AuditCreate(BaseModel):
    audit_code: str = Field(min_length=3, max_length=80)
    title: str = Field(min_length=3, max_length=240)
    scope: str = Field(min_length=10, max_length=4000)
    criteria: str = Field(min_length=5, max_length=2000)
    audit_type: str = Field(pattern="^(system|technical|process|follow_up)$")
    planned_start: datetime
    planned_end: datetime
    lead_auditor_id: int
    auditor_ids: list[int] = Field(min_length=1)
    checklist: list[dict[str, Any]] = Field(min_length=1)

    @field_validator("lead_auditor_id", mode="before")
    @classmethod
    def reject_boolean_lead_auditor(cls, value):
        if isinstance(value, bool):
            raise ValueError("lead_auditor_id must not be a boolean")
        return value

    @field_validator("auditor_ids", mode="before")
    @classmethod
    def reject_boolean_auditor_ids(cls, value):
        if isinstance(value, list) and any(isinstance(item, bool) for item in value):
            raise ValueError("auditor_ids must contain integers, not booleans")
        return value

    @field_validator("planned_start", "planned_end")
    @classmethod
    def require_timezone_for_audit_dates(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Internal audit planned dates must include a timezone")
        return value

    @model_validator(mode="after")
    def validate_dates_and_independence(self):
        if self.planned_end <= self.planned_start:
            raise ValueError("planned_end must be after planned_start")
        if self.lead_auditor_id <= 0 or any(uid <= 0 for uid in self.auditor_ids):
            raise ValueError("Auditor user IDs must be positive")
        if len(set(self.auditor_ids)) != len(self.auditor_ids):
            raise ValueError("Auditor roster must not contain duplicate users")
        if self.lead_auditor_id in self.auditor_ids:
            raise ValueError("Lead auditor must be independent from the audited team roster")
        clauses = []
        for item in self.checklist:
            clause = str(item.get("clause", "")).strip()
            topic = str(item.get("topic", "")).strip()
            if not clause or not topic:
                raise ValueError("Every audit checklist item requires a clause and topic")
            clauses.append(clause.casefold())
        if len(clauses) != len(set(clauses)):
            raise ValueError("Audit checklist clauses must be unique")
        return self


class AuditComplete(BaseModel):
    findings: list[dict[str, Any]]
    conclusion: str = Field(min_length=20, max_length=4000)

    @field_validator("findings", mode="before")
    @classmethod
    def normalize_finding_text(cls, value):
        if not isinstance(value, list):
            return value
        return [
            {key: item.strip() if isinstance(item, str) else item for key, item in finding.items()}
            if isinstance(finding, dict) else finding
            for finding in value
        ]

    @model_validator(mode="after")
    def validate_findings(self):
        allowed = {"conformity", "observation", "minor_nc", "major_nc"}
        codes = []
        required = ("finding_code", "classification", "requirement", "objective_evidence", "description")
        for finding in self.findings:
            if any(not isinstance(finding.get(key), str) or not finding[key].strip() for key in required):
                raise ValueError("Every audit finding requires non-empty code, classification, requirement, objective evidence and description")
            if finding["classification"] not in allowed:
                raise ValueError("Audit finding classification is invalid")
            codes.append(finding["finding_code"].strip().casefold())
        if len(codes) != len(set(codes)):
            raise ValueError("Audit finding codes must be unique")
        return self


class AuditView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    audit_code: str
    title: str
    scope: str
    criteria: str
    audit_type: str
    planned_start: datetime
    planned_end: datetime
    lead_auditor_id: int
    auditor_ids: list[Any]
    checklist: list[Any]
    findings: list[Any]
    conclusion: str | None
    status: str
    created_by: int
    approved_by: int | None
    created_at: datetime
    completed_at: datetime | None
    approved_at: datetime | None


class ManagementReviewCreate(BaseModel):
    review_code: str = Field(min_length=3, max_length=80)
    review_date: datetime
    period_start: datetime
    period_end: datetime
    participants: list[int] = Field(min_length=1)
    inputs: dict[str, Any]
    outputs: dict[str, Any]
    action_items: list[dict[str, Any]] = Field(min_length=1)
    conclusion: str = Field(min_length=20, max_length=4000)

    @field_validator("participants", mode="before")
    @classmethod
    def reject_boolean_participants(cls, value):
        if isinstance(value, list) and any(isinstance(item, bool) for item in value):
            raise ValueError("participants must contain integer user IDs, not booleans")
        return value

    @field_validator("review_date", "period_start", "period_end")
    @classmethod
    def require_timezone_for_review_dates(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Management review dates must include a timezone")
        return value

    @model_validator(mode="after")
    def validate_period(self):
        if self.period_end <= self.period_start:
            raise ValueError("period_end must be after period_start")
        if self.review_date < self.period_end:
            raise ValueError("Management review date cannot precede the period being reviewed")
        if any(uid <= 0 for uid in self.participants) or len(set(self.participants)) != len(self.participants):
            raise ValueError("Management review participants must be unique positive user IDs")
        if not self.inputs or not self.outputs:
            raise ValueError("Management review inputs and outputs must be recorded")
        for item in self.action_items:
            if not isinstance(item.get("action"), str) or not item["action"].strip():
                raise ValueError("Every management review action item requires a non-empty action")
            if isinstance(item.get("owner_id"), bool) or not isinstance(item.get("owner_id"), int) or item["owner_id"] <= 0:
                raise ValueError("Every management review action item requires a positive owner_id")
        return self


class ManagementReviewView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    review_code: str
    review_date: datetime
    period_start: datetime
    period_end: datetime
    participants: list[Any]
    inputs: dict[str, Any]
    outputs: dict[str, Any]
    action_items: list[Any]
    conclusion: str
    status: str
    prepared_by: int
    approved_by: int | None
    created_at: datetime
    approved_at: datetime | None
