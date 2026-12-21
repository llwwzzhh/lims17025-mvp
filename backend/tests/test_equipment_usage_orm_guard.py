import pytest
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace

from app.models.core import _validate_equipment_usage_closure, _validate_equipment_usage_insert


class Result:
    def __init__(self, row): self.row = row
    def mappings(self): return self
    def first(self): return self.row


class Connection:
    def __init__(self, rows): self.rows = list(rows)
    def execute(self, *args, **kwargs): return Result(self.rows.pop(0))


def base_usage(**changes):
    data = dict(
        equipment_id=4, task_id=9, operator_user_id=12,
        started_at=datetime.now(timezone.utc), ended_at=None,
        end_status=None, purpose="Laboratory optocoupler electrical testing.",
        created_at=datetime.now(timezone.utc),
    )
    data.update(changes)
    return SimpleNamespace(**data)


def valid_rows():
    return [
        {"equipment_id": 4, "assigned_to": 12, "status": "in_progress"},
        {"status": "in_use"},
        None,
    ]


def test_equipment_usage_orm_insert_matches_task_operator_and_exclusive_equipment():
    item = base_usage()
    _validate_equipment_usage_insert(None, Connection(valid_rows()), item)
    assert item.purpose.startswith("Laboratory")

    with pytest.raises(ValueError, match="assigned technician"):
        _validate_equipment_usage_insert(
            None, Connection([
                {"equipment_id": 4, "assigned_to": 13, "status": "in_progress"},
            ]), base_usage()
        )


def test_equipment_usage_orm_insert_rejects_unavailable_or_already_used_equipment():
    with pytest.raises(ValueError, match="available for testing"):
        _validate_equipment_usage_insert(
            None, Connection([
                {"equipment_id": 4, "assigned_to": 12, "status": "in_progress"},
                {"status": "maintenance"},
            ]), base_usage()
        )
    with pytest.raises(ValueError, match="active usage"):
        _validate_equipment_usage_insert(
            None, Connection([
                {"equipment_id": 4, "assigned_to": 12, "status": "in_progress"},
                {"status": "in_use"},
                {"id": 88},
            ]), base_usage()
        )


def test_equipment_usage_orm_insert_requires_aware_start_and_unclosed_state():
    with pytest.raises(ValueError, match="timezone-aware"):
        _validate_equipment_usage_insert(
            None, object(), base_usage(started_at=datetime(2026, 12, 1))
        )
    with pytest.raises(ValueError, match="closure provenance"):
        _validate_equipment_usage_insert(
            None, object(), base_usage(end_status="completed")
        )



def test_equipment_usage_orm_insert_rejects_future_or_inconsistent_timestamps():
    now = datetime.now(timezone.utc)
    base = dict(
        equipment_id=4, task_id=9, operator_user_id=12,
        started_at=now - timedelta(minutes=5),
        ended_at=None, end_status=None,
        purpose="Laboratory optocoupler electrical testing.",
        created_at=now,
    )
    with pytest.raises(ValueError, match="start timestamp cannot be in the future"):
        _validate_equipment_usage_insert(
            None, object(),
            base_usage(started_at=now + __import__("datetime").timedelta(minutes=1))
        )
    with pytest.raises(ValueError, match="creation timestamp cannot be in the future"):
        _validate_equipment_usage_insert(
            None, object(),
            base_usage(created_at=now + __import__("datetime").timedelta(minutes=1))
        )
    with pytest.raises(ValueError, match="cannot predate its start"):
        _validate_equipment_usage_insert(
            None, object(),
            base_usage(
                started_at=now,
                created_at=now - __import__("datetime").timedelta(minutes=1),
            )
        )



def test_equipment_usage_closure_rejects_invalid_or_future_end_timestamp():
    now = datetime.now(timezone.utc)
    base = dict(
        started_at=now - timedelta(minutes=10),
        ended_at=now,
        end_status="completed",
    )
    _validate_equipment_usage_closure(SimpleNamespace(**base))

    with pytest.raises(ValueError, match="ended_at must be a datetime"):
        _validate_equipment_usage_closure(
            SimpleNamespace(**{**base, "ended_at": "2026-12-12T10:00:00Z"})
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        _validate_equipment_usage_closure(
            SimpleNamespace(**{**base, "ended_at": datetime(2026, 12, 12, 10, 0)})
        )
    with pytest.raises(ValueError, match="end timestamp cannot be in the future"):
        _validate_equipment_usage_closure(
            SimpleNamespace(**{**base, "ended_at": now + timedelta(minutes=5)})
        )
    with pytest.raises(ValueError, match="valid terminal status"):
        _validate_equipment_usage_closure(
            SimpleNamespace(**{**base, "end_status": "in_progress"})
        )
