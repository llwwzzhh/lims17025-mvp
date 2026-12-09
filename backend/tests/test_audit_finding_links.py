import pytest
from pydantic import ValidationError
from app.schemas_audit_finding_links import AuditFindingConvert

def test_audit_finding_conversion_requires_owner_due_date_and_risk():
    payload=AuditFindingConvert(nc_code="NC-IA-001",owner_id=2,due_at="2026-12-20T12:00:00Z",risk_level="high",risk_assessment="Potential impact on test result validity and method execution.",immediate_action="Quarantine affected records and review impacted optocoupler tests.")
    assert payload.risk_level=="high"
    with pytest.raises(ValidationError):
        AuditFindingConvert(nc_code="NC-IA-002",owner_id=2,due_at="2026-12-20T12:00:00Z",risk_level="urgent",risk_assessment="Potential impact on test result validity and method execution.",immediate_action="Quarantine affected records and review impacted optocoupler tests.")
    with pytest.raises(ValidationError):
        AuditFindingConvert(nc_code="NC-IA-003",owner_id=2,due_at="2026-12-20T12:00:00Z",risk_level="high",risk_assessment="short",immediate_action="short")


def test_audit_finding_conversion_serializes_on_internal_audit_row():
    from sqlalchemy.dialects import postgresql
    from app.api.audit_finding_links import _locked_internal_audit_query

    sql=str(_locked_internal_audit_query(3).compile(dialect=postgresql.dialect())).lower()
    assert "for update" in sql
    assert "internal_audits.id" in sql


def test_audit_finding_link_has_unique_audit_finding_and_nc_relationships():
    from app.models.audit_finding_links import AuditFindingNonconformityLink

    constraints={
        tuple(constraint.columns.keys())
        for constraint in AuditFindingNonconformityLink.__table__.constraints
        if constraint.__class__.__name__=="UniqueConstraint"
    }
    assert ("audit_id","finding_code") in constraints
    assert ("nonconformity_id",) in constraints


def test_audit_finding_conversion_rejects_whitespace_only_required_text():
    with pytest.raises(ValidationError):
        AuditFindingConvert(
            nc_code="   ",
            owner_id=2,
            due_at="2026-12-20T12:00:00Z",
            risk_level="high",
            risk_assessment="Potential impact on test result validity and method execution.",
            immediate_action="Quarantine affected records and review impacted optocoupler tests.",
        )
    with pytest.raises(ValidationError):
        AuditFindingConvert(
            nc_code="NC-IA-004",
            owner_id=2,
            due_at="2026-12-20T12:00:00Z",
            risk_level="high",
            risk_assessment="   ",
            immediate_action="Quarantine affected records and review impacted optocoupler tests.",
        )


def test_audit_finding_nc_due_date_must_be_in_future():
    from datetime import datetime, timedelta, timezone
    from fastapi import HTTPException
    from app.api.audit_finding_links import _validate_audit_finding_due_at

    now = datetime(2026, 12, 4, 12, tzinfo=timezone.utc)
    _validate_audit_finding_due_at(now + timedelta(seconds=1), now=now)
    for due_at in (now, now - timedelta(seconds=1), now.replace(tzinfo=None)):
        with pytest.raises(HTTPException) as exc:
            _validate_audit_finding_due_at(due_at, now=now)
        assert exc.value.status_code == 422

    class InvalidTimezone(datetime.tzinfo):
        def utcoffset(self, dt):
            return None

    invalid_timezone_due = now.replace(tzinfo=InvalidTimezone())
    with pytest.raises(HTTPException) as exc:
        _validate_audit_finding_due_at(invalid_timezone_due, now=now)
    assert exc.value.status_code == 422
