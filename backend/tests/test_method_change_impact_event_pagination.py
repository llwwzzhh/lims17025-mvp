from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.method_change_impacts import list_change_impact_events_paged, router


class Rows:
    def __init__(self, items):
        self.items = items

    def all(self):
        return self.items


class Database:
    def __init__(self, assessment, events):
        self.assessment = assessment
        self.events = events
        self.statements = []

    async def get(self, model, identifier):
        return self.assessment if self.assessment and self.assessment.id == identifier else None

    async def scalar(self, statement):
        self.statements.append(statement)
        return 4

    async def scalars(self, statement):
        self.statements.append(statement)
        return Rows(self.events)


def test_method_change_impact_event_paged_route_is_registered():
    assert "/api/method-change-impacts/{assessment_id}/events/paged" in {
        route.path for route in router.routes
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("limit,offset", [(0, 0), (501, 0), (100, -1)])
async def test_method_change_impact_event_paging_rejects_invalid_bounds(limit, offset):
    with pytest.raises(HTTPException) as exc:
        await list_change_impact_events_paged(7, None, None, limit=limit, offset=offset)
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_method_change_impact_event_page_returns_stable_audit_timeline():
    assessment = SimpleNamespace(id=7)
    events = [
        SimpleNamespace(
            id=31, event_type="impact_assessment_reviewed",
            details={"disposition": "revalidation_required"}, actor_id=9,
            created_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=32, event_type="impact_assessment_applied",
            details={"applied": True}, actor_id=10,
            created_at=datetime(2026, 12, 21, 1, tzinfo=timezone.utc),
        ),
    ]
    db = Database(assessment, events)

    result = await list_change_impact_events_paged(7, None, db, limit=2, offset=2)

    assert result["total"] == 4
    assert result["limit"] == 2
    assert result["offset"] == 2
    assert result["has_more"] is False
    assert result["items"][0]["event_type"] == "impact_assessment_reviewed"
    sql = " ".join(str(statement.compile(compile_kwargs={"literal_binds": True})) for statement in db.statements)
    assert "method_change_impact_events.assessment_id = 7" in sql
    assert "ORDER BY method_change_impact_events.created_at, method_change_impact_events.id" in sql


@pytest.mark.asyncio
async def test_method_change_impact_event_paging_returns_404_for_unknown_assessment():
    db = Database(None, [])
    with pytest.raises(HTTPException) as exc:
        await list_change_impact_events_paged(999, None, db)
    assert exc.value.status_code == 404
