import pytest
from fastapi import HTTPException

from app.api.laboratory_opto_reports import list_reports_paged, router


def test_report_register_exposes_paged_and_legacy_routes():
    paths = {route.path for route in router.routes}
    assert "/api/laboratory/optocoupler-tests/reports" in paths
    assert "/api/laboratory/optocoupler-tests/reports/paged" in paths


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kwargs",
    [
        {"limit": 0, "offset": 0},
        {"limit": 501, "offset": 0},
        {"limit": 100, "offset": -1},
        {"limit": 100, "offset": 0, "sample_id": 0},
    ],
)
async def test_report_register_paging_rejects_invalid_bounds(kwargs):
    with pytest.raises(HTTPException) as exc:
        await list_reports_paged(None, None, **kwargs)
    assert exc.value.status_code == 422
