import pytest
from pydantic import ValidationError

from app.schemas_measurement_uncertainty import UncertaintyCreate, UncertaintyReview


def valid_payload():
    return dict(
        assessment_code="MU-OPTO-001",
        method_validation_id=1,
        measurand="Isolation voltage",
        measurement_range="0-5000",
        unit="V",
        budget_components=[
            {"source": "calibration", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 2},
            {"source": "repeatability", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 2.23606797749979},
        ],
        combined_standard_uncertainty=3.0,
        coverage_factor=2.0,
        expanded_uncertainty=6.0,
        confidence_level="approximately 95%",
        decision_rule="Apply the documented guard band decision rule for conformity assessment.",
    )


def test_expanded_uncertainty_must_cover_combined_uncertainty():
    UncertaintyCreate(**valid_payload())
    with pytest.raises(ValidationError):
        UncertaintyCreate(**{**valid_payload(), "expanded_uncertainty": 5.0})



def test_expanded_uncertainty_must_match_coverage_factor_calculation():
    with pytest.raises(ValidationError, match="must equal"):
        UncertaintyCreate(**{**valid_payload(), "expanded_uncertainty": 6.5})


def test_combined_uncertainty_must_match_budget_root_sum_square():
    with pytest.raises(ValidationError, match="root-sum-square"):
        UncertaintyCreate(**{**valid_payload(), "combined_standard_uncertainty": 4.0})


def test_budget_components_require_traceable_fields_and_numeric_values():
    with pytest.raises(ValidationError):
        UncertaintyCreate(**{**valid_payload(), "budget_components": [{"source": "unknown"}]})
    with pytest.raises(ValidationError):
        UncertaintyCreate(**{**valid_payload(), "budget_components": [
            {"source": "calibration", "distribution": "normal", "sensitivity_coefficient": "nan", "standard_uncertainty": 2},
            {"source": "repeatability", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 2.23606797749979},
        ]})


def test_negative_standard_uncertainty_is_rejected():
    with pytest.raises(ValidationError, match="cannot be negative"):
        UncertaintyCreate(**{**valid_payload(), "budget_components": [
            {"source": "calibration", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": -2},
            {"source": "repeatability", "distribution": "normal", "sensitivity_coefficient": 1, "standard_uncertainty": 2.23606797749979},
        ]})


def test_review_requires_independent_review_conclusion_text():
    UncertaintyReview(status="approved", conclusion="Budget and calculation were independently reviewed against the stated method.")
