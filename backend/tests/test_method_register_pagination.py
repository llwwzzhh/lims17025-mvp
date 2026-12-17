"""Regression tests for complete, bounded method governance register pages."""
from app.api.method_validations import router as method_validation_router
from app.api.measurement_uncertainty import router as uncertainty_router
from app.api.method_change_impacts import router as method_change_router


def _get_route(router, path):
    return next(route for route in router.routes if getattr(route, "path", None) == path and "GET" in getattr(route, "methods", set()))


def test_method_validation_register_has_filtered_paged_endpoint():
    route = _get_route(method_validation_router, "/api/method-validations/paged")
    params = {parameter.name: parameter for parameter in route.dependant.query_params}
    assert {"status_filter", "product_family", "limit", "offset"} <= set(params)
    assert params["limit"].field_info.ge == 1
    assert params["limit"].field_info.le == 500
    assert params["offset"].field_info.ge == 0


def test_uncertainty_register_has_bounded_paged_endpoint():
    route = _get_route(uncertainty_router, "/api/measurement-uncertainty/paged")
    params = {parameter.name: parameter for parameter in route.dependant.query_params}
    assert {"limit", "offset"} <= set(params)
    assert params["limit"].field_info.ge == 1
    assert params["limit"].field_info.le == 500
    assert params["offset"].field_info.ge == 0


def test_method_change_register_has_status_filtered_paged_endpoint():
    route = _get_route(method_change_router, "/api/method-change-impacts/paged")
    params = {parameter.name: parameter for parameter in route.dependant.query_params}
    assert {"status_filter", "limit", "offset"} <= set(params)
    assert params["limit"].field_info.ge == 1
    assert params["limit"].field_info.le == 500
    assert params["offset"].field_info.ge == 0
