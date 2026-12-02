import pytest
from pydantic import ValidationError
from app.schemas_method_change_impact import MethodChangeImpactCreate,MethodChangeImpactReview

def test_method_change_requires_distinct_versions_and_impact_evidence():
    payload=MethodChangeImpactCreate(change_code="MCH-OPTO-001",method_document_id=1,from_version="1.0",to_version="2.0",change_summary="Revision changes test conditions and measurement procedure.",technical_change_details={"changed_parameters":["temperature"],"changed_steps":["measurement sequence"]},impact_evaluation="Assess impact on optocoupler product family, test stage, measurement characteristics, existing records, active tasks and issued reports.",evidence_references=["revision-diff.pdf","technical-review.xlsx"])
    assert payload.from_version=="1.0"
    with pytest.raises(ValidationError):
        MethodChangeImpactCreate(**{**payload.model_dump(),"to_version":"1.0"})
    with pytest.raises(ValidationError):
        MethodChangeImpactCreate(**{**payload.model_dump(),"evidence_references":[" ",""]})

def test_method_change_review_requires_valid_disposition_and_conclusion():
    MethodChangeImpactReview(disposition="revalidation_required",review_conclusion="The revised method changes test conditions and requires independent revalidation before use.")
    with pytest.raises(ValidationError):
        MethodChangeImpactReview(disposition="accept",review_conclusion="The revised method changes test conditions and requires independent revalidation before use.")
    with pytest.raises(ValidationError):
        MethodChangeImpactReview(disposition="no_impact",review_conclusion="ok")

from app.models.method_change_impact import MethodChangeImpactEvent, _block_method_change_event_update, _block_method_change_event_delete


def test_method_change_impact_event_is_append_only():
    event = MethodChangeImpactEvent()
    with pytest.raises(ValueError, match="append-only"):
        _block_method_change_event_update(None, None, event)
    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_method_change_event_delete(None, None, event)
