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
    owner_id: int
    due_at: datetime | None = None

    @field_validator("record_code", "process_area", "source", "description", "potential_effect", "existing_controls", "planned_action")
    @classmethod
    def trim(cls, value): return value.strip()

class RiskOpportunityReview(BaseModel):
    status: str = Field(pattern="^(in_progress|effective|accepted|ineffective)$")
    residual_likelihood: int = Field(ge=1, le=5)
    residual_impact: int = Field(ge=1, le=5)
    effectiveness_evidence: str = Field(min_length=10, max_length=4000)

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
