"""Regression tests for filtered, paged audit-log access."""
from sqlalchemy.dialects import sqlite

from app.api.quality import _audit_log_filtered_query, router
from app.models.identity import AuditLog


def test_audit_log_filtered_query_preserves_all_requested_filters():
    query = _audit_log_filtered_query(
        entity_type="TestTask",
        entity_id="42",
        action="approved",
        actor_user_id=7,
    )
    sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))

    assert "audit_logs.entity_type = 'TestTask'" in sql
    assert "audit_logs.entity_id = '42'" in sql
    assert "audit_logs.action = 'approved'" in sql
    assert "audit_logs.actor_user_id = 7" in sql


def test_audit_log_filtered_query_supports_time_window():
    from datetime import datetime, timezone

    since = datetime(2026, 1, 1, tzinfo=timezone.utc)
    until = datetime(2026, 12, 31, tzinfo=timezone.utc)
    query = _audit_log_filtered_query(since=since, until=until)
    sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))

    assert "audit_logs.created_at >=" in sql
    assert "audit_logs.created_at <=" in sql


def test_audit_log_paged_route_is_registered_without_replacing_legacy_route():
    paths = {route.path for route in router.routes}
    assert "/api/audit-logs" in paths
    assert "/api/audit-logs/paged" in paths
