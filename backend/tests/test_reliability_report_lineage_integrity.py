import hashlib
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.laboratory_reliability import (
    _reliability_report_lineage_integrity,
    get_reliability_report_lineage_integrity,
    router,
)


def report(report_id, code, version, study_id, status, parent_id=None, content=None, digest=None):
    payload = content or {"report_id": report_id, "evidence": ["synthetic"]}
    canonical = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return SimpleNamespace(
        id=report_id,
        report_code=code,
        version=version,
        study_id=study_id,
        status=status,
        supersedes_report_id=parent_id,
        content=payload,
        snapshot_sha256=digest or hashlib.sha256(canonical).hexdigest(),
        created_at=datetime(2026, 12, 21, tzinfo=timezone.utc),
    )


class Rows:
    def __init__(self, items):
        self.items = items

    def all(self):
        return self.items


class Database:
    def __init__(self, selected, query_rows):
        self.selected = selected
        self.query_rows = list(query_rows)
        self.query_count = 0

    async def get(self, model, identifier):
        return self.selected if self.selected and self.selected.id == identifier else None

    async def scalars(self, statement):
        result = self.query_rows[self.query_count]
        self.query_count += 1
        return Rows(result)


def test_reliability_report_lineage_endpoint_is_registered():
    assert "/api/laboratory/reliability/reports/{report_id}/lineage-integrity" in {
        route.path for route in router.routes
    }


def test_reliability_report_lineage_accepts_a_valid_immutable_replacement_chain():
    first = report(1, "REL-001", 1, 10, "superseded")
    second = report(2, "REL-001", 2, 10, "approved", 1)
    result = _reliability_report_lineage_integrity([first, second])

    assert result["integrity_status"] == "consistent"
    assert result["warnings"] == []
    assert [item["report_id"] for item in result["reports"]] == [1, 2]


def test_reliability_report_lineage_detects_cross_study_and_legacy_cycle():
    current = report(2, "REL-001", 2, 10, "approved", 99)
    predecessor = report(99, "REL-LEGACY", 1, 11, "superseded", 2)
    db = Database(current, [[current], [predecessor]])

    result = __import__("asyncio").run(
        get_reliability_report_lineage_integrity(2, None, db)
    )

    codes = {item["code"] for item in result["warnings"]}
    assert {"cross_series_predecessor", "cross_study_predecessor", "replacement_cycle"} <= codes
    assert result["integrity_status"] == "attention_required"
    assert db.query_count == 2


def test_reliability_report_lineage_detects_missing_predecessor_and_snapshot_tampering():
    current = report(2, "REL-001", 2, 10, "approved", 404, digest="0" * 64)
    db = Database(current, [[current], []])

    result = __import__("asyncio").run(
        get_reliability_report_lineage_integrity(2, None, db)
    )

    codes = {item["code"] for item in result["warnings"]}
    assert {"missing_predecessor", "snapshot_digest_mismatch"} <= codes
    assert result["integrity_status"] == "attention_required"


@pytest.mark.asyncio
async def test_reliability_report_lineage_endpoint_returns_404_for_unknown_report():
    db = Database(None, [])
    with pytest.raises(HTTPException) as exc:
        await get_reliability_report_lineage_integrity(999, None, db)
    assert exc.value.status_code == 404
