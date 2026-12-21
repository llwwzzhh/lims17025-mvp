from datetime import datetime, timezone

from sqlalchemy.dialects import postgresql

from types import SimpleNamespace

from app.api.equipment import (
    _equipment_due_query,
    _equipment_due_page_query,
    _equipment_check_audit_details,
    _maintenance_audit_details,
)
from app.api.core import _active_equipment_usage_query


def test_equipment_due_query_covers_calibration_and_maintenance_and_orders_stably():
    sql = str(_equipment_due_query(
        datetime(2026, 12, 31, tzinfo=timezone.utc)
    ).compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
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


def test_equipment_check_audit_snapshot_captures_observation_and_state():
    equipment = SimpleNamespace(
        id=5, equipment_code="EQ-005", name="Thermal shock chamber",
        status="out_of_service",
    )
    item = SimpleNamespace(
        id=12, check_type="intermediate_verification",
        checked_at=datetime(2026, 12, 6, tzinfo=timezone.utc),
        result="fail", observations="Reference reading outside acceptance limit",
        performed_by=8, reviewed_by=None,
    )
    details = _equipment_check_audit_details(equipment=equipment, item=item)
    assert details["equipment_code"] == "EQ-005"
    assert details["check_id"] == 12
    assert details["check_type"] == "intermediate_verification"
    assert details["result"] == "fail"
    assert details["observations"] == "Reference reading outside acceptance limit"
    assert details["performed_by"] == 8
    assert details["reviewed_by"] is None
    assert details["equipment_status_after_check"] == "out_of_service"


def test_equipment_maintenance_audit_snapshot_captures_performer_and_schedule_state():
    equipment = SimpleNamespace(
        id=6, equipment_code="EQ-006", name="Optical power meter",
        status="available",
        maintenance_due_at=datetime(2027, 2, 1, tzinfo=timezone.utc),
    )
    item = SimpleNamespace(
        id=13, maintenance_type="preventive",
        description="Cleaned optical interface and verified reference output",
        performed_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        next_due_at=datetime(2027, 2, 1, tzinfo=timezone.utc),
        performed_by=9,
    )
    details = _maintenance_audit_details(equipment=equipment, item=item)
    assert details["equipment_code"] == "EQ-006"
    assert details["maintenance_id"] == 13
    assert details["performed_by"] == 9
    assert details["equipment_status_after_maintenance"] == "available"
    assert details["equipment_maintenance_due_at_after_maintenance"] == "2027-02-01T00:00:00+00:00"



def test_equipment_due_page_query_has_stable_order_and_matching_count():
    cutoff = datetime(2026, 12, 31, tzinfo=timezone.utc)
    page, count = _equipment_due_page_query(cutoff, limit=100, offset=200)
    page_sql = str(page.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
    count_sql = str(count.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
    assert "order by equipment.equipment_code asc, equipment.id asc" in page_sql
    assert "limit 100 offset 200" in page_sql
    assert "count(equipment.id)" in count_sql
    assert "equipment.calibration_due_at <=" in count_sql
    assert "equipment.maintenance_due_at <=" in count_sql


def test_equipment_lifecycle_history_paged_routes_preserve_legacy_routes():
    from app.api.equipment import router

    paths = {route.path for route in router.routes}
    for suffix in ("usage", "calibrations", "checks", "maintenance", "calibration-impact-assessments"):
        assert f"/api/equipment/{{equipment_id}}/{suffix}" in paths
        assert f"/api/equipment/{{equipment_id}}/{suffix}/paged" in paths


def test_calibration_report_restrictions_have_paged_register_route():
    from app.api.equipment import router

    paths = {route.path for route in router.routes}
    assert "/api/equipment/calibration-report-restrictions" in paths
    assert "/api/equipment/calibration-report-restrictions/paged" in paths
