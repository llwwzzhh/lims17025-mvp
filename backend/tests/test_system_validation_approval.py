from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException


def _record(**overrides):
    values = {
        "performed_by": 10,
        "approved_by": None,
        "approved_at": None,
        "outcome": "passed",
        "evidence_reference": "VAL-EVIDENCE-2026-001",
        "test_summary": "All defined acceptance criteria passed with recorded evidence.",
        "scope": "Sample receipt, XLSX/CSV import, optocoupler electrical tests and report approval.",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_system_validation_approval_accepts_independent_evidence_backed_pass():
    from app.api.quality import _validate_system_validation_approval

    _validate_system_validation_approval(_record(), actor_id=11)


@pytest.mark.parametrize(
    ("record", "actor_id", "status_code", "message"),
    [
        (_record(), 10, 403, "cannot approve their own"),
        (_record(outcome="planned"), 11, 409, "Only passed"),
        (_record(outcome="failed"), 11, 409, "Only passed"),
        (_record(evidence_reference="  "), 11, 409, "evidence reference"),
        (_record(scope=" "), 11, 409, "scope and execution summary"),
        (_record(test_summary=" "), 11, 409, "scope and execution summary"),
        (_record(approved_by=12, approved_at=datetime.now(timezone.utc)), 11, 409, "already been approved"),
        (_record(approved_by=12), 11, 409, "already been approved"),
    ],
)
def test_system_validation_approval_rejects_invalid_or_nonindependent_records(
    record, actor_id, status_code, message
):
    from app.api.quality import _validate_system_validation_approval

    with pytest.raises(HTTPException) as error:
        _validate_system_validation_approval(record, actor_id=actor_id)
    assert error.value.status_code == status_code
    assert message in error.value.detail


def test_conditional_system_validation_requires_detailed_rationale():
    from app.api.quality import _validate_system_validation_approval

    record = _record(outcome="conditionally_accepted", test_summary="Conditionally accepted.")
    with pytest.raises(HTTPException, match="detailed rationale"):
        _validate_system_validation_approval(record, actor_id=11)

    record.test_summary = (
        "Conditionally accepted for controlled pilot use only; CSV parser boundary "
        "case remains restricted pending corrective action CAPA-2026-014 and retest."
    )
    _validate_system_validation_approval(record, actor_id=11)
