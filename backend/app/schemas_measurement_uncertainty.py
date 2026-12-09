"""Validated measurement uncertainty budgets linked to approved method validation."""
from datetime import datetime
from math import isfinite, sqrt

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator



def _correlation_matrix_is_positive_semidefinite(matrix: list[list[float]], tolerance: float = 1e-10) -> bool:
    """Check a symmetric correlation matrix using a tolerant semidefinite Cholesky factorization."""
    size = len(matrix)
    lower = [[0.0 for _ in range(size)] for _ in range(size)]
    for row in range(size):
        for column in range(row + 1):
            residual = matrix[row][column] - sum(
                lower[row][k] * lower[column][k] for k in range(column)
            )
            if row == column:
                if residual < -tolerance:
                    return False
                lower[row][column] = sqrt(max(0.0, residual))
            elif lower[column][column] > tolerance:
                lower[row][column] = residual / lower[column][column]
            elif abs(residual) > tolerance:
                return False
    return True


class UncertaintyCreate(BaseModel):
    assessment_code: str = Field(min_length=3, max_length=80)
    method_validation_id: int = Field(gt=0)
    measurand: str = Field(min_length=2, max_length=200)
    measurement_range: str = Field(min_length=2, max_length=200)
    unit: str = Field(min_length=1, max_length=40)
    budget_components: list[dict] = Field(min_length=1)
    combined_standard_uncertainty: float = Field(gt=0)
    coverage_factor: float = Field(gt=0, le=5)
    expanded_uncertainty: float = Field(gt=0)
    effective_degrees_of_freedom: float | None = None
    confidence_level: str = Field(min_length=2, max_length=40)
    decision_rule: str = Field(min_length=10, max_length=3000)

    @field_validator(
        "method_validation_id", "combined_standard_uncertainty", "coverage_factor",
        "expanded_uncertainty", "effective_degrees_of_freedom", mode="before",
    )
    @classmethod
    def reject_boolean_numeric_inputs(cls, value):
        if isinstance(value, bool):
            raise ValueError("Measurement uncertainty numeric inputs must not be booleans")
        return value

    @field_validator(
        "assessment_code", "measurand", "measurement_range", "unit",
        "confidence_level", "decision_rule", mode="before",
    )
    @classmethod
    def trim_required_uncertainty_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def check_budget(self):
        if not isfinite(self.coverage_factor) or not isfinite(self.combined_standard_uncertainty) or not isfinite(self.expanded_uncertainty):
            raise ValueError("Uncertainty values must be finite numbers")

        variance_sum = 0.0
        welch_satterthwaite_denominator = 0.0
        components_by_source = {}
        correlated_components = False
        required = {"source", "distribution", "sensitivity_coefficient", "standard_uncertainty"}
        for item in self.budget_components:
            if not required.issubset(item):
                raise ValueError("Each budget component needs source, distribution, sensitivity_coefficient and standard_uncertainty")
            if not str(item["source"]).strip() or not str(item["distribution"]).strip():
                raise ValueError("Budget component source and distribution must not be empty")
            distribution = str(item["distribution"]).strip().lower()
            if distribution not in {"normal", "rectangular", "triangular", "u_shaped", "other"}:
                raise ValueError("Distribution must be normal, rectangular, triangular, u_shaped or other")
            if isinstance(item["sensitivity_coefficient"], bool) or isinstance(item["standard_uncertainty"], bool):
                raise ValueError("Sensitivity coefficient and standard uncertainty must not be booleans")
            try:
                coefficient = float(item["sensitivity_coefficient"])
                standard_uncertainty = float(item["standard_uncertainty"])
            except (TypeError, ValueError):
                raise ValueError("Sensitivity coefficient and standard uncertainty must be numeric")
            if not isfinite(coefficient) or not isfinite(standard_uncertainty):
                raise ValueError("Budget component values must be finite numbers")
            if standard_uncertainty < 0:
                raise ValueError("Standard uncertainty cannot be negative")
            raw_value = item.get("input_value")
            divisor = item.get("divisor")
            if raw_value is not None or divisor is not None:
                if raw_value is None or divisor is None:
                    raise ValueError("Distribution conversion requires both input_value and divisor")
                if isinstance(raw_value, bool) or isinstance(divisor, bool):
                    raise ValueError("Distribution input_value and divisor must not be booleans")
                try:
                    raw_value = float(raw_value)
                    divisor = float(divisor)
                except (TypeError, ValueError):
                    raise ValueError("Distribution input_value and divisor must be numeric")
                if not isfinite(raw_value) or not isfinite(divisor) or divisor <= 0:
                    raise ValueError("Distribution input_value must be finite and divisor must be positive and finite")
                expected_divisors = {"rectangular": sqrt(3), "triangular": sqrt(6), "u_shaped": sqrt(2)}
                if distribution in expected_divisors and abs(divisor - expected_divisors[distribution]) > 1e-6:
                    raise ValueError("Divisor does not match the selected probability distribution")
                expected_standard = abs(raw_value) / divisor
                conversion_tolerance = max(1e-12, expected_standard * 1e-6)
                if abs(standard_uncertainty - expected_standard) > conversion_tolerance:
                    raise ValueError("Standard uncertainty must equal absolute input_value divided by distribution divisor")
            source = str(item["source"]).strip()
            if not source:
                raise ValueError("Budget component source must not be empty")
            source_key = source.casefold()
            if any(existing.casefold() == source_key for existing in components_by_source):
                raise ValueError("Budget component source names must be unique, ignoring case")
            correlations = item.get("correlations", {})
            if not isinstance(correlations, dict):
                raise ValueError("Component correlations must be an object keyed by other component source")
            for other_source, rho in correlations.items():
                if str(other_source).strip() == source:
                    raise ValueError("A component cannot be correlated with itself")
                if isinstance(rho, bool):
                    raise ValueError("Correlation coefficients must not be booleans")
                try:
                    rho = float(rho)
                except (TypeError, ValueError):
                    raise ValueError("Correlation coefficients must be numeric")
                if not isfinite(rho) or rho < -1 or rho > 1:
                    raise ValueError("Correlation coefficients must be between -1 and 1")
                if rho != 0:
                    correlated_components = True
            contribution = coefficient * standard_uncertainty
            contribution_variance = contribution * contribution
            if not isfinite(contribution) or not isfinite(contribution_variance):
                raise ValueError("Budget component contribution and variance must remain finite")
            components_by_source[source] = {"contribution": contribution, "correlations": correlations}
            variance_sum += contribution_variance
            if not isfinite(variance_sum):
                raise ValueError("Combined uncertainty variance must remain finite")
            degrees_of_freedom = item.get("degrees_of_freedom")
            if degrees_of_freedom is not None:
                if isinstance(degrees_of_freedom, bool):
                    raise ValueError("Degrees of freedom must not be a boolean")
                try:
                    degrees_of_freedom = float(degrees_of_freedom)
                except (TypeError, ValueError):
                    raise ValueError("Degrees of freedom must be a positive finite number")
                if not isfinite(degrees_of_freedom) or degrees_of_freedom <= 0:
                    raise ValueError("Degrees of freedom must be a positive finite number")
                contribution_fourth_power = contribution_variance * contribution_variance
                if not isfinite(contribution_fourth_power):
                    raise ValueError("Welch-Satterthwaite contribution must remain finite")
                welch_satterthwaite_denominator += contribution_fourth_power / degrees_of_freedom
                if not isfinite(welch_satterthwaite_denominator):
                    raise ValueError("Welch-Satterthwaite denominator must remain finite")

        source_names = set(components_by_source)
        ordered_sources = sorted(source_names)
        correlation_matrix = [[1.0 if i == j else 0.0 for j in range(len(ordered_sources))] for i in range(len(ordered_sources))]
        source_positions = {source: index for index, source in enumerate(ordered_sources)}
        for source, component in components_by_source.items():
            for other_source, rho in component["correlations"].items():
                other_source = str(other_source).strip()
                if other_source not in source_names:
                    raise ValueError("Correlation references an unknown budget component source")
                other_correlations = components_by_source[other_source]["correlations"]
                reverse = other_correlations.get(source)
                if reverse is None or abs(float(reverse) - float(rho)) > 1e-9:
                    raise ValueError("Component correlations must be declared symmetrically with matching coefficients")
                i, j = source_positions[source], source_positions[other_source]
                correlation_matrix[i][j] = float(rho)
                correlation_matrix[j][i] = float(rho)
                if source < other_source:
                    covariance = 2 * float(rho) * component["contribution"] * components_by_source[other_source]["contribution"]
                    if not isfinite(covariance):
                        raise ValueError("Correlated uncertainty contribution must remain finite")
                    variance_sum += covariance
                    if not isfinite(variance_sum):
                        raise ValueError("Combined uncertainty variance must remain finite")
        if correlated_components and not _correlation_matrix_is_positive_semidefinite(correlation_matrix):
            raise ValueError("Correlation matrix must be positive semidefinite")
        if variance_sum < -1e-12:
            raise ValueError("Correlation matrix produces a negative combined variance")
        variance_sum = max(0.0, variance_sum)
        if correlated_components:
            welch_satterthwaite_denominator = 0.0
        calculated = sqrt(variance_sum)
        tolerance = max(1e-12, calculated * 1e-6)
        if abs(self.combined_standard_uncertainty - calculated) > tolerance:
            raise ValueError(
                "Combined standard uncertainty must equal the root-sum-square of "
                "sensitivity coefficient × standard uncertainty for all budget components"
            )
        expected_expanded = self.combined_standard_uncertainty * self.coverage_factor
        if not isfinite(expected_expanded):
            raise ValueError("Expanded uncertainty calculation must remain finite")
        expanded_tolerance = max(1e-12, expected_expanded * 1e-6)
        if abs(self.expanded_uncertainty - expected_expanded) > expanded_tolerance:
            raise ValueError(
                "Expanded uncertainty must equal combined standard uncertainty × coverage factor "
                "within the documented numerical tolerance"
            )
        combined_variance_squared = variance_sum * variance_sum
        if welch_satterthwaite_denominator > 0 and not isfinite(combined_variance_squared):
            raise ValueError("Effective degrees of freedom calculation must remain finite")
        self.effective_degrees_of_freedom = (
            combined_variance_squared / welch_satterthwaite_denominator
            if welch_satterthwaite_denominator > 0 else None
        )
        if self.effective_degrees_of_freedom is not None and not isfinite(self.effective_degrees_of_freedom):
            raise ValueError("Effective degrees of freedom must remain finite")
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
    effective_degrees_of_freedom: float | None
    confidence_level: str
    decision_rule: str
    status: str
    conclusion: str | None
    created_by: int
    reviewed_by: int | None
    reviewed_at: datetime | None
    created_at: datetime
