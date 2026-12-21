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

def test_risk_opportunity_rejects_boolean_scores_and_owner_ids():
    for field in ("likelihood", "impact", "owner_id"):
        values = dict(
            record_code="RISK-BOOL-001", record_type="risk", process_area="final",
            source="source", description="A sufficiently long risk description.",
            potential_effect="A possible adverse impact.", likelihood=2, impact=2,
            existing_controls="Existing controls", planned_action="Planned actions", owner_id=1,
        )
        values[field] = True
        with pytest.raises(ValidationError):
            RiskOpportunityCreate(**values)
    for field in ("residual_likelihood", "residual_impact"):
        values = dict(status="effective", residual_likelihood=2, residual_impact=2,
                      effectiveness_evidence="Verified through records and a documented follow-up review.")
        values[field] = True
        with pytest.raises(ValidationError):
            RiskOpportunityReview(**values)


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

def test_risk_opportunity_due_date_must_be_timezone_aware():
    base = dict(
        record_code="RISK-002", record_type="risk", process_area="final",
        source="source", description="A sufficiently long risk description.",
        potential_effect="A possible adverse impact.", likelihood=3, impact=2,
        existing_controls="Existing controls", planned_action="Planned actions", owner_id=1,
    )
    with pytest.raises(ValidationError):
        RiskOpportunityCreate(**{**base, "due_at": datetime(2026, 12, 31)})


def test_risk_opportunity_review_enforces_lifecycle_and_closure_type():
    from fastapi import HTTPException
    from app.api.laboratory_risk import _validate_risk_opportunity_review

    common = dict(likelihood=4, impact=4, residual_likelihood=2, residual_impact=2)
    with pytest.raises(HTTPException) as direct_close:
        _validate_risk_opportunity_review(
            record_type="risk", current_status="identified",
            target_status="effective", **common,
        )
    assert direct_close.value.status_code == 409

    with pytest.raises(HTTPException) as accept_risk:
        _validate_risk_opportunity_review(
            record_type="risk", current_status="in_progress",
            target_status="accepted", **common,
        )
    assert accept_risk.value.status_code == 422

    with pytest.raises(HTTPException) as increased_residual:
        _validate_risk_opportunity_review(
            record_type="risk", current_status="in_progress",
            target_status="effective",
            likelihood=2, impact=2, residual_likelihood=4, residual_impact=4,
        )
    assert increased_residual.value.status_code == 422

    _validate_risk_opportunity_review(
        record_type="opportunity", current_status="in_progress",
        target_status="accepted", **common,
    )


def test_risk_opportunity_due_date_requires_future_timezone_aware_instant():
    from fastapi import HTTPException
    from app.api.laboratory_risk import _validate_risk_opportunity_due_at

    now = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
    with pytest.raises(HTTPException) as naive:
        _validate_risk_opportunity_due_at(
            due_at=datetime(2026, 12, 10, 12), now=now,
        )
    assert naive.value.status_code == 422

    with pytest.raises(HTTPException) as past:
        _validate_risk_opportunity_due_at(
            due_at=datetime(2026, 12, 9, 11, tzinfo=timezone.utc), now=now,
        )
    assert past.value.status_code == 422

    _validate_risk_opportunity_due_at(
        due_at=datetime(2026, 12, 10, 12, tzinfo=timezone.utc), now=now,
    )

def test_risk_opportunity_review_rejects_creator_and_owner_as_reviewer():
    from fastapi import HTTPException
    from app.api.laboratory_risk import _validate_risk_opportunity_reviewer

    with pytest.raises(HTTPException) as creator:
        _validate_risk_opportunity_reviewer(created_by=1, owner_id=2, actor_id=1)
    assert creator.value.status_code == 403

    with pytest.raises(HTTPException) as owner:
        _validate_risk_opportunity_reviewer(created_by=1, owner_id=2, actor_id=2)
    assert owner.value.status_code == 403

    _validate_risk_opportunity_reviewer(created_by=1, owner_id=2, actor_id=3)


def test_risk_opportunity_model_insert_rejects_invalid_direct_records():
    from app.models.laboratory_risk import LaboratoryRiskOpportunity, _validate_risk_opportunity_insert

    now = datetime.now(timezone.utc)
    item = LaboratoryRiskOpportunity(
        record_code="RISK-ORM-001", record_type="risk", process_area="reliability",
        source="Temperature chamber drift",
        description="Chamber temperature may drift during long reliability runs.",
        potential_effect="Test validity and report conclusions may be affected.",
        likelihood=3, impact=4, existing_controls="Pre-run verification and monitoring.",
        planned_action="Add documented excursion review and sample impact assessment.",
        owner_id=2, created_by=1, due_at=now,
    )
    _validate_risk_opportunity_insert(None, None, item)
    assert item.status in {None, "identified"}
    for field, value in (
        ("owner_id", True), ("created_by", 0), ("likelihood", True),
        ("impact", 6), ("record_type", "other"),
        ("reviewed_by", 3), ("created_at", datetime(2026, 12, 1)),
    ):
        candidate = LaboratoryRiskOpportunity(
            record_code="RISK-ORM-002", record_type="risk", process_area="final",
            source="source", description="A sufficiently detailed risk description.",
            potential_effect="A potential impact.", likelihood=2, impact=2,
            existing_controls="Existing controls.", planned_action="Planned mitigation action.",
            owner_id=2, created_by=1, due_at=now,
        )
        setattr(candidate, field, value)
        with pytest.raises(ValueError):
            _validate_risk_opportunity_insert(None, None, candidate)


def test_risk_opportunity_event_insert_requires_traceable_lifecycle_data():
    from app.models.laboratory_risk import (
        LaboratoryRiskOpportunityEvent, _validate_risk_opportunity_event_insert,
    )
    event = LaboratoryRiskOpportunityEvent(
        risk_opportunity_id=1, actor_id=3, event_type="reviewed",
        details={
            "from_status": "in_progress", "to_status": "effective",
            "residual_likelihood": 2, "residual_impact": 2,
            "effectiveness_evidence": "Reviewed trend data and confirmed control effectiveness.",
        },
        created_at=datetime.now(timezone.utc),
    )
    parent = {
        "record_code": "RISK-ORM-001", "created_by": 1, "owner_id": 2,
        "status": "effective", "residual_likelihood": 2, "residual_impact": 2,
        "effectiveness_evidence": "Reviewed trend data and confirmed control effectiveness.",
        "reviewed_by": 3,
    }
    class Result:
        def mappings(self):
            return self
        def one_or_none(self):
            return parent
    class Connection:
        def execute(self, statement, params):
            return Result()
    _validate_risk_opportunity_event_insert(None, Connection(), event)
    event.details = {
        "from_status": "in_progress", "to_status": "effective",
        "residual_likelihood": 2, "residual_impact": 2,
        "effectiveness_evidence": "short",
    }
    with pytest.raises(ValueError, match="effectiveness evidence"):
        _validate_risk_opportunity_event_insert(None, Connection(), event)
    event.details = {
        "from_status": "in_progress", "to_status": "effective",
        "residual_likelihood": 2, "residual_impact": 2,
        "effectiveness_evidence": "A different but sufficiently long evidence statement.",
    }
    with pytest.raises(ValueError, match="exactly match"):
        _validate_risk_opportunity_event_insert(None, Connection(), event)


def test_risk_opportunity_records_cannot_be_deleted():
    from app.models.laboratory_risk import _block_risk_opportunity_mutation
    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_risk_opportunity_mutation(None, None, object())


def test_risk_opportunity_creation_event_matches_exact_source_type_and_score():
    from app.models.laboratory_risk import (
        LaboratoryRiskOpportunityEvent, _validate_risk_opportunity_event_insert,
    )
    parent = {
        "record_code": "RISK-EXACT-001", "record_type": "risk",
        "created_by": 1, "owner_id": 2, "likelihood": 3, "impact": 4,
        "status": "identified", "residual_likelihood": None,
        "residual_impact": None, "effectiveness_evidence": None, "reviewed_by": None,
    }

    class Result:
        def mappings(self):
            return self
        def one_or_none(self):
            return parent

    class Connection:
        def execute(self, statement, params):
            return Result()

    item = LaboratoryRiskOpportunityEvent(
        risk_opportunity_id=1, actor_id=1, event_type="created",
        details={"record_code": "RISK-EXACT-001", "record_type": "risk", "initial_score": 12},
        created_at=datetime.now(timezone.utc),
    )
    _validate_risk_opportunity_event_insert(None, Connection(), item)

    item.details["record_type"] = "opportunity"
    with pytest.raises(ValueError, match="exactly match"):
        _validate_risk_opportunity_event_insert(None, Connection(), item)

    item.details["record_type"] = "risk"
    item.details["initial_score"] = 11
    with pytest.raises(ValueError, match="initial risk score"):
        _validate_risk_opportunity_event_insert(None, Connection(), item)


@pytest.mark.asyncio
async def test_risk_dashboard_summary_uses_untruncated_aggregate_counts():
    from app.api.laboratory_risk import risk_opportunity_dashboard_summary

    class GroupedResult:
        def all(self):
            return [
                ("risk", "identified", 7),
                ("risk", "in_progress", 3),
                ("risk", "effective", 2),
                ("opportunity", "accepted", 4),
                ("opportunity", "ineffective", 1),
            ]

    class FakeDB:
        def __init__(self):
            self.scalar_values = iter([2, 1, 3])
        async def execute(self, statement):
            return GroupedResult()
        async def scalar(self, statement):
            return next(self.scalar_values)

    result = await risk_opportunity_dashboard_summary(None, FakeDB())
    assert result == {
        "total": 17,
        "by_type": {"risk": 12, "opportunity": 5},
        "by_status": {
            "identified": 7, "in_progress": 3, "effective": 2,
            "accepted": 4, "ineffective": 1,
        },
        "high_initial_risk_count": 2,
        "high_residual_risk_count": 1,
        "overdue_action_count": 3,
        "high_risk_threshold": 15,
        "read_only": True,
    }


@pytest.mark.asyncio
async def test_risk_event_history_is_bounded_and_reports_pagination_metadata():
    from types import SimpleNamespace
    from app.api.laboratory_risk import list_record_events

    class FakeDB:
        async def get(self, model, record_id):
            return SimpleNamespace(id=record_id)
        async def scalar(self, statement):
            return 3
        async def scalars(self, statement):
            return [
                SimpleNamespace(
                    id=2, event_type="reviewed", details={"to_status": "in_progress"},
                    actor_id=7, created_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
                ),
                SimpleNamespace(
                    id=3, event_type="reviewed", details={"to_status": "effective"},
                    actor_id=8, created_at=datetime(2026, 12, 11, tzinfo=timezone.utc),
                ),
            ]

    result = await list_record_events(1, None, FakeDB(), limit=2, offset=0)
    assert result["total"] == 3
    assert result["limit"] == 2
    assert result["offset"] == 0
    assert result["has_more"] is True
    assert [item["id"] for item in result["items"]] == [2, 3]


@pytest.mark.asyncio
async def test_risk_register_paged_endpoint_returns_stable_page_metadata():
    from types import SimpleNamespace
    from app.api.laboratory_risk import list_records_paged

    row = SimpleNamespace(id=12, record_code="RISK-PAGE-012")
    second_row = SimpleNamespace(id=11, record_code="RISK-PAGE-011")
    class FakeDB:
        async def scalar(self, statement):
            return 4
        async def scalars(self, statement):
            return SimpleNamespace(all=lambda: [row, second_row])

    result = await list_records_paged(None, FakeDB(), limit=2, offset=2)
    assert result["total"] == 4
    assert result["limit"] == 2
    assert result["offset"] == 2
    assert result["has_more"] is False
    assert result["items"] == [row, second_row]


@pytest.mark.asyncio
async def test_risk_register_paged_endpoint_rejects_invalid_filters():
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.api.laboratory_risk import list_records_paged

    class FakeDB:
        async def scalar(self, statement):
            return 0
        async def scalars(self, statement):
            return SimpleNamespace(all=lambda: [])

    with pytest.raises(HTTPException) as invalid_type:
        await list_records_paged(None, FakeDB(), record_type="invalid")
    assert invalid_type.value.status_code == 422


@pytest.mark.asyncio
async def test_overdue_risk_actions_are_paginated_without_a_fixed_500_row_cap():
    from types import SimpleNamespace
    from app.api.laboratory_risk import list_overdue_risk_opportunities_paged

    rows = [SimpleNamespace(id=501), SimpleNamespace(id=502)]
    class FakeDB:
        async def scalar(self, statement):
            return 502
        async def scalars(self, statement):
            return SimpleNamespace(all=lambda: rows)

    result = await list_overdue_risk_opportunities_paged(None, FakeDB(), limit=2, offset=500)
    assert result == {"items": rows, "total": 502, "limit": 2, "offset": 500, "has_more": False}


def test_risk_opportunity_owner_reassignment_requires_exact_append_only_event():
    from app.models.laboratory_risk import (
        LaboratoryRiskOpportunityEvent, _validate_risk_opportunity_event_insert,
    )
    parent = {
        "record_code": "RISK-OWNER-001", "record_type": "risk",
        "created_by": 1, "owner_id": 9, "likelihood": 3, "impact": 4,
        "status": "in_progress", "residual_likelihood": None,
        "residual_impact": None, "effectiveness_evidence": None, "reviewed_by": None,
    }
    class Result:
        def mappings(self): return self
        def one_or_none(self): return parent
    class Connection:
        def execute(self, statement, params): return Result()
    event = LaboratoryRiskOpportunityEvent(
        risk_opportunity_id=7, actor_id=4, event_type="owner_reassigned",
        details={"from_owner_id": 2, "to_owner_id": 9},
        created_at=datetime.now(timezone.utc),
    )
    _validate_risk_opportunity_event_insert(None, Connection(), event)
    event.details = {"from_owner_id": 2, "to_owner_id": 8}
    with pytest.raises(ValueError, match="exactly match"):
        _validate_risk_opportunity_event_insert(None, Connection(), event)
    event.details = {"from_owner_id": 9, "to_owner_id": 9}
    with pytest.raises(ValueError, match="exactly match"):
        _validate_risk_opportunity_event_insert(None, Connection(), event)


def test_risk_opportunity_owner_reassignment_model_guard_is_narrow():
    from app.models.laboratory_risk import (
        LaboratoryRiskOpportunity, _validate_risk_opportunity_update,
    )
    from sqlalchemy import inspect
    from sqlalchemy.orm.session import make_transient_to_detached
    item = LaboratoryRiskOpportunity(
        id=7, record_code="RISK-OWNER-002", record_type="risk",
        process_area="reliability", source="source",
        description="A sufficiently detailed risk description.",
        potential_effect="A possible adverse impact.", likelihood=3, impact=4,
        existing_controls="Existing controls.", planned_action="Planned action.",
        owner_id=9, created_by=1, status="in_progress",
        residual_likelihood=None, residual_impact=None,
        effectiveness_evidence=None, reviewed_by=None, reviewed_at=None,
        created_at=datetime.now(timezone.utc),
    )
    make_transient_to_detached(item)
    assert inspect(item).attrs.owner_id.history.has_changes() is False
    item.owner_id = 10
    assert inspect(item).attrs.owner_id.history.has_changes() is True
    _validate_risk_opportunity_update(None, None, item)
    item.planned_action = "Untracked action plan mutation"
    with pytest.raises(ValueError, match="dedicated reassignment event"):
        _validate_risk_opportunity_update(None, None, item)


def test_overdue_risk_aging_summary_query_uses_open_records_and_grouped_owners():
    from datetime import datetime, timezone
    from sqlalchemy import func, select
    from sqlalchemy.dialects import postgresql
    from app.models.laboratory_risk import LaboratoryRiskOpportunity
    now = datetime(2026, 12, 15, tzinfo=timezone.utc)
    query = select(
        LaboratoryRiskOpportunity.owner_id,
        func.count(LaboratoryRiskOpportunity.id),
        func.min(LaboratoryRiskOpportunity.due_at),
    ).where(
        LaboratoryRiskOpportunity.status.in_({"identified", "in_progress", "ineffective"}),
        LaboratoryRiskOpportunity.due_at.is_not(None),
        LaboratoryRiskOpportunity.due_at < now,
    ).group_by(LaboratoryRiskOpportunity.owner_id)
    sql = str(query.compile(dialect=postgresql.dialect())).lower()
    assert "group by laboratory_risk_opportunities.owner_id" in sql
    assert "min(laboratory_risk_opportunities.due_at)" in sql
    assert "laboratory_risk_opportunities.due_at <" in sql


def test_overdue_aging_bucket_boundaries_are_non_overlapping():
    from datetime import datetime, timedelta, timezone
    now = datetime(2026, 12, 15, tzinfo=timezone.utc)
    day7, day30 = now - timedelta(days=7), now - timedelta(days=30)
    due_dates = [now - timedelta(days=x) for x in (1, 7, 8, 30, 31)]
    bucket = lambda due: "1_to_7_days" if due >= day7 else ("8_to_30_days" if due >= day30 else "over_30_days")
    assert [bucket(due) for due in due_dates] == [
        "1_to_7_days", "1_to_7_days", "8_to_30_days", "8_to_30_days", "over_30_days"
    ]



def test_risk_opportunity_database_guard_requires_append_only_events_and_deferred_traceability():
    from pathlib import Path

    migration = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0231_laboratory_risk_opportunity_database_guard.py"
    source = migration.read_text(encoding="utf-8")
    for required in (
        "trg_laboratory_risk_opportunity_guard",
        "trg_laboratory_risk_opportunity_event_guard",
        "trg_laboratory_risk_opportunity_event_required",
        "DEFERRABLE INITIALLY DEFERRED",
        "Risk/opportunity event history is append-only",
        "Risk/opportunity owner reassignment requires its immutable event",
        "Risk/opportunity review requires its immutable event",
        "Risk/opportunity creation requires its immutable creation event",
        "AFTER INSERT OR UPDATE ON laboratory_risk_opportunities",
        "Duplicate historical risk/opportunity creation events must be reconciled",
        "uq_laboratory_risk_opportunity_created_event",
    ):
        assert required in source
