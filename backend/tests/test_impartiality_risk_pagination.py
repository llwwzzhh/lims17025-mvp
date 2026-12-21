"""Regression tests for paged impartiality risk register."""
from sqlalchemy.dialects import sqlite

from app.api.laboratory_governance import _impartiality_risk_register_query, router


def test_impartiality_risk_register_query_filters_status():
    query = _impartiality_risk_register_query("action_required")
    sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
    assert "laboratory_impartiality_risks.status = 'action_required'" in sql


def test_impartiality_risk_register_rejects_unknown_status():
    import pytest
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as error:
        _impartiality_risk_register_query("invalid")
    assert error.value.status_code == 422


def test_impartiality_risk_paged_route_keeps_legacy_route():
    paths = {route.path for route in router.routes}
    assert "/api/laboratory/impartiality-risks" in paths
    assert "/api/laboratory/impartiality-risks/paged" in paths
