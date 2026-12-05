from datetime import datetime, timezone

from sqlalchemy.dialects import postgresql

from app.api.equipment import _equipment_due_query
from app.api.core import _active_equipment_usage_query


def test_equipment_due_query_covers_calibration_and_maintenance_and_orders_stably():
    sql = str(_equipment_due_query(
        datetime(2026, 12, 31, tzinfo=timezone.utc)
    ).compile(dialect=postgresql.dialect())).lower()
    assert "equipment.calibration_due_at <=" in sql
    assert "equipment.maintenance_due_at <=" in sql
    assert "order by equipment.equipment_code asc, equipment.id asc" in sql
    assert "limit" in sql


def test_active_equipment_usage_query_locks_and_finds_unclosed_usage():
    sql = str(_active_equipment_usage_query(12).compile(
        dialect=postgresql.dialect()
    )).lower()
    assert "equipment_usage_records.equipment_id = " in sql
    assert "equipment_usage_records.ended_at is null" in sql
    assert "for update" in sql


def test_due_worklist_deadline_comparison_is_inclusive_at_the_current_instant():
    from app.api.equipment import _is_equipment_deadline_overdue

    now = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)
    assert _is_equipment_deadline_overdue(now, now)
    assert _is_equipment_deadline_overdue(datetime(2026, 12, 6, 12, 0), now)
    assert not _is_equipment_deadline_overdue(
        datetime(2026, 12, 6, 12, 0, 1, tzinfo=timezone.utc), now
    )
    assert not _is_equipment_deadline_overdue(None, now)
