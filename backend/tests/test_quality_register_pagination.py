"""Regression tests for complete and paged core quality registers."""
import asyncio

from sqlalchemy import select

from app.api.quality import _load_complete_quality_rows, _load_quality_page
from app.models.quality import Nonconformity


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class _QualityFakeDB:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    async def scalars(self, query):
        limit_clause = query._limit_clause
        offset_clause = query._offset_clause
        limit = int(limit_clause.value) if limit_clause is not None else len(self.rows)
        offset = int(offset_clause.value) if offset_clause is not None else 0
        self.calls.append((limit, offset))
        return _Rows(self.rows[offset:offset + limit])

    async def scalar(self, _query):
        return len(self.rows)


def test_legacy_quality_register_reads_all_rows_in_bounded_batches():
    rows = list(range(1001))
    db = _QualityFakeDB(rows)
    query = select(Nonconformity).order_by(Nonconformity.id.desc())

    loaded = asyncio.run(_load_complete_quality_rows(db, query))

    assert loaded == rows
    assert db.calls == [(500, 0), (500, 500), (500, 1000)]


def test_quality_register_page_reports_total_and_has_more():
    rows = list(range(251))
    db = _QualityFakeDB(rows)
    query = select(Nonconformity).order_by(Nonconformity.id.desc())

    page = asyncio.run(_load_quality_page(db, query, limit=100, offset=100))

    assert page == {
        "items": rows[100:200],
        "total": 251,
        "limit": 100,
        "offset": 100,
        "has_more": True,
    }
    assert db.calls == [(100, 100)]


def test_quality_register_final_page_has_no_more_rows():
    rows = list(range(201))
    db = _QualityFakeDB(rows)
    query = select(Nonconformity).order_by(Nonconformity.id.desc())

    page = asyncio.run(_load_quality_page(db, query, limit=100, offset=200))

    assert page["items"] == rows[200:]
    assert page["total"] == 201
    assert page["has_more"] is False


def test_nonconformity_event_history_has_paged_and_legacy_routes():
    from app.api.quality import router

    paths = {route.path for route in router.routes}
    assert "/api/nonconformities/{nc_id}/events" in paths
    assert "/api/nonconformities/{nc_id}/events/paged" in paths
    assert "/api/nonconformities/{nc_id}/evidence/paged" in paths
