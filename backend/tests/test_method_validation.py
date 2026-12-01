from pydantic import ValidationError
import pytest
from app.schemas_method_validation import MethodValidationCreate,MethodValidationReview

def test_method_validation_requires_protocol_criteria_and_evidence():
    payload=MethodValidationCreate(validation_code="MV-OPTO-001",method_document_id=1,method_version="2.0",activity_type="verification",intended_use="Verify the laboratory method for optocoupler reliability testing.",product_family="Optocoupler",test_stage="reliability",characteristics={"repeatability":"precision study"},acceptance_criteria={"repeatability":"within predefined limit"},protocol_reference="PRO-MV-001 rev A",evidence_references=["raw-data.csv","validation-report.pdf"])
    assert payload.activity_type=="verification"
    with pytest.raises(ValidationError):
        MethodValidationCreate(**{**payload.model_dump(),"evidence_references":[" ",""]})

def test_method_review_requires_independent_review_conclusion():
    MethodValidationReview(status="approved",conclusion="Evidence reviewed and method meets the documented intended use.")
    with pytest.raises(ValidationError):
        MethodValidationReview(status="approved",conclusion="ok")
    with pytest.raises(ValidationError):
        MethodValidationReview(status="pending",conclusion="A sufficiently detailed review conclusion.")
