import pytest
from datetime import datetime, timezone
from types import SimpleNamespace
from sqlalchemy.orm.attributes import set_committed_value

from app.models.semiconductor import (
    ICProduct, ICProductLifecycleEvent, ICTestProgram, ICTestRun,
    _guard_ic_product_lifecycle_update,
    _validate_ic_product_lifecycle_event_insert,
    _guard_ic_test_program_update,
    _guard_ic_test_run_update,
)


def test_ic_product_lifecycle_update_requires_independent_complete_transition():
    product = ICProduct(
        id=1, product_code="OPTO-001", product_name="Optocoupler",
        device_family="Phototransistor optocoupler", lifecycle_status="development",
        created_by=10,
    )
    for column in product.__table__.columns:
        set_committed_value(product, column.key, getattr(product, column.key))
    product.lifecycle_status = "qualification"
    product.lifecycle_changed_by = 11
    product.lifecycle_changed_at = datetime(2026, 12, 10, tzinfo=timezone.utc)
    product.lifecycle_change_reason = "Qualification evidence accepted."
    _guard_ic_product_lifecycle_update(None, None, product)

    product = ICProduct(
        id=2, product_code="OPTO-002", product_name="Optocoupler",
        device_family="Phototransistor optocoupler", lifecycle_status="development",
        created_by=10,
    )
    for column in product.__table__.columns:
        set_committed_value(product, column.key, getattr(product, column.key))
    product.lifecycle_status = "production"
    product.lifecycle_changed_by = 10
    product.lifecycle_changed_at = datetime(2026, 12, 10, tzinfo=timezone.utc)
    product.lifecycle_change_reason = "Self-approved."
    with pytest.raises(ValueError, match="not permitted"):
        _guard_ic_product_lifecycle_update(None, None, product)


def test_ic_product_lifecycle_event_matches_persisted_transition():
    class Result:
        def mappings(self): return self
        def first(self):
            return {
                "lifecycle_status": "qualification",
                "lifecycle_changed_by": 11,
                "lifecycle_changed_at": timestamp,
                "lifecycle_change_reason": "Qualification evidence accepted.",
            }
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    timestamp = datetime(2026, 12, 10, tzinfo=timezone.utc)
    event = ICProductLifecycleEvent(
        product_id=1, previous_status="development", new_status="qualification",
        reason="Qualification evidence accepted.", actor_user_id=11, created_at=timestamp,
    )
    _validate_ic_product_lifecycle_event_insert(None, Connection(), event)
    event.actor_user_id = 12
    with pytest.raises(ValueError, match="actor and timestamp"):
        _validate_ic_product_lifecycle_event_insert(None, Connection(), event)


def test_ic_test_program_activation_requires_separate_approved_current_method():
    class Result:
        def mappings(self): return self
        def first(self):
            return {
                "status": "active", "current_version": "2.0",
                "version_status": "approved", "version_created_by": 4,
                "approved_by": 5, "approved_at": timestamp,
            }
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    timestamp = datetime(2026, 12, 10, tzinfo=timezone.utc)
    program = ICTestProgram(
        id=3, program_code="TP-OPTO-001", product_id=1, revision="A",
        test_stage="final_test", method_document_id=7, method_version="2.0",
        test_conditions={}, test_limits={"voltage": {"min": 1, "max": 2}},
        status="draft", created_by=10,
    )
    for column in program.__table__.columns:
        set_committed_value(program, column.key, getattr(program, column.key))
    program.status = "active"
    program.activated_by = 6
    program.activated_at = timestamp
    _guard_ic_test_program_update(None, Connection(), program)

    program.activated_by = 5
    with pytest.raises(ValueError, match="separate independent approval"):
        _guard_ic_test_program_update(None, Connection(), program)


def test_ic_test_run_lifecycle_and_single_result_counter_updates_are_controlled():
    run = ICTestRun(
        id=9, run_number="RUN-009", lot_id=2, program_id=3,
        operator_user_id=10, status="planned", tested_quantity=0,
        pass_quantity=0, fail_quantity=0, created_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )
    for column in run.__table__.columns:
        set_committed_value(run, column.key, getattr(run, column.key))
    run.status = "in_progress"
    run.started_at = datetime(2026, 12, 10, 1, tzinfo=timezone.utc)
    _guard_ic_test_run_update(None, None, run)

    set_committed_value(run, "status", "in_progress")
    set_committed_value(run, "started_at", run.started_at)
    set_committed_value(run, "tested_quantity", 0)
    set_committed_value(run, "pass_quantity", 0)
    set_committed_value(run, "fail_quantity", 0)
    run.tested_quantity = 1
    run.pass_quantity = 1
    run.fail_quantity = 0
    _guard_ic_test_run_update(None, None, run)

    set_committed_value(run, "tested_quantity", 1)
    set_committed_value(run, "pass_quantity", 1)
    set_committed_value(run, "fail_quantity", 0)
    run.status = "completed"
    run.completed_at = datetime(2026, 12, 10, 2, tzinfo=timezone.utc)
    run.yield_percent = 100.0
    _guard_ic_test_run_update(None, None, run)
