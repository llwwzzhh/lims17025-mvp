import pytest
from datetime import datetime, timezone
from types import SimpleNamespace
from fastapi import HTTPException

from app.api.core import list_sample_retention_due_paged, router


def test_sample_retention_due_exposes_legacy_and_paged_routes():
    paths = {route.path for route in router.routes}
    assert "/api/sample-retention-due" in paths
    assert "/api/sample-retention-due/paged" in paths


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kwargs",
    [
        {"within_days": -1, "limit": 100, "offset": 0},
        {"within_days": 366, "limit": 100, "offset": 0},
        {"within_days": 30, "limit": 0, "offset": 0},
        {"within_days": 30, "limit": 501, "offset": 0},
        {"within_days": 30, "limit": 100, "offset": -1},
    ],
)
async def test_sample_retention_due_paging_rejects_invalid_bounds(kwargs):
    with pytest.raises(HTTPException) as exc:
        await list_sample_retention_due_paged(None, None, **kwargs)
    assert exc.value.status_code == 422


@pytest.mark.asyncio
async def test_sample_retention_due_page_returns_count_and_stable_page_metadata():
    class Rows:
        def all(self):
            return [
                SimpleNamespace(
                    id=1, sample_id=10, aliquot_id=None, revision=1,
                    retention_until=datetime(2026, 12, 20, tzinfo=timezone.utc),
                    storage_location="Controlled cabinet", storage_conditions="ESD protected",
                    responsible_user_id=2, change_reason="Approved retention",
                    status="active", created_by=1, created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
                    approved_by=3, approved_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
                    release_requested_by=None, release_requested_at=None,
                    release_request_reason=None, release_request_evidence=None,
                    released_by=None, released_at=None, release_approval_evidence=None,
                ),
                SimpleNamespace(
                    id=2, sample_id=11, aliquot_id=4, revision=1,
                    retention_until=datetime(2026, 12, 22, tzinfo=timezone.utc),
                    storage_location="Controlled cabinet", storage_conditions="ESD protected",
                    responsible_user_id=2, change_reason="Approved retention",
                    status="active", created_by=1, created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
                    approved_by=3, approved_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
                    release_requested_by=None, release_requested_at=None,
                    release_request_reason=None, release_request_evidence=None,
                    released_by=None, released_at=None, release_approval_evidence=None,
                ),
            ]

    class Database:
        statements = []

        async def scalar(self, statement):
            self.statements.append(statement)
            return 5

        async def scalars(self, statement):
            self.statements.append(statement)
            return Rows()

    db = Database()
    result = await list_sample_retention_due_paged(None, db, within_days=30, limit=2, offset=2)
    assert [item.id for item in result["items"]] == [1, 2]
    assert [item.deadline_state for item in result["items"]] == ["overdue", "not_due"]
    assert result["total"] == 5
    assert result["limit"] == 2
    assert result["offset"] == 2
    assert result["has_more"] is True
    compiled = [str(statement.compile(compile_kwargs={"literal_binds": True})) for statement in db.statements]
    assert all("sample_retention_plans.status = 'active'" in sql for sql in compiled)
    assert all("retention_until" in sql for sql in compiled)
