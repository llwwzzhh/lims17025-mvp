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


def test_system_validation_orm_guard_requires_independent_aware_one_time_approval():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.quality import (
        SystemValidationRecord,
        _guard_system_validation_approval,
        _block_system_validation_delete,
    )

    def approved_record(*, approver_id, approved_at, outcome="passed"):
        item = SystemValidationRecord(
            id=71, validation_code="SYS-VAL-071", system_version="1.0",
            scope="LIMS sample receipt and optocoupler test workflow.",
            test_summary="All defined acceptance criteria passed with recorded evidence.",
            outcome=outcome, evidence_reference="VAL-EVIDENCE-071",
            performed_by=10, approved_by=None, approved_at=None,
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        item.approved_by = approver_id
        item.approved_at = approved_at
        return item

    _guard_system_validation_approval(
        None, None,
        approved_record(
            approver_id=11,
            approved_at=datetime(2026, 12, 10, 10, tzinfo=timezone.utc),
        ),
    )
    for approver_id, approved_at in (
        (10, datetime(2026, 12, 10, 10, tzinfo=timezone.utc)),
        (True, datetime(2026, 12, 10, 10, tzinfo=timezone.utc)),
        (11, datetime(2026, 12, 10, 10)),
    ):
        with pytest.raises(ValueError, match="independent approver|timezone-aware"):
            _guard_system_validation_approval(
                None, None,
                approved_record(approver_id=approver_id, approved_at=approved_at),
            )

    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_system_validation_delete(None, None, SystemValidationRecord())


def test_system_validation_orm_guard_rejects_approval_without_evidence_or_valid_outcome():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.quality import SystemValidationRecord, _guard_system_validation_approval

    for outcome, evidence in (("planned", "VAL-071"), ("failed", "VAL-071"), ("passed", " ")):
        item = SystemValidationRecord(
            id=72, validation_code="SYS-VAL-072", system_version="1.0",
            scope="LIMS workflow validation scope.",
            test_summary="All acceptance criteria and evidence are documented.",
            outcome=outcome, evidence_reference=evidence,
            performed_by=10, approved_by=None, approved_at=None,
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        item.approved_by = 11
        item.approved_at = datetime(2026, 12, 10, 10, tzinfo=timezone.utc)
        with pytest.raises(ValueError, match="Only passed|traceable evidence"):
            _guard_system_validation_approval(None, None, item)
