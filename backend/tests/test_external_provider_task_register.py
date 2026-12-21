from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.laboratory_external_providers import (
    list_external_provider_tasks_paged,
    router,
)


class Rows:
    def __init__(self, items):
        self.items = items

    def all(self):
        return self.items


class Database:
    def __init__(self, provider, tasks):
        self.provider = provider
        self.tasks = tasks
        self.statements = []

    async def get(self, model, identifier):
        return self.provider if self.provider and self.provider.id == identifier else None

    async def scalar(self, statement):
        self.statements.append(statement)
        return 3

    async def scalars(self, statement):
        self.statements.append(statement)
        return Rows(self.tasks)


def test_external_provider_task_register_route_is_registered():
    assert "/api/laboratory/external-providers/{provider_id}/tasks/paged" in {
        route.path for route in router.routes
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kwargs",
    [
        {"limit": 0, "offset": 0},
        {"limit": 501, "offset": 0},
        {"limit": 100, "offset": -1},
    ],
)
async def test_external_provider_task_register_rejects_invalid_page_bounds(kwargs):
    with pytest.raises(HTTPException) as exc:
        await list_external_provider_tasks_paged(7, None, None, **kwargs)
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_external_provider_task_register_returns_only_selected_provider_page():
    provider = SimpleNamespace(id=7)
    task = SimpleNamespace(
        id=41, task_code="OUT-041", sample_id=12, template_id=5,
        external_provider_id=7, external_due_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
        status="awaiting_external_report", assigned_to=None,
        created_at=datetime(2026, 12, 20, tzinfo=timezone.utc),
    )
    db = Database(provider, [task])

    result = await list_external_provider_tasks_paged(7, None, db, limit=1, offset=2)

    assert result["total"] == 3
    assert result["limit"] == 1
    assert result["offset"] == 2
    assert result["has_more"] is False
    assert result["items"][0]["task_code"] == "OUT-041"
    sql = " ".join(str(statement.compile(compile_kwargs={"literal_binds": True})) for statement in db.statements)
    assert "test_tasks.external_provider_id = 7" in sql


@pytest.mark.asyncio
async def test_external_provider_task_register_returns_404_for_unknown_provider():
    db = Database(None, [])
    with pytest.raises(HTTPException) as exc:
        await list_external_provider_tasks_paged(999, None, db)
    assert exc.value.status_code == 404
