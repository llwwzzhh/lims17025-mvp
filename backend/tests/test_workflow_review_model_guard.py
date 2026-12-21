import pytest
from datetime import datetime, timezone
from types import SimpleNamespace

from app.models.quality import (
    _validate_workflow_review_insert, _block_workflow_review_mutation,
)


class Result:
    def mappings(self): return self
    def first(self): return {"created_by": 10, "assigned_to": 11}


class Connection:
    def execute(self, *args, **kwargs): return Result()


def test_workflow_review_requires_independent_reviewer_and_aware_timestamp():
    base = dict(
        task_id=4, stage="technical", decision="accepted",
        comments="Reviewed the raw results and acceptance criteria.",
        reviewer_id=12, reviewed_at=datetime.now(timezone.utc),
    )
    _validate_workflow_review_insert(None, Connection(), SimpleNamespace(**base))
    for field, value in (
        ("reviewer_id", 10), ("reviewer_id", 11),
        ("stage", "execution"), ("decision", "pending"),
        ("reviewed_at", datetime(2026, 12, 1)),
        ("task_id", True),
    ):
        with pytest.raises(ValueError):
            _validate_workflow_review_insert(
                None, Connection(), SimpleNamespace(**{**base, field: value})
            )

    with pytest.raises(ValueError, match="substantive comments"):
        _validate_workflow_review_insert(
            None, Connection(), SimpleNamespace(**{**base, "decision": "rejected", "comments": " "})
        )


def test_workflow_review_cannot_be_updated_or_deleted():
    item = SimpleNamespace()
    with pytest.raises(ValueError, match="append-only"):
        _block_workflow_review_mutation(None, None, item)



def test_review_schema_requires_substantive_reason_for_rejection_or_return():
    from pydantic import ValidationError
    from app.schemas_quality import ReviewCreate

    assert ReviewCreate(decision="accepted", comments="  ").comments is None
    assert ReviewCreate(decision="rejected", comments="Insufficient evidence.").comments == "Insufficient evidence."
    for decision in ("rejected", "needs_correction"):
        for comments in (None, "  ", "bad"):
            with pytest.raises(ValidationError):
                ReviewCreate(decision=decision, comments=comments)
