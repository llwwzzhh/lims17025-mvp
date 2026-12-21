"""Regression tests for paged customer complaint register."""
from sqlalchemy.dialects import sqlite

from app.api.laboratory_complaints import _complaint_register_query, router


def test_complaint_register_query_filters_status():
    query = _complaint_register_query("investigating")
    sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
    assert "laboratory_complaints.status = 'investigating'" in sql


def test_complaint_register_query_rejects_unknown_status():
    import pytest
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        _complaint_register_query("unknown")
    assert error.value.status_code == 422


def test_complaint_paged_route_keeps_legacy_route():
    paths = {route.path for route in router.routes}
    assert "/api/laboratory/complaints" in paths
    assert "/api/laboratory/complaints/paged" in paths


def test_complaint_event_history_has_paged_and_legacy_routes():
    paths = {route.path for route in router.routes}
    assert "/api/laboratory/complaints/{complaint_id}/events" in paths
    assert "/api/laboratory/complaints/{complaint_id}/events/paged" in paths
