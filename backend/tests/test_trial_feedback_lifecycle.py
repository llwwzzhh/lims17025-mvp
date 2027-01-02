"""Trial feedback lifecycle and separation-of-duties regression tests."""
import pytest
from app.models.trial_feedback import _validate_feedback_insert, _validate_feedback_event
from app.api.trial_feedback import _require_verification_ready
from fastapi import HTTPException
from types import SimpleNamespace

def test_trial_feedback_is_separate_source_with_controlled_categories_and_initial_state():
    good=SimpleNamespace(feedback_code="TF-001",source="pilot",category="bug",severity="high",status="submitted")
    _validate_feedback_insert(None,None,good)
    for field,value in (("source","customer"),("category","complaint"),("severity","urgent"),("status","closed")):
        bad=SimpleNamespace(feedback_code="TF-002",source="pilot",category="bug",severity="high",status="submitted")
        setattr(bad,field,value)
        with pytest.raises(ValueError): _validate_feedback_insert(None,None,bad)

def test_trial_feedback_event_rejects_invalid_transition_and_requires_notes():
    event=SimpleNamespace(action="verified",from_status="defect_open",to_status="closed",notes="done",feedback_id=1)
    with pytest.raises(ValueError,match="allowed transition"): _validate_feedback_event(None,None,event)

def test_trial_feedback_event_rejects_empty_notes():
    event=SimpleNamespace(action="triage",from_status="submitted",to_status="triaged",notes=" ",feedback_id=1)
    with pytest.raises(ValueError,match="substantive"): _validate_feedback_event(None,None,event)


def test_reopened_feedback_must_return_to_remediation_before_verification():
    ready=SimpleNamespace(status="ready_for_verification")
    _require_verification_ready(ready)
    reopened=SimpleNamespace(status="reopened")
    with pytest.raises(HTTPException) as exc:
        _require_verification_ready(reopened)
    assert exc.value.status_code == 409
    assert "reassigned to remediation" in exc.value.detail
