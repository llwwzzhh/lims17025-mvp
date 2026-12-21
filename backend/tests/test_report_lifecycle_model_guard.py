from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm.attributes import set_committed_value

from app.models.optocoupler import (
    LaboratoryOptocouplerReport,
    _guard_laboratory_opto_report_update,
)


def _report_with_committed_state(status):
    report = LaboratoryOptocouplerReport()
    now = datetime.now(timezone.utc)
    values = {
        "status": status,
        "created_by": 10,
        "created_at": now - timedelta(hours=3),
        "technical_reviewed_by": 11 if status in {"technically_reviewed", "approved"} else None,
        "technical_reviewed_at": now - timedelta(hours=2) if status in {"technically_reviewed", "approved"} else None,
        "approved_by": None,
        "approved_at": None,
    }
    for key, value in values.items():
        set_committed_value(report, key, value)
    return report, now


def test_report_technical_review_model_guard_requires_chronological_aware_time():
    report, now = _report_with_committed_state("technical_review")
    report.status = "technically_reviewed"
    report.technical_reviewed_by = 12
    report.technical_reviewed_at = now - timedelta(hours=1)
    _guard_laboratory_opto_report_update(None, None, report)

    invalid_times = (
        datetime.now(),
        now + timedelta(minutes=1),
        now - timedelta(hours=4),
    )
    for reviewed_at in invalid_times:
        report, _ = _report_with_committed_state("technical_review")
        report.status = "technically_reviewed"
        report.technical_reviewed_by = 12
        report.technical_reviewed_at = reviewed_at
        with pytest.raises(ValueError, match="chronological timezone-aware timestamp"):
            _guard_laboratory_opto_report_update(None, None, report)


def test_report_approval_model_guard_requires_chronological_aware_time():
    report, now = _report_with_committed_state("technically_reviewed")
    report.status = "approved"
    report.approved_by = 13
    report.approved_at = now - timedelta(minutes=30)
    _guard_laboratory_opto_report_update(None, None, report)

    invalid_times = (
        datetime.now(),
        now + timedelta(minutes=1),
        now - timedelta(hours=4),
    )
    for approved_at in invalid_times:
        report, _ = _report_with_committed_state("technically_reviewed")
        report.status = "approved"
        report.approved_by = 13
        report.approved_at = approved_at
        with pytest.raises(ValueError, match="chronological timezone-aware timestamps"):
            _guard_laboratory_opto_report_update(None, None, report)
