"""Regression tests for complete and bounded semiconductor quality registers."""
import asyncio

from sqlalchemy import select

from app.api.semiconductor_quality import (
    _load_complete_ic_quality_rows,
    _load_ic_quality_page,
    router,
)
from app.models.semiconductor_quality import ICFailureAnalysisCase


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class _PagedFakeDB:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    async def scalars(self, query):
        limit = int(query._limit_clause.value) if query._limit_clause is not None else len(self.rows)
        offset = int(query._offset_clause.value) if query._offset_clause is not None else 0
        self.calls.append((limit, offset))
        return _Rows(self.rows[offset:offset + limit])

    async def scalar(self, _query):
        return len(self.rows)


def test_legacy_semiconductor_register_reads_all_rows_in_bounded_batches():
    rows = list(range(1001))
    db = _PagedFakeDB(rows)
    query = select(ICFailureAnalysisCase).order_by(ICFailureAnalysisCase.id.desc())

    loaded = asyncio.run(_load_complete_ic_quality_rows(db, query))

    assert loaded == rows
    assert db.calls == [(500, 0), (500, 500), (500, 1000)]


def test_semiconductor_register_page_returns_total_and_has_more():
    rows = list(range(251))
    db = _PagedFakeDB(rows)
    query = select(ICFailureAnalysisCase).order_by(ICFailureAnalysisCase.id.desc())

    page = asyncio.run(_load_ic_quality_page(db, query, limit=100, offset=100))

    assert page == {
        "items": rows[100:200],
        "total": 251,
        "limit": 100,
        "offset": 100,
        "has_more": True,
    }
    assert db.calls == [(100, 100)]


def test_semiconductor_register_last_page_has_no_more_rows():
    rows = list(range(201))
    db = _PagedFakeDB(rows)
    query = select(ICFailureAnalysisCase).order_by(ICFailureAnalysisCase.id.desc())

    page = asyncio.run(_load_ic_quality_page(db, query, limit=100, offset=200))

    assert page["items"] == rows[200:]
    assert page["total"] == 201
    assert page["has_more"] is False


def test_failure_case_event_history_has_paged_and_legacy_routes():
    paths = {route.path for route in router.routes}
    assert "/api/ic/quality/failure-cases/{case_id}/events" in paths
    assert "/api/ic/quality/failure-cases/{case_id}/events/paged" in paths
