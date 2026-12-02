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
    short_value = "bad" if field == "failure_mode" else "too short"
    with pytest.raises(ValidationError):
        FailureAnalysisRecordCreate(**valid_payload(**{field: short_value}))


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


from types import SimpleNamespace
from app.api.quality import _validate_failure_analysis_acceptance_gate


def _fa_event(event_id, event_type, *, source_event_id=None, decision=None, created_at=None):
    return SimpleNamespace(
        id=event_id,
        event_type=event_type,
        created_at=created_at or datetime(2026, 1, event_id, tzinfo=timezone.utc),
        details={"source_event_id": source_event_id, "decision": decision},
    )


from datetime import datetime, timezone


def test_failure_analysis_gate_preserves_legacy_nc_without_structured_analysis():
    _validate_failure_analysis_acceptance_gate([])


def test_failure_analysis_gate_rejects_unreviewed_submission():
    submitted = _fa_event(1, "structured_failure_analysis_submitted")
    with pytest.raises(HTTPException) as exc:
        _validate_failure_analysis_acceptance_gate([submitted])
    assert exc.value.status_code == 409


@pytest.mark.parametrize("decision", ["rejected", "needs_more_evidence"])
def test_failure_analysis_gate_rejects_nonaccepted_decision(decision):
    submitted = _fa_event(1, "structured_failure_analysis_submitted")
    review = _fa_event(2, "structured_failure_analysis_reviewed", source_event_id=1, decision=decision)
    with pytest.raises(HTTPException) as exc:
        _validate_failure_analysis_acceptance_gate([submitted, review])
    assert exc.value.status_code == 409


def test_failure_analysis_gate_accepts_latest_submission_only_when_linked_review_accepted():
    old = _fa_event(1, "structured_failure_analysis_submitted")
    latest = _fa_event(2, "structured_failure_analysis_submitted")
    old_review = _fa_event(3, "structured_failure_analysis_reviewed", source_event_id=1, decision="accepted")
    latest_review = _fa_event(4, "structured_failure_analysis_reviewed", source_event_id=2, decision="accepted")
    _validate_failure_analysis_acceptance_gate([old, latest, old_review, latest_review])


def test_failure_analysis_gate_does_not_accept_review_linked_to_different_submission():
    submitted = _fa_event(1, "structured_failure_analysis_submitted")
    unrelated_review = _fa_event(2, "structured_failure_analysis_reviewed", source_event_id=99, decision="accepted")
    with pytest.raises(HTTPException) as exc:
        _validate_failure_analysis_acceptance_gate([submitted, unrelated_review])
    assert exc.value.status_code == 409
