"""Validation schemas for quality objectives and KPI records."""
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, model_validator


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

    @model_validator(mode="after")
    def validate_period(self):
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
