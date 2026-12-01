"""Schemas for internal audits and management reviews."""
from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, model_validator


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

    @model_validator(mode="after")
    def validate_dates_and_independence(self):
        if self.planned_end <= self.planned_start:
            raise ValueError("planned_end must be after planned_start")
        if self.lead_auditor_id in self.auditor_ids:
            raise ValueError("Lead auditor must be independent from the audited team roster")
        return self


class AuditComplete(BaseModel):
    findings: list[dict[str, Any]]
    conclusion: str = Field(min_length=20, max_length=4000)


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

    @model_validator(mode="after")
    def validate_period(self):
        if self.period_end <= self.period_start:
            raise ValueError("period_end must be after period_start")
        if not self.inputs or not self.outputs:
            raise ValueError("Management review inputs and outputs must be recorded")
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
