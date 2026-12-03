from datetime import datetime, timezone

from sqlalchemy.dialects import postgresql

from app.api.equipment import _equipment_due_query


def test_equipment_due_query_covers_calibration_and_maintenance_and_orders_stably():
    sql = str(_equipment_due_query(
        datetime(2026, 12, 31, tzinfo=timezone.utc)
    ).compile(dialect=postgresql.dialect())).lower()
    assert "equipment.calibration_due_at <=" in sql
    assert "equipment.maintenance_due_at <=" in sql
    assert "order by equipment.equipment_code asc, equipment.id asc" in sql
    assert "limit" in sql
