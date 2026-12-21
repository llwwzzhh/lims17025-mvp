from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.laboratory_opto_reports import get_report_lineage_integrity, router


def row(report_id, code, version, status, parent_id=None):
    return SimpleNamespace(
        id=report_id, report_code=code, version=version, status=status,
        supersedes_report_id=parent_id,
        created_at=datetime(2026, 12, 17, tzinfo=timezone.utc),
    )


class Rows:
    def __init__(self, items):
        self.items = items

    def all(self):
        return self.items


class Database:
    def __init__(self, report, query_rows):
        self.report = report
        self.query_rows = list(query_rows)
        self.query_count = 0

    async def get(self, model, identifier):
        return self.report if self.report and self.report.id == identifier else None

    async def scalars(self, statement):
        result = self.query_rows[self.query_count]
        self.query_count += 1
        return Rows(result)


def test_report_lineage_integrity_endpoint_is_registered():
    assert "/api/laboratory/optocoupler-tests/reports/{report_id}/lineage-integrity" in {
        route.path for route in router.routes
    }


@pytest.mark.asyncio
async def test_report_lineage_integrity_endpoint_returns_consistent_series():
    first = row(1, "R-001", 1, "superseded")
    second = row(2, "R-001", 2, "issued", 1)
    db = Database(second, [[first, second]])
    result = await get_report_lineage_integrity(2, None, db)
    assert result["integrity_status"] == "consistent"
    assert result["warnings"] == []
    assert [item["report_id"] for item in result["reports"]] == [1, 2]


@pytest.mark.asyncio
async def test_report_lineage_integrity_endpoint_resolves_cross_series_predecessors():
    current = row(2, "R-001", 2, "issued", 99)
    predecessor = row(99, "R-OTHER", 1, "superseded")
    db = Database(current, [[current], [predecessor]])
    result = await get_report_lineage_integrity(2, None, db)
    assert "cross_series_predecessor" in {item["code"] for item in result["warnings"]}


@pytest.mark.asyncio
async def test_report_lineage_integrity_endpoint_reports_missing_predecessor():
    current = row(2, "R-001", 2, "issued", 99)
    db = Database(current, [[current], []])
    result = await get_report_lineage_integrity(2, None, db)
    assert "missing_predecessor" in {item["code"] for item in result["warnings"]}


@pytest.mark.asyncio
async def test_report_lineage_integrity_endpoint_returns_404_for_unknown_report():
    db = Database(None, [])
    with pytest.raises(HTTPException) as exc:
        await get_report_lineage_integrity(999, None, db)
    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_report_lineage_integrity_endpoint_walks_multiple_predecessor_generations():
    current = row(2, "R-001", 3, "issued", 99)
    predecessor = row(99, "R-LEGACY", 2, "superseded", 98)
    root = row(98, "R-OLDER", 1, "superseded")
    db = Database(current, [[current], [predecessor], [root]])

    result = await get_report_lineage_integrity(2, None, db)

    codes = {item["code"] for item in result["warnings"]}
    assert "cross_series_predecessor" in codes
    assert [item["report_id"] for item in result["reports"]] == [98, 99, 2]
    assert db.query_count == 3


@pytest.mark.asyncio
async def test_report_lineage_integrity_endpoint_detects_cycle_across_legacy_predecessors():
    current = row(2, "R-001", 2, "issued", 99)
    predecessor = row(99, "R-LEGACY", 1, "superseded", 2)
    db = Database(current, [[current], [predecessor]])

    result = await get_report_lineage_integrity(2, None, db)

    codes = {item["code"] for item in result["warnings"]}
    assert "cross_series_predecessor" in codes
    assert "replacement_cycle" in codes
    assert result["integrity_status"] == "attention_required"
    assert db.query_count == 2
