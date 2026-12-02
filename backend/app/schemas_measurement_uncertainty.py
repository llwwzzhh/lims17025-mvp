"""Validated measurement uncertainty budgets linked to approved method validation."""
from datetime import datetime
from math import isfinite, sqrt

from pydantic import BaseModel, ConfigDict, Field, model_validator


class UncertaintyCreate(BaseModel):
    assessment_code: str = Field(min_length=3, max_length=80)
    method_validation_id: int
    measurand: str = Field(min_length=2, max_length=200)
    measurement_range: str = Field(min_length=2, max_length=200)
    unit: str = Field(min_length=1, max_length=40)
    budget_components: list[dict] = Field(min_length=1)
    combined_standard_uncertainty: float = Field(gt=0)
    coverage_factor: float = Field(gt=0, le=5)
    expanded_uncertainty: float = Field(gt=0)
    confidence_level: str = Field(min_length=2, max_length=40)
    decision_rule: str = Field(min_length=10, max_length=3000)

    @model_validator(mode="after")
    def check_budget(self):
        if not isfinite(self.coverage_factor) or not isfinite(self.combined_standard_uncertainty) or not isfinite(self.expanded_uncertainty):
            raise ValueError("Uncertainty values must be finite numbers")

        variance_sum = 0.0
        required = {"source", "distribution", "sensitivity_coefficient", "standard_uncertainty"}
        for item in self.budget_components:
            if not required.issubset(item):
                raise ValueError("Each budget component needs source, distribution, sensitivity_coefficient and standard_uncertainty")
            if not str(item["source"]).strip() or not str(item["distribution"]).strip():
                raise ValueError("Budget component source and distribution must not be empty")
            try:
                coefficient = float(item["sensitivity_coefficient"])
                standard_uncertainty = float(item["standard_uncertainty"])
            except (TypeError, ValueError):
                raise ValueError("Sensitivity coefficient and standard uncertainty must be numeric")
            if not isfinite(coefficient) or not isfinite(standard_uncertainty):
                raise ValueError("Budget component values must be finite numbers")
            if standard_uncertainty < 0:
                raise ValueError("Standard uncertainty cannot be negative")
            variance_sum += (coefficient * standard_uncertainty) ** 2

        calculated = sqrt(variance_sum)
        tolerance = max(1e-12, calculated * 1e-6)
        if abs(self.combined_standard_uncertainty - calculated) > tolerance:
            raise ValueError(
                "Combined standard uncertainty must equal the root-sum-square of "
                "sensitivity coefficient × standard uncertainty for all budget components"
            )
        expected_expanded = self.combined_standard_uncertainty * self.coverage_factor
        expanded_tolerance = max(1e-12, expected_expanded * 1e-6)
        if abs(self.expanded_uncertainty - expected_expanded) > expanded_tolerance:
            raise ValueError(
                "Expanded uncertainty must equal combined standard uncertainty × coverage factor "
                "within the documented numerical tolerance"
            )
        return self


class UncertaintyReview(BaseModel):
    status: str = Field(pattern="^(approved|rejected|needs_action)$")
    conclusion: str = Field(min_length=20, max_length=4000)


class UncertaintyView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    assessment_code: str
    method_validation_id: int
    measurand: str
    measurement_range: str
    unit: str
    budget_components: list
    combined_standard_uncertainty: float
    coverage_factor: float
    expanded_uncertainty: float
    confidence_level: str
    decision_rule: str
    status: str
    conclusion: str | None
    created_by: int
    reviewed_by: int | None
    reviewed_at: datetime | None
    created_at: datetime
