import pytest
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
            return ["plan-a", "plan-b"]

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
    assert result == {
        "items": ["plan-a", "plan-b"],
        "total": 5,
        "limit": 2,
        "offset": 2,
        "has_more": True,
    }
    compiled = [str(statement.compile(compile_kwargs={"literal_binds": True})) for statement in db.statements]
    assert all("sample_retention_plans.status = 'active'" in sql for sql in compiled)
    assert all("retention_until" in sql for sql in compiled)
