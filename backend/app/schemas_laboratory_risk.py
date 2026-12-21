"""Schemas for laboratory risk and opportunity register."""
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator

class RiskOpportunityCreate(BaseModel):
    record_code: str = Field(min_length=3, max_length=80)
    record_type: str = Field(pattern="^(risk|opportunity)$")
    process_area: str = Field(min_length=2, max_length=100)
    source: str = Field(min_length=3, max_length=240)
    description: str = Field(min_length=10, max_length=4000)
    potential_effect: str = Field(min_length=5, max_length=3000)
    likelihood: int = Field(ge=1, le=5)
    impact: int = Field(ge=1, le=5)
    existing_controls: str = Field(min_length=3, max_length=3000)
    planned_action: str = Field(min_length=5, max_length=3000)
    owner_id: int = Field(gt=0)
    due_at: datetime | None = None

    @field_validator("likelihood", "impact", "owner_id", mode="before")
    @classmethod
    def reject_boolean_numeric_inputs(cls, value):
        if isinstance(value, bool):
            raise ValueError("risk scores and owner_id must not be booleans")
        return value

    @field_validator("due_at")
    @classmethod
    def require_timezone_aware_due_at(cls, value):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError("due_at must include a timezone")
        return value

    @field_validator("record_code", "process_area", "source", "description", "potential_effect", "existing_controls", "planned_action", mode="before")
    @classmethod
    def trim(cls, value):
        if not isinstance(value, str):
            return value
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("This field cannot be blank")
        return cleaned

class RiskOpportunityReview(BaseModel):
    status: str = Field(pattern="^(in_progress|effective|accepted|ineffective)$")
    residual_likelihood: int = Field(ge=1, le=5)
    residual_impact: int = Field(ge=1, le=5)
    effectiveness_evidence: str = Field(min_length=10, max_length=4000)

    @field_validator("residual_likelihood", "residual_impact", mode="before")
    @classmethod
    def reject_boolean_residual_scores(cls, value):
        if isinstance(value, bool):
            raise ValueError("residual risk scores must not be booleans")
        return value

    @field_validator("effectiveness_evidence", mode="before")
    @classmethod
    def trim_effectiveness_evidence(cls, value):
        if not isinstance(value, str):
            return value
        cleaned = value.strip()
        if len(cleaned) < 10:
            raise ValueError("Effectiveness evidence must contain at least 10 non-whitespace characters")
        return cleaned

class RiskOpportunityView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    record_code: str
    record_type: str
    process_area: str
    source: str
    description: str
    potential_effect: str
    likelihood: int
    impact: int
    existing_controls: str
    planned_action: str
    owner_id: int
    due_at: datetime | None
    status: str
    residual_likelihood: int | None
    residual_impact: int | None
    effectiveness_evidence: str | None
    created_by: int
    reviewed_by: int | None
    reviewed_at: datetime | None
    created_at: datetime


class RiskOpportunityReassignment(BaseModel):
    owner_id: int = Field(gt=0)

    @field_validator("owner_id", mode="before")
    @classmethod
    def reject_boolean_owner_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("owner_id must not be a boolean")
        return value
