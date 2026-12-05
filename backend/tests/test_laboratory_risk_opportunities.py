from datetime import datetime, timezone
import pytest
from pydantic import ValidationError
from app.schemas_laboratory_risk import RiskOpportunityCreate, RiskOpportunityReview

def test_risk_opportunity_create_accepts_semiconductor_lab_process():
    payload = RiskOpportunityCreate(
        record_code="RISK-OPTO-001", record_type="risk", process_area="reliability",
        source="Temperature chamber drift", description="Chamber temperature may drift during long reliability runs.",
        potential_effect="Test validity and report conclusions may be affected.",
        likelihood=3, impact=4, existing_controls="Pre-run verification and periodic monitoring.",
        planned_action="Add documented excursion review and sample impact assessment.",
        owner_id=2, due_at=datetime(2026, 12, 31, tzinfo=timezone.utc),
    )
    assert payload.likelihood * payload.impact == 12
    assert payload.record_type == "risk"

def test_risk_opportunity_rejects_out_of_range_scores():
    with pytest.raises(ValidationError):
        RiskOpportunityCreate(
            record_code="RISK-001", record_type="risk", process_area="final",
            source="source", description="A sufficiently long risk description.",
            potential_effect="A possible adverse impact.", likelihood=6, impact=2,
            existing_controls="Existing controls", planned_action="Planned actions", owner_id=1,
        )

def test_risk_review_requires_bounded_residual_score_and_evidence():
    review = RiskOpportunityReview(status="effective", residual_likelihood=2, residual_impact=2,
        effectiveness_evidence="Verified through records and a documented follow-up review.")
    assert review.residual_likelihood * review.residual_impact == 4
    with pytest.raises(ValidationError):
        RiskOpportunityReview(status="effective", residual_likelihood=0, residual_impact=2,
            effectiveness_evidence="Evidence text long enough.")


def test_risk_opportunity_event_is_append_only():
    from app.models.laboratory_risk import (
        LaboratoryRiskOpportunityEvent,
        _block_risk_opportunity_event_delete,
        _block_risk_opportunity_event_mutation,
    )
    event = LaboratoryRiskOpportunityEvent()
    with pytest.raises(ValueError, match="append-only"):
        _block_risk_opportunity_event_mutation(None, None, event)
    with pytest.raises(ValueError, match="append-only"):
        _block_risk_opportunity_event_delete(None, None, event)


def test_overdue_risk_opportunity_query_excludes_closed_records_and_orders_by_due_date():
    from datetime import datetime, timezone
    from sqlalchemy.dialects import postgresql
    from app.api.laboratory_risk import _overdue_risk_opportunities_query

    sql = str(_overdue_risk_opportunities_query(
        datetime(2026, 12, 3, tzinfo=timezone.utc)
    ).compile(dialect=postgresql.dialect())).lower()
    assert "laboratory_risk_opportunities.status in" in sql
    assert "laboratory_risk_opportunities.due_at is not null" in sql
    assert "laboratory_risk_opportunities.due_at <" in sql
    assert "order by laboratory_risk_opportunities.due_at asc" in sql


def test_risk_opportunity_rejects_whitespace_only_required_fields_and_nonpositive_owner():
    base = dict(
        record_code="RISK-001", record_type="risk", process_area="final",
        source="source", description="A sufficiently long risk description.",
        potential_effect="A possible adverse impact.", likelihood=3, impact=2,
        existing_controls="Existing controls", planned_action="Planned actions", owner_id=1,
    )
    with pytest.raises(ValidationError):
        RiskOpportunityCreate(**{**base, "description": "          "})
    with pytest.raises(ValidationError):
        RiskOpportunityCreate(**{**base, "owner_id": 0})


def test_risk_review_rejects_whitespace_only_effectiveness_evidence():
    with pytest.raises(ValidationError):
        RiskOpportunityReview(
            status="effective", residual_likelihood=1, residual_impact=1,
            effectiveness_evidence="          ",
        )
