import pytest
from pydantic import ValidationError

from app.schemas_quality import FailureAnalysisRecordCreate, FailureAnalysisReviewCreate


def valid_payload(**overrides):
    values = {
        "analysis_method": "curve_tracing",
        "failure_mode": "Collector-emitter leakage exceeds limit",
        "observed_evidence": "Measured leakage current is above the approved product limit on three samples.",
        "root_cause_hypothesis": "A localized die attach void may have caused thermal stress concentration.",
        "hypothesis_verification": "X-ray inspection and cross-section comparison were used to evaluate the suspected void.",
        "conclusion": "The physical evidence supports die attach voiding as the most likely failure mechanism.",
        "evidence_ids": [12, 13],
    }
    values.update(overrides)
    return values


def test_structured_failure_analysis_accepts_complete_record():
    record = FailureAnalysisRecordCreate(**valid_payload())
    assert record.analysis_method == "curve_tracing"
    assert record.evidence_ids == [12, 13]


@pytest.mark.parametrize("field", [
    "failure_mode", "observed_evidence", "root_cause_hypothesis",
    "hypothesis_verification", "conclusion",
])
def test_structured_failure_analysis_rejects_insufficient_narrative(field):
    with pytest.raises(ValidationError):
        FailureAnalysisRecordCreate(**valid_payload(**{field: "too short"}))


def test_structured_failure_analysis_rejects_unknown_analysis_method():
    with pytest.raises(ValidationError):
        FailureAnalysisRecordCreate(**valid_payload(analysis_method="guessing"))


@pytest.mark.parametrize("decision", ["accepted", "rejected", "needs_more_evidence"])
def test_failure_analysis_review_accepts_controlled_decisions(decision):
    review = FailureAnalysisReviewCreate(decision=decision, notes="Reviewed evidence and rationale in detail.")
    assert review.decision == decision


def test_failure_analysis_review_rejects_short_notes():
    with pytest.raises(ValidationError):
        FailureAnalysisReviewCreate(decision="accepted", notes="ok")


from fastapi import HTTPException
from app.api.quality import _validate_failure_analysis_reviewer


def test_failure_analysis_review_requires_independent_reviewer():
    _validate_failure_analysis_reviewer(actor_id=99, author_id=10, nc_creator_id=11, nc_owner_id=12)


@pytest.mark.parametrize("actor_id", [10, 11, 12])
def test_failure_analysis_review_rejects_author_creator_and_owner(actor_id):
    with pytest.raises(HTTPException) as exc:
        _validate_failure_analysis_reviewer(actor_id=actor_id, author_id=10, nc_creator_id=11, nc_owner_id=12)
    assert exc.value.status_code == 403
