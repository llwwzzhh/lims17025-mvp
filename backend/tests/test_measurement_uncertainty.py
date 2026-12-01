import pytest
from pydantic import ValidationError
from app.schemas_measurement_uncertainty import UncertaintyCreate,UncertaintyReview

def valid_payload():
 return dict(assessment_code="MU-OPTO-001",method_validation_id=1,measurand="Isolation voltage",measurement_range="0-5000",unit="V",budget_components=[{"source":"calibration","distribution":"normal","sensitivity_coefficient":1,"standard_uncertainty":2}],combined_standard_uncertainty=3.0,coverage_factor=2.0,expanded_uncertainty=6.0,confidence_level="approximately 95%",decision_rule="Apply the documented guard band decision rule for conformity assessment.")

def test_expanded_uncertainty_must_cover_combined_uncertainty():
 UncertaintyCreate(**valid_payload())
 with pytest.raises(ValidationError):UncertaintyCreate(**{**valid_payload(),"expanded_uncertainty":5.0})

def test_budget_components_require_traceable_fields():
 with pytest.raises(ValidationError):UncertaintyCreate(**{**valid_payload(),"budget_components":[{"source":"unknown"}]})
 UncertaintyReview(status="approved",conclusion="Budget and calculation were independently reviewed against the stated method.")
