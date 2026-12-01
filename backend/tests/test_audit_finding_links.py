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
