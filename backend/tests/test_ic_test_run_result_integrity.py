"""Regression tests for IC test run and unit result integrity metadata."""

import unittest
import pytest

from app.models.semiconductor import ICTestResult, ICTestRun


class ICTestRunResultIntegrityTests(unittest.TestCase):
    def test_each_unit_has_one_result_per_run(self):
        unique_constraints = {
            tuple(column.name for column in constraint.columns)
            for constraint in ICTestResult.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("test_run_id", "unit_identifier"), unique_constraints)

    def test_run_counters_and_yield_are_database_constrained(self):
        checks = {
            constraint.name: str(constraint.sqltext)
            for constraint in ICTestRun.__table__.constraints
            if constraint.__class__.__name__ == "CheckConstraint"
        }
        self.assertIn("ck_ic_test_run_counts_nonnegative", checks)
        self.assertIn("ck_ic_test_run_yield_finite_range", checks)
        self.assertIn("pass_quantity + fail_quantity <= tested_quantity", checks["ck_ic_test_run_counts_nonnegative"])
        self.assertIn("yield_percent <= 100", checks["ck_ic_test_run_yield_finite_range"])


if __name__ == "__main__":
    unittest.main()



def test_ic_product_orm_insert_requires_development_identity_and_provenance():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor import _validate_ic_product_insert

    base = dict(
        created_by=3, product_code="OPTO-ORM-001", product_name="Optocoupler",
        device_family="Phototransistor optocoupler", process_node=None,
        wafer_size_mm=150, package_type="DIP-4", datasheet_revision="A",
        lifecycle_status=None, lifecycle_changed_by=None, lifecycle_changed_at=None,
        lifecycle_change_reason=None, description=None,
        created_at=datetime.now(timezone.utc),
    )
    item = SimpleNamespace(**base)
    _validate_ic_product_insert(None, object(), item)
    assert item.lifecycle_status == "development"
    for field, value in (("created_by", True), ("wafer_size_mm", True),
                         ("lifecycle_status", "production"), ("lifecycle_changed_by", 4)):
        with pytest.raises(ValueError):
            _validate_ic_product_insert(None, object(), SimpleNamespace(**{**base, field: value}))


def test_ic_lot_orm_insert_requires_product_traceability_and_received_state():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor import _validate_ic_lot_insert

    class Result:
        def mappings(self): return self
        def first(self): return {"lifecycle_status": "development"}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        product_id=2, created_by=3, lot_number="LOT-OPTO-001",
        sample_stage="package", quantity=120, traceability_data={"wafer_lot": "W-1"},
        status=None, received_at=datetime.now(timezone.utc),
        hold_previous_status=None, hold_reason=None, hold_nc_id=None,
        held_by=None, held_at=None, release_reason=None, released_by=None,
        released_at=None, quality_release_reason=None, quality_released_by=None,
        quality_released_at=None,
    )
    item = SimpleNamespace(**base)
    _validate_ic_lot_insert(None, Connection(), item)
    assert item.status == "received"
    for field, value in (("product_id", True), ("quantity", 0), ("sample_stage", "unknown"),
                         ("status", "hold"), ("traceability_data", [])):
        with pytest.raises(ValueError):
            _validate_ic_lot_insert(None, Connection(), SimpleNamespace(**{**base, field: value}))


def test_ic_test_program_orm_insert_requires_draft_controlled_method_scope():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor import _validate_ic_test_program_insert

    base = dict(
        product_id=2, method_document_id=7, created_by=3,
        program_code="TP-OPTO-001", revision="A", method_version="2.1",
        test_stage="final_test", test_conditions={"temperature_c": 25},
        test_limits={"forward_voltage": {"min": 1.0, "max": 1.5}},
        status=None, activated_by=None, activated_at=None,
        created_at=datetime.now(timezone.utc),
    )
    item = SimpleNamespace(**base)
    _validate_ic_test_program_insert(None, object(), item)
    assert item.status == "draft"
    for field, value in (("product_id", True), ("method_document_id", 0),
                         ("test_stage", "ATE"), ("test_limits", {}),
                         ("status", "active"), ("activated_by", 4)):
        with pytest.raises(ValueError):
            _validate_ic_test_program_insert(None, object(), SimpleNamespace(**{**base, field: value}))


def test_ic_test_run_orm_insert_matches_same_product_active_program_and_eligible_lot():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor import _validate_ic_test_run_insert

    class Result:
        def mappings(self): return self
        def first(self):
            return {"lot_product_id": 5, "lot_status": "received",
                    "program_product_id": 5, "program_status": "active"}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        lot_id=11, program_id=12, operator_user_id=3, run_number="RUN-001",
        tester_equipment_id=None, handler_or_prober_id=None, loadboard_or_probecard_id=None,
        temperature_c=25.0, supply_voltage_v=5.0, status=None,
        started_at=None, completed_at=None, tested_quantity=None,
        pass_quantity=None, fail_quantity=None, yield_percent=None,
        created_at=datetime.now(timezone.utc),
    )
    item = SimpleNamespace(**base)
    _validate_ic_test_run_insert(None, Connection(), item)
    assert item.status == "planned" and item.tested_quantity == 0
    for field, value in (("lot_id", True), ("temperature_c", float("nan")),
                         ("status", "in_progress"), ("tested_quantity", 1)):
        with pytest.raises(ValueError):
            _validate_ic_test_run_insert(None, Connection(), SimpleNamespace(**{**base, field: value}))


def test_ic_test_result_orm_insert_requires_active_run_and_nonheld_lot():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor import _validate_ic_test_result_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self): self.rows = [{"status": "in_progress", "lot_id": 11}, {"status": "received"}]
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    base = dict(
        test_run_id=12, unit_identifier="UNIT-001", site_number=0,
        x_coordinate=10, y_coordinate=12, bin_code="1", overall_result="pass",
        measurements={"forward_voltage": 1.2},
        recorded_at=datetime.now(timezone.utc),
    )
    item = SimpleNamespace(**base)
    _validate_ic_test_result_insert(None, Connection(), item)
    for field, value in (("test_run_id", True), ("unit_identifier", " "),
                         ("overall_result", "unknown"), ("x_coordinate", True),
                         ("measurements", [])):
        with pytest.raises(ValueError):
            _validate_ic_test_result_insert(None, Connection(), SimpleNamespace(**{**base, field: value}))
