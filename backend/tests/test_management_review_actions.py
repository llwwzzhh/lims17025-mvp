from datetime import datetime, timezone
import pytest
from pydantic import ValidationError
from app.schemas_management_review_actions import ManagementReviewActionCreate, ManagementReviewActionUpdate

def test_management_review_action_requires_timezone_and_traceable_fields():
    payload=ManagementReviewActionCreate(review_id=1,action_code="MR-ACT-001",description="Validate the optocoupler reliability method and retain evidence.",owner_id=2,due_at=datetime(2026,12,31,tzinfo=timezone.utc))
    assert payload.review_id==1
    with pytest.raises(ValidationError):
        ManagementReviewActionCreate(review_id=1,action_code="MR-ACT-002",description="Validate the optocoupler reliability method and retain evidence.",owner_id=2,due_at=datetime(2026,12,31))

def test_action_update_requires_evidence_and_valid_state():
    ManagementReviewActionUpdate(status="completed",completion_evidence="Approved validation protocol and raw evidence archived.")
    with pytest.raises(ValidationError):
        ManagementReviewActionUpdate(status="completed",completion_evidence="short")
    with pytest.raises(ValidationError):
        ManagementReviewActionUpdate(status="done",completion_evidence="A sufficiently long evidence description.")
