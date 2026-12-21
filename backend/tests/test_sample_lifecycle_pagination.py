from app.api.core import router


def test_sample_lifecycle_history_has_paged_and_legacy_routes():
    paths = {route.path for route in router.routes}
    for suffix in ("events", "custody-transfers", "aliquots", "dispositions", "retention-plans"):
        assert f"/api/samples/{{sample_id}}/{suffix}" in paths
        assert f"/api/samples/{{sample_id}}/{suffix}/paged" in paths
