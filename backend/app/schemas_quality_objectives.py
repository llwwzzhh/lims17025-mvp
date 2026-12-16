"""Validation schemas for quality objectives and KPI records."""
from datetime import datetime
from math import isfinite
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class QualityObjectiveCreate(BaseModel):
    objective_code: str = Field(min_length=3, max_length=80)
    title: str = Field(min_length=3, max_length=240)
    description: str = Field(min_length=10, max_length=4000)
    metric_name: str = Field(min_length=2, max_length=160)
    unit: str = Field(min_length=1, max_length=40)
    target_operator: str = Field(pattern="^(gte|lte|eq)$")
    target_value: float
    measurement_frequency: str = Field(pattern="^(weekly|monthly|quarterly|annually)$")
    data_source: str = Field(min_length=3, max_length=240)
    owner_id: int
    period_start: datetime
    period_end: datetime

    @field_validator("owner_id", mode="before")
    @classmethod
    def reject_boolean_owner_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("owner_id must be an integer, not a boolean")
        return value

    @field_validator("target_value", mode="before")
    @classmethod
    def reject_boolean_target_value(cls, value):
        if isinstance(value, bool):
            raise ValueError("target_value must be numeric, not a boolean")
        return value

    @model_validator(mode="after")
    def validate_period(self):
        if not isfinite(self.target_value):
            raise ValueError("Objective target_value must be a finite number")
        for field_name, value in (("period_start", self.period_start), ("period_end", self.period_end)):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{field_name} must include a timezone")
        if self.period_end <= self.period_start:
            raise ValueError("Objective period end must be after period start")
        return self


class QualityObjectiveMeasurementCreate(BaseModel):
    period_label: str = Field(min_length=2, max_length=80)
    measured_value: float
    measured_at: datetime
    data_reference: str = Field(min_length=3, max_length=1000)
    analysis: str = Field(min_length=20, max_length=4000)
    corrective_action_required: bool = False

    @field_validator("measured_value", mode="before")
    @classmethod
    def reject_boolean_measured_value(cls, value):
        if isinstance(value, bool):
            raise ValueError("measured_value must be numeric, not a boolean")
        return value

    @model_validator(mode="after")
    def validate_measurement(self):
        if not isfinite(self.measured_value):
            raise ValueError("Measured value must be a finite number")
        if self.measured_at.tzinfo is None or self.measured_at.utcoffset() is None:
            raise ValueError("Measurement timestamp must include a timezone")
        if not self.data_reference.strip() or not self.analysis.strip():
            raise ValueError("Measurement source and analysis cannot be blank")
        return self


class QualityObjectiveView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    objective_code: str
    title: str
    description: str
    metric_name: str
    unit: str
    target_operator: str
    target_value: float
    measurement_frequency: str
    data_source: str
    owner_id: int
    period_start: datetime
    period_end: datetime
    status: str
    approved_by: int | None
    approved_at: datetime | None
    created_by: int
    created_at: datetime


class QualityObjectiveMeasurementView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    objective_id: int
    period_label: str
    measured_value: float
    measured_at: datetime
    data_reference: str
    analysis: str
    corrective_action_required: bool
    recorded_by: int
    recorded_at: datetime
    snapshot: dict



class QualityObjectiveNonconformityLinkCreate(BaseModel):
    nonconformity_id: int
    rationale: str = Field(min_length=20, max_length=4000)

    @field_validator("nonconformity_id", mode="before")
    @classmethod
    def reject_boolean_nonconformity_id(cls, value):
        if isinstance(value, bool):
            raise ValueError("nonconformity_id must be an integer, not a boolean")
        return value

    @field_validator("rationale")
    @classmethod
    def validate_rationale(cls, value):
        if len(value.strip()) < 20:
            raise ValueError("A substantive KPI-to-NC linkage rationale is required")
        return value.strip()


class QualityObjectiveLifecycleAction(BaseModel):
    rationale: str = Field(min_length=20, max_length=4000)

    @field_validator("rationale")
    @classmethod
    def validate_rationale(cls, value):
        normalized = value.strip()
        if len(normalized) < 20:
            raise ValueError("A substantive lifecycle rationale is required")
        return normalized
