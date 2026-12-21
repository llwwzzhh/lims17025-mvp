import asyncio
from types import SimpleNamespace

from app.api.quality import audit_raw_data_integrity, _raw_values_sha256


class _ScalarResult:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class _FakeSession:
    def __init__(self, rows):
        self.rows = rows
        self.statement = None

    async def scalars(self, statement):
        self.statement = statement
        return _ScalarResult(self.rows)


def _record(record_id, values, digest=None):
    return SimpleNamespace(id=record_id, values=values, values_sha256=digest)


def test_integrity_audit_only_returns_cursor_when_lookahead_exists():
    rows = [
        _record(3, {"voltage": 1.1}, _raw_values_sha256({"voltage": 1.1})),
        _record(7, {"voltage": 1.2}, "0" * 64),
        _record(9, {"voltage": 1.3}),
    ]
    db = _FakeSession(rows)

    result = asyncio.run(audit_raw_data_integrity(None, db, after_id=2, limit=2))

    assert result["scanned"] == 2
    assert result["counts"] == {"verified": 1, "mismatch": 1, "legacy_unsealed": 0}
    assert [item["record_id"] for item in result["results"]] == [3, 7]
    assert result["next_after_id"] == 7
    assert "LIMIT" in str(db.statement).upper()


def test_integrity_audit_does_not_advertise_cursor_for_exact_final_page():
    db = _FakeSession([_record(4, {"voltage": 1.0})])

    result = asyncio.run(audit_raw_data_integrity(None, db, after_id=0, limit=2))

    assert result["scanned"] == 1
    assert result["next_after_id"] is None
    assert result["counts"]["legacy_unsealed"] == 1


def test_integrity_audit_empty_page_has_zero_counts_and_no_cursor():
    db = _FakeSession([])

    result = asyncio.run(audit_raw_data_integrity(None, db, after_id=100, limit=10))

    assert result == {
        "scanned": 0,
        "counts": {"verified": 0, "mismatch": 0, "legacy_unsealed": 0},
        "results": [],
        "next_after_id": None,
    }
