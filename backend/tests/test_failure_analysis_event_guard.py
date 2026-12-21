from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.models.quality import _validate_nonconformity_event_insert


class _Result:
    def __init__(self, row):
        self.row = row

    def mappings(self):
        return self

    def first(self):
        return self.row


class _Connection:
    def __init__(self, *rows):
        self.rows = list(rows)

    def execute(self, *_args, **_kwargs):
        return _Result(self.rows.pop(0) if self.rows else None)


def _event(event_type, actor_id, details):
    return SimpleNamespace(
        nonconformity_id=7,
        actor_id=actor_id,
        event_type=event_type,
        details=details,
        created_at=datetime.now(timezone.utc),
    )


def _analysis_details(**overrides):
    details = {
        "analysis_method": "electrical_characterization",
        "failure_mode": "Intermittent output response",
        "observed_evidence": "Repeated measurements show intermittent output response.",
        "root_cause_hypothesis": "A marginal bond interface may cause intermittent conduction.",
        "hypothesis_verification": "Cross-check electrical signatures against physical inspection.",
        "conclusion": "The evidence supports the bond interface as the likely cause.",
        "evidence_ids": [],
    }
    details.update(overrides)
    return details


def test_structured_failure_analysis_submission_requires_complete_content():
    parent = {"created_by": 10, "owner_id": 11}
    _validate_nonconformity_event_insert(
        None, _Connection(parent),
        _event("structured_failure_analysis_submitted", 12, _analysis_details()),
    )
    with pytest.raises(ValueError, match="complete method"):
        _validate_nonconformity_event_insert(
            None, _Connection(parent),
            _event("structured_failure_analysis_submitted", 12, _analysis_details(conclusion="")),
        )


def test_structured_failure_analysis_review_requires_same_nc_source_and_independent_reviewer():
    parent = {"created_by": 10, "owner_id": 11}
    source = {"actor_id": 12, "details": _analysis_details()}
    details = {
        "source_event_id": 30,
        "decision": "accepted",
        "notes": "The objective evidence supports the submitted failure analysis.",
    }
    _validate_nonconformity_event_insert(
        None, _Connection(parent, source),
        _event("structured_failure_analysis_reviewed", 13, details),
    )
    for actor_id in (10, 11, 12):
        with pytest.raises(ValueError, match="independent"):
            _validate_nonconformity_event_insert(
                None, _Connection(parent, source),
                _event("structured_failure_analysis_reviewed", actor_id, details),
            )


def test_structured_failure_analysis_review_rejects_missing_source_and_invalid_decision():
    parent = {"created_by": 10, "owner_id": 11}
    details = {
        "source_event_id": 30,
        "decision": "accepted",
        "notes": "The objective evidence supports the submitted failure analysis.",
    }
    with pytest.raises(ValueError, match="same nonconformity"):
        _validate_nonconformity_event_insert(
            None, _Connection(parent, None),
            _event("structured_failure_analysis_reviewed", 13, details),
        )
    with pytest.raises(ValueError, match="supported decision"):
        _validate_nonconformity_event_insert(
            None, _Connection(parent),
            _event("structured_failure_analysis_reviewed", 13, {**details, "decision": "approved"}),
        )
