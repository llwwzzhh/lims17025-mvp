import pytest
from datetime import date, datetime, timezone
from types import SimpleNamespace
from pathlib import Path
from fastapi import HTTPException

from app.api.core import (
    _task_environmental_requirements,
    _validate_task_assignee,
    _validate_equipment_available_for_testing,
    _validate_latest_calibration_for_testing,
    _validate_external_provider_for_task,
    _validate_task_method_revision,
    _validate_no_pending_custody_transfer,
    _validate_no_whole_sample_lifecycle_reservation,
    _validate_no_untracked_aliquot_allocation,
    _validate_no_open_reliability_studies_for_task,
)
from app.models.core import TestTemplate as _TestTemplate


def test_task_method_revision_must_match_current_controlled_revision():
    assert _validate_task_method_revision(None, "REV-03", "REV-03") == "REV-03"
    assert _validate_task_method_revision("REV-03", "REV-03", "REV-03") == "REV-03"


@pytest.mark.parametrize(
    "task_version,template_version,current_version",
    [
        (None, None, "REV-03"),
        (None, "REV-02", "REV-03"),
        ("REV-02", "REV-03", "REV-03"),
    ],
)
def test_task_start_rejects_missing_or_stale_method_revision(task_version, template_version, current_version):
    with pytest.raises(HTTPException) as exc:
        _validate_task_method_revision(task_version, template_version, current_version)
    assert exc.value.status_code == 409


def test_method_validation_gate_is_opt_in_and_requires_declared_product_family():
    from app.api.core import _method_validation_requirement

    assert _method_validation_requirement(_TestTemplate(parameters={})) is None
    assert _method_validation_requirement(_TestTemplate(parameters={"method_validation_required": False})) is None
    template = _TestTemplate(parameters={
        "method_validation_required": True,
        "method_validation_product_family": "Optocoupler",
    })
    assert _method_validation_requirement(template) == "Optocoupler"
    for parameters in (
        {"method_validation_required": "yes"},
        {"method_validation_required": True},
        {"method_validation_required": True, "method_validation_product_family": "  "},
    ):
        with pytest.raises(HTTPException) as exc:
            _method_validation_requirement(_TestTemplate(parameters=parameters))
        assert exc.value.status_code == 409


def test_approved_method_validation_query_is_scoped_to_exact_method_revision_and_test_stage():
    from sqlalchemy.dialects import postgresql
    from app.api.core import _approved_method_validation_query

    statement = _approved_method_validation_query(
        method_document_id=31, method_version="REV-03",
        test_stage="reliability", product_family="Optocoupler",
    )
    sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
    for expected in (
        "method_validations.method_document_id = 31",
        "method_validations.method_version = 'rev-03'",
        "method_validations.test_stage = 'reliability'",
        "method_validations.product_family = 'optocoupler'",
        "method_validations.status = 'approved'",
        "for update",
    ):
        assert expected in sql


def test_task_environmental_limit_query_excludes_the_exact_effective_until_boundary():
    from sqlalchemy.dialects import postgresql
    from app.api.core import _current_approved_environmental_limit_query

    statement = _current_approved_environmental_limit_query(
        location="Reliability lab",
        parameter="temperature",
        now=datetime(2026, 12, 8, tzinfo=timezone.utc),
    )
    sql = str(statement.compile(
        dialect=postgresql.dialect(),
        compile_kwargs={"literal_binds": True},
    )).lower()
    assert "environmental_condition_limits.effective_until >" in sql
    assert "environmental_condition_limits.effective_until >=" not in sql
    assert "for update" in sql


def test_environmental_gate_is_opt_in_and_parses_explicit_template_scope():
    assert _task_environmental_requirements(_TestTemplate(parameters={})) is None
    template = _TestTemplate(parameters={
        "environmental_requirements": {
            "location": "Reliability lab",
            "parameters": ["temperature", "humidity"],
            "max_reading_age_minutes": 45,
        }
    })
    assert _task_environmental_requirements(template) == (
        "Reliability lab", ["temperature", "humidity"], 45
    )


@pytest.mark.parametrize(
    "config",
    [
        "Reliability lab",
        {"location": "", "parameters": ["temperature"]},
        {"location": "Reliability lab", "parameters": []},
        {"location": "Reliability lab", "parameters": ["temperature", "temperature"]},
        {"location": "Reliability lab", "parameters": ["temperature"], "max_reading_age_minutes": 0},
        {"location": "Reliability lab", "parameters": ["temperature"], "max_reading_age_minutes": 1441},
        {"location": "Reliability lab", "parameters": ["temperature"], "max_reading_age_minutes": True},
    ],
)
def test_environmental_gate_rejects_invalid_template_configuration(config):
    template = _TestTemplate(parameters={"environmental_requirements": config})
    with pytest.raises(HTTPException) as exc:
        _task_environmental_requirements(template)
    assert exc.value.status_code == 409


def test_unassigned_task_can_be_started_by_authorized_executor():
    assert _validate_task_assignee(None, 17) is None
    assert _validate_task_assignee(17, 17) is None


def test_task_cannot_be_started_by_another_users_account():
    with pytest.raises(HTTPException) as exc:
        _validate_task_assignee(18, 17)
    assert exc.value.status_code == 403


def test_pending_sample_handover_blocks_task_execution():
    assert _validate_no_pending_custody_transfer(False) is None
    with pytest.raises(HTTPException) as exc:
        _validate_no_pending_custody_transfer(True)
    assert exc.value.status_code == 409


def test_whole_sample_retention_or_disposition_blocks_task_lifecycle():
    _validate_no_whole_sample_lifecycle_reservation(has_retention=False, has_disposition=False)
    for kwargs in (
        {"has_retention": True, "has_disposition": False},
        {"has_retention": False, "has_disposition": True},
    ):
        with pytest.raises(HTTPException) as exc:
            _validate_no_whole_sample_lifecycle_reservation(**kwargs)
        assert exc.value.status_code == 409


def test_parent_sample_task_rejects_untracked_active_aliquots():
    assert _validate_no_untracked_aliquot_allocation(0) is None
    with pytest.raises(HTTPException) as exc:
        _validate_no_untracked_aliquot_allocation(1)
    assert exc.value.status_code == 409


def test_parent_sample_task_rejects_invalid_aliquot_allocation_count():
    with pytest.raises(HTTPException) as exc:
        _validate_no_untracked_aliquot_allocation(-1)
    assert exc.value.status_code == 409


def test_open_reliability_studies_block_ordinary_task_lifecycle():
    assert _validate_no_open_reliability_studies_for_task(0) is None
    with pytest.raises(HTTPException) as exc:
        _validate_no_open_reliability_studies_for_task(1)
    assert exc.value.status_code == 409


def test_task_external_provider_must_be_approved_and_currently_evaluated():
    assert _validate_external_provider_for_task(None) is None
    assert _validate_external_provider_for_task("approved", "acceptable", date(2027, 1, 1), date(2026, 12, 3)) is None
    for status in ("pending", "suspended", "rejected", "expired"):
        with pytest.raises(HTTPException) as exc:
            _validate_external_provider_for_task(status, "acceptable", date(2027, 1, 1), date(2026, 12, 3))
        assert exc.value.status_code == 409
    with pytest.raises(HTTPException):
        _validate_external_provider_for_task("approved", "unacceptable", date(2027, 1, 1), date(2026, 12, 3))
    with pytest.raises(HTTPException):
        _validate_external_provider_for_task("approved", "acceptable", date(2026, 12, 2), date(2026, 12, 3))
    with pytest.raises(HTTPException) as missing_review:
        _validate_external_provider_for_task("approved", "acceptable", None, date(2026, 12, 3))
    assert missing_review.value.status_code == 409


from datetime import datetime, timedelta, timezone


def test_equipment_calibration_and_maintenance_expiry_are_inclusive_at_task_start():
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    valid_due = now + timedelta(seconds=1)
    _validate_equipment_available_for_testing(
        status="available", calibration_due_at=valid_due,
        maintenance_due_at=valid_due, now=now,
    )
    for field in ("calibration_due_at", "maintenance_due_at"):
        values = {
            "status": "available", "calibration_due_at": valid_due,
            "maintenance_due_at": valid_due, "now": now,
        }
        values[field] = now
        with pytest.raises(HTTPException) as exc:
            _validate_equipment_available_for_testing(**values)
        assert exc.value.status_code == 409


def test_equipment_testing_gate_handles_naive_database_deadlines_as_utc():
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    _validate_equipment_available_for_testing(
        status="available",
        calibration_due_at=datetime(2026, 12, 4, 12, 0, 1),
        maintenance_due_at=None, now=now,
    )
    with pytest.raises(HTTPException) as exc:
        _validate_equipment_available_for_testing(
            status="available", calibration_due_at=datetime(2026, 12, 4, 12, 0),
            maintenance_due_at=None, now=now,
        )
    assert exc.value.status_code == 409


def test_internal_task_completion_requires_at_least_one_linked_result():
    from app.api.core import _validate_task_completion_requirements

    _validate_task_completion_requirements(
        external_provider_id=None, internal_result_count=1,
        external_review_decision=None,
    )
    with pytest.raises(HTTPException) as exc:
        _validate_task_completion_requirements(
            external_provider_id=None, internal_result_count=0,
            external_review_decision=None,
        )
    assert exc.value.status_code == 409


def test_outsourced_task_completion_requires_latest_external_report_accepted():
    from app.api.core import _validate_task_completion_requirements

    _validate_task_completion_requirements(
        external_provider_id=9, internal_result_count=0,
        external_review_decision="accepted",
    )
    for decision in (None, "rejected", "pending"):
        with pytest.raises(HTTPException) as exc:
            _validate_task_completion_requirements(
                external_provider_id=9, internal_result_count=0,
                external_review_decision=decision,
            )
        assert exc.value.status_code == 409


def test_task_completion_rechecks_result_identity_method_operator_and_time_window():
    from app.api.core import _validate_task_result_matches_execution

    task = SimpleNamespace(
        sample_id=5, equipment_id=7, method_version="REV-02",
        assigned_to=17,
        started_at=datetime(2026, 12, 4, 9, tzinfo=timezone.utc),
    )
    template = SimpleNamespace(
        method_version="REV-02", method_document_id=31, test_type="reliability",
    )
    record = SimpleNamespace(
        sample_id=5, equipment_id=7, method_version="REV-02",
        method_document_id=31, test_stage="reliability", recorded_by=17,
        measured_at=datetime(2026, 12, 4, 9, 30, tzinfo=timezone.utc),
    )
    now = datetime(2026, 12, 4, 10, tzinfo=timezone.utc)
    _validate_task_result_matches_execution(record=record, task=task, template=template, now=now)
    invalid = [
        {"sample_id": 6},
        {"equipment_id": 8},
        {"method_version": "REV-01"},
        {"method_document_id": 32},
        {"test_stage": "final"},
        {"recorded_by": 18},
        {"measured_at": datetime(2026, 12, 4, 8, 59, tzinfo=timezone.utc)},
        {"measured_at": datetime(2026, 12, 4, 10, 1, tzinfo=timezone.utc)},
        {"measured_at": None},
    ]
    for changes in invalid:
        candidate = SimpleNamespace(**(vars(record) | changes))
        with pytest.raises(HTTPException) as exc:
            _validate_task_result_matches_execution(
                record=candidate, task=task, template=template, now=now,
            )
        assert exc.value.status_code == 409


def test_task_completion_evidence_schema_requires_nonblank_audit_note():
    from pydantic import ValidationError
    from app.schemas_core import TaskComplete

    assert TaskComplete(completion_evidence="All required results reviewed").completion_evidence == "All required results reviewed"
    for value in ("", "   ", "short"):
        with pytest.raises(ValidationError):
            TaskComplete(completion_evidence=value)


def test_task_cancellation_only_accepts_planned_or_in_progress_state():
    from app.api.core import _validate_task_cancellation_state

    for state in ("planned", "in_progress"):
        _validate_task_cancellation_state(state)
    for state in ("completed", "cancelled", "failed", "unknown"):
        with pytest.raises(HTTPException) as exc:
            _validate_task_cancellation_state(state)
        assert exc.value.status_code == 409


def test_task_cancellation_schema_requires_a_meaningful_reason():
    from pydantic import ValidationError
    from app.schemas_core import TaskCancel

    assert TaskCancel(cancellation_reason="Equipment became unavailable").cancellation_reason == "Equipment became unavailable"
    for reason in ("", "   ", "too short"):
        with pytest.raises(ValidationError):
            TaskCancel(cancellation_reason=reason)


def test_test_task_orm_guard_allows_only_valid_terminal_transitions():
    from app.models.core import TestTask, _guard_test_task_lifecycle
    from sqlalchemy.orm.attributes import set_committed_value

    item = TestTask(
        id=71, task_code="TASK-71", sample_id=5, template_id=8,
        created_by=17, status="planned",
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    set_committed_value(item, "status", "planned")
    item.status = "cancelled"
    item.cancelled_at = datetime.now(timezone.utc)
    item.cancellation_reason = "Sample preparation was stopped due to a documented safety concern"
    _guard_test_task_lifecycle(None, None, item)


def test_test_task_orm_guard_rejects_completion_without_evidence_and_terminal_edits():
    from app.models.core import TestTask, _guard_test_task_lifecycle
    from sqlalchemy.orm.attributes import set_committed_value

    item = TestTask(
        id=72, task_code="TASK-72", sample_id=5, template_id=8,
        created_by=17, status="in_progress",
        started_at=datetime.now(timezone.utc),
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    set_committed_value(item, "status", "in_progress")
    item.status = "completed"
    item.completed_at = datetime.now(timezone.utc)
    with pytest.raises(ValueError, match="requires start time"):
        _guard_test_task_lifecycle(None, None, item)

    terminal = TestTask(
        id=73, task_code="TASK-73", sample_id=5, template_id=8,
        created_by=17, status="cancelled",
        cancelled_at=datetime.now(timezone.utc),
        cancellation_reason="A complete cancellation reason is retained",
    )
    for column in terminal.__table__.columns:
        set_committed_value(terminal, column.key, getattr(terminal, column.key))
    terminal.cancellation_reason = "Edited after cancellation"
    with pytest.raises(ValueError, match="evidence is immutable"):
        _guard_test_task_lifecycle(None, None, terminal)


def test_test_task_orm_guard_rejects_identity_and_execution_scope_changes():
    from app.models.core import TestTask, _guard_test_task_lifecycle
    from sqlalchemy.orm.attributes import set_committed_value

    item = TestTask(
        id=74, task_code="TASK-74", sample_id=5, template_id=8,
        equipment_id=9, method_version="REV-02", created_by=17,
        status="planned",
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.sample_id = 6
    with pytest.raises(ValueError, match="identity and approved execution scope are immutable"):
        _guard_test_task_lifecycle(None, None, item)


def test_template_equipment_requirement_is_boolean_and_fails_closed():
    from app.api.core import _template_requires_equipment

    assert _template_requires_equipment(_TestTemplate(parameters={})) is False
    assert _template_requires_equipment(_TestTemplate(parameters={"equipment_required": False})) is False
    assert _template_requires_equipment(_TestTemplate(parameters={"equipment_required": True})) is True

    for value in ("true", 1, [], None):
        with pytest.raises(HTTPException) as exc:
            _template_requires_equipment(_TestTemplate(parameters={"equipment_required": value}))
        assert exc.value.status_code == 409


def test_task_and_template_schemas_reject_boolean_identifiers():
    from pydantic import ValidationError
    from app.schemas_core import TaskCreate, TemplateCreate

    valid_task = {
        "task_code": "TASK-BOOL-01", "sample_id": 1, "template_id": 2,
        "equipment_id": 3, "external_provider_id": 4, "assigned_to": 5,
    }
    assert TaskCreate(**valid_task).sample_id == 1
    for field in ("sample_id", "template_id", "equipment_id", "external_provider_id", "assigned_to"):
        invalid = valid_task | {field: True}
        with pytest.raises(ValidationError):
            TaskCreate(**invalid)

    valid_template = {
        "template_code": "TPL-BOOL-01", "name": "Boolean guard",
        "test_type": "final", "method_document_id": 9,
    }
    assert TemplateCreate(**valid_template).method_document_id == 9
    with pytest.raises(ValidationError):
        TemplateCreate(**(valid_template | {"method_document_id": True}))


def test_outsourced_task_deadline_requires_explicit_timezone():
    from pydantic import ValidationError
    from app.schemas_core import TaskCreate

    base = {"task_code": "OUT-001", "sample_id": 1, "template_id": 2, "external_provider_id": 3}
    assert TaskCreate(**(base | {"external_due_at": "2026-12-20T10:00:00+08:00"})).external_due_at.utcoffset() is not None
    for value in ("2026-12-20T10:00:00", "2026-12-20"):
        with pytest.raises(ValidationError):
            TaskCreate(**(base | {"external_due_at": value}))



def _task_with_committed_lifecycle_state(status="planned", **changes):
    from app.models.core import TestTask
    from sqlalchemy.orm.attributes import set_committed_value

    values = dict(
        id=91, task_code="TASK-91", sample_id=5, template_id=8,
        created_by=17, status=status,
    )
    values.update(changes)
    item = TestTask(**values)
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    set_committed_value(item, "status", status)
    return item


def test_test_task_orm_guard_rejects_naive_or_future_start_time():
    from app.models.core import _guard_test_task_lifecycle

    for value, message in (
        (datetime(2026, 12, 12, 10, 0), "timezone-aware"),
        (datetime.now(timezone.utc) + timedelta(minutes=5), "cannot be in the future"),
    ):
        item = _task_with_committed_lifecycle_state()
        item.status = "in_progress"
        item.started_at = value
        with pytest.raises(ValueError, match=message):
            _guard_test_task_lifecycle(None, None, item)


def test_test_task_orm_guard_validates_completion_timestamp_order_and_timezone():
    from app.models.core import _guard_test_task_lifecycle

    now = datetime.now(timezone.utc)
    invalid = (
        (datetime(2026, 12, 12, 10, 0), "timezone-aware"),
        (now + timedelta(minutes=5), "cannot be in the future"),
        (now - timedelta(minutes=20), "cannot precede its start"),
    )
    for completed_at, message in invalid:
        item = _task_with_committed_lifecycle_state(
            status="in_progress", started_at=now - timedelta(minutes=10),
        )
        item.status = "completed"
        item.completed_at = completed_at
        item.completion_evidence = "All required test results were reviewed"
        with pytest.raises(ValueError, match=message):
            _guard_test_task_lifecycle(None, None, item)


def test_test_task_orm_guard_validates_cancellation_timestamp_and_freezes_start():
    from app.models.core import _guard_test_task_lifecycle

    now = datetime.now(timezone.utc)
    for cancelled_at, message in (
        (datetime(2026, 12, 12, 10, 0), "timezone-aware"),
        (now + timedelta(minutes=5), "cannot be in the future"),
        (now - timedelta(minutes=20), "cannot precede its start"),
    ):
        item = _task_with_committed_lifecycle_state(
            status="in_progress", started_at=now - timedelta(minutes=10),
        )
        item.status = "cancelled"
        item.cancelled_at = cancelled_at
        item.cancellation_reason = "A documented test interruption requiring cancellation"
        with pytest.raises(ValueError, match=message):
            _guard_test_task_lifecycle(None, None, item)

    active = _task_with_committed_lifecycle_state(
        status="in_progress", started_at=now - timedelta(minutes=10),
    )
    active.started_at = now - timedelta(minutes=5)
    with pytest.raises(ValueError, match="execution is immutable"):
        _guard_test_task_lifecycle(None, None, active)



def test_test_task_orm_guard_rejects_execution_evidence_while_still_planned():
    from app.models.core import _guard_test_task_lifecycle

    item = _task_with_committed_lifecycle_state()
    item.started_at = datetime.now(timezone.utc)
    with pytest.raises(ValueError, match="planned TestTask cannot contain execution"):
        _guard_test_task_lifecycle(None, None, item)

    item = _task_with_committed_lifecycle_state()
    item.completed_at = datetime.now(timezone.utc)
    with pytest.raises(ValueError, match="planned TestTask cannot contain execution"):
        _guard_test_task_lifecycle(None, None, item)


def test_test_task_orm_guard_rejects_start_time_on_pre_execution_cancellation():
    from app.models.core import _guard_test_task_lifecycle

    now = datetime.now(timezone.utc)
    item = _task_with_committed_lifecycle_state()
    item.status = "cancelled"
    item.started_at = now - timedelta(minutes=1)
    item.cancelled_at = now
    item.cancellation_reason = "Task cancelled before execution due to a sample handling issue"
    with pytest.raises(ValueError, match="cancelled before execution"):
        _guard_test_task_lifecycle(None, None, item)


@pytest.mark.parametrize(
    "result,valid_until,equipment_due",
    [
        ("fail", datetime(2027, 1, 1, tzinfo=timezone.utc), datetime(2027, 1, 1, tzinfo=timezone.utc)),
        ("limited", datetime(2027, 1, 1, tzinfo=timezone.utc), datetime(2027, 1, 1, tzinfo=timezone.utc)),
        (None, None, None),
        ("pass", None, None),
        ("pass", datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc), datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)),
        ("pass", datetime(2027, 1, 1, tzinfo=timezone.utc), datetime(2027, 1, 2, tzinfo=timezone.utc)),
    ],
)
def test_task_start_requires_latest_passing_calibration_and_matching_validity(result, valid_until, equipment_due):
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    with pytest.raises(HTTPException) as exc:
        _validate_latest_calibration_for_testing(
            calibration_result=result,
            calibration_valid_until=valid_until,
            equipment_calibration_due_at=equipment_due,
            now=now,
        )
    assert exc.value.status_code == 409


def test_task_start_accepts_latest_passing_calibration_when_certificate_and_schedule_match():
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    due = datetime(2027, 1, 1, tzinfo=timezone.utc)
    _validate_latest_calibration_for_testing(
        calibration_result="pass",
        calibration_valid_until=due,
        equipment_calibration_due_at=due,
        now=now,
    )


def test_task_start_calibration_validity_comparison_normalizes_naive_database_timestamp():
    now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
    due = datetime(2027, 1, 1, tzinfo=timezone.utc)
    _validate_latest_calibration_for_testing(
        calibration_result="pass",
        calibration_valid_until=datetime(2027, 1, 1),
        equipment_calibration_due_at=due,
        now=now,
    )


def test_task_start_verifies_archived_calibration_certificate_sha256(tmp_path):
    import hashlib
    from app.api.core import _verify_task_calibration_certificate_archive

    content = b"verified calibration certificate"
    (tmp_path / "certificate.pdf").write_bytes(content)
    item = SimpleNamespace(
        storage_key="certificate.pdf",
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )
    _verify_task_calibration_certificate_archive(item, storage_root=tmp_path)


@pytest.mark.parametrize("mutation", ["missing", "size", "digest", "path"])
def test_task_start_rejects_corrupt_calibration_certificate_archive(tmp_path, mutation):
    import hashlib
    from app.api.core import _verify_task_calibration_certificate_archive

    content = b"verified calibration certificate"
    (tmp_path / "certificate.pdf").write_bytes(content)
    item = SimpleNamespace(
        storage_key="certificate.pdf",
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )
    if mutation == "missing":
        (tmp_path / "certificate.pdf").unlink()
    elif mutation == "size":
        item.size_bytes += 1
    elif mutation == "digest":
        item.sha256 = "0" * 64
    else:
        item.storage_key = "../certificate.pdf"
    with pytest.raises(HTTPException) as exc:
        _verify_task_calibration_certificate_archive(item, storage_root=tmp_path)
    assert exc.value.status_code == 409


def test_task_start_allows_calibration_without_uploaded_pdf_archive():
    from app.api.core import _verify_task_calibration_certificate_archive

    _verify_task_calibration_certificate_archive(None, storage_root=Path("/nonexistent"))


def test_task_executor_authorization_gate_uses_current_method_scope(monkeypatch):
    import asyncio
    import app.api.core as core

    calls = []
    async def allowed(db, *, user_id, test_type, method_code, at=None):
        calls.append((db, user_id, test_type, method_code, at))
        return SimpleNamespace(id=44)

    monkeypatch.setattr(core, "require_current_authorization", allowed)
    db = object()
    template = SimpleNamespace(test_type="reliability")
    method = SimpleNamespace(document_code="OPTO-HTRB-01")
    at = datetime(2026, 12, 12, 14, 0, tzinfo=timezone.utc)

    asyncio.run(core._require_task_executor_authorization(
        db, actor_id=17, template=template, method_document=method, at=at,
    ))
    assert calls == [(db, 17, "reliability", "OPTO-HTRB-01", at)]


def test_task_executor_authorization_gate_propagates_expired_or_revoked_authorization(monkeypatch):
    import asyncio
    import app.api.core as core

    async def denied(*args, **kwargs):
        raise HTTPException(403, "No current authorization supported by a current competent assessment")

    monkeypatch.setattr(core, "require_current_authorization", denied)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(core._require_task_executor_authorization(
            object(), actor_id=17,
            template=SimpleNamespace(test_type="final"),
            method_document=SimpleNamespace(document_code="OPTO-FINAL-01"),
            at=datetime.now(timezone.utc),
        ))
    assert exc.value.status_code == 403

def test_task_creation_rejects_missing_or_inactive_assignee():
    from app.api.core import _validate_task_assignee_active

    assert _validate_task_assignee_active(
        assigned_to=None, person_exists=False, person_active=False,
    ) is None
    assert _validate_task_assignee_active(
        assigned_to=17, person_exists=True, person_active=True,
    ) is None
    for exists, active in ((False, False), (True, False)):
        with pytest.raises(HTTPException) as exc:
            _validate_task_assignee_active(
                assigned_to=17, person_exists=exists, person_active=active,
            )
        assert exc.value.status_code == 409

def test_task_reassignment_is_limited_to_planned_unstarted_tasks():
    from app.api.core import _validate_task_reassignment_state

    assert _validate_task_reassignment_state(status="planned", started_at=None) is None
    for status, started_at in (
        ("in_progress", datetime.now(timezone.utc)),
        ("completed", datetime.now(timezone.utc)),
        ("planned", datetime.now(timezone.utc)),
        ("cancelled", None),
    ):
        with pytest.raises(HTTPException) as exc:
            _validate_task_reassignment_state(status=status, started_at=started_at)
        assert exc.value.status_code == 409


def test_task_reassignment_schema_requires_a_meaningful_reason_and_integer_assignee():
    from pydantic import ValidationError
    from app.schemas_core import TaskReassign

    payload = TaskReassign(assigned_to=None, reason="  Personnel unavailable  ")
    assert payload.reason == "Personnel unavailable"
    with pytest.raises(ValidationError):
        TaskReassign(assigned_to=True, reason="Personnel unavailable")
    with pytest.raises(ValidationError):
        TaskReassign(assigned_to=12, reason="short")


def test_in_progress_task_risk_review_flags_missing_or_inactive_executor():
    from app.api.core import _task_execution_risk_codes

    assert _task_execution_risk_codes(
        assigned_to=None, assignee_active=None, external_provider_id=None,
    ) == ["executor_unassigned"]
    assert _task_execution_risk_codes(
        assigned_to=17, assignee_active=False, external_provider_id=None,
    ) == ["executor_inactive_or_missing"]
    assert _task_execution_risk_codes(
        assigned_to=17, assignee_active=None, external_provider_id=4,
    ) == ["executor_inactive_or_missing"]
    assert _task_execution_risk_codes(
        assigned_to=None, assignee_active=None, external_provider_id=4,
    ) == []


def test_in_progress_internal_task_risk_review_marks_authorization_for_live_check():
    from app.api.core import _task_execution_risk_codes

    assert _task_execution_risk_codes(
        assigned_to=17, assignee_active=True, external_provider_id=None,
    ) == ["method_authorization_check_required"]
    assert _task_execution_risk_codes(
        assigned_to=17, assignee_active=True, external_provider_id=4,
    ) == []


def test_supervisor_hold_requires_in_progress_task_and_valid_state_transition():
    from app.api.core import _validate_task_supervisor_hold_state

    assert _validate_task_supervisor_hold_state(
        status_value="in_progress", currently_held=False, action="hold",
    ) is None
    assert _validate_task_supervisor_hold_state(
        status_value="in_progress", currently_held=True, action="resume",
    ) is None
    for status, held, action in (
        ("planned", False, "hold"),
        ("completed", False, "hold"),
        ("in_progress", True, "hold"),
        ("in_progress", False, "resume"),
        ("cancelled", True, "resume"),
    ):
        with pytest.raises(HTTPException) as exc:
            _validate_task_supervisor_hold_state(
                status_value=status, currently_held=held, action=action,
            )
        assert exc.value.status_code == 409


def test_supervisor_intervention_reason_is_required_and_trimmed():
    from pydantic import ValidationError
    from app.schemas_core import TaskExecutionIntervention

    assert TaskExecutionIntervention(reason="  Review personnel authorization  ").reason == "Review personnel authorization"
    with pytest.raises(ValidationError):
        TaskExecutionIntervention(reason="  short  ")



def test_new_task_creation_requires_an_active_controlled_method_and_current_revision():
    from app.api.core import _validate_task_method_document_for_creation

    assert _validate_task_method_document_for_creation(
        document_status="active",
        task_version=None,
        template_version="REV-04",
        current_version="REV-04",
    ) == "REV-04"
    for status in ("obsolete", "draft", "withdrawn"):
        with pytest.raises(HTTPException) as exc:
            _validate_task_method_document_for_creation(
                document_status=status,
                task_version=None,
                template_version="REV-04",
                current_version="REV-04",
            )
        assert exc.value.status_code == 409
    with pytest.raises(HTTPException) as exc:
        _validate_task_method_document_for_creation(
            document_status="active",
            task_version="REV-03",
            template_version="REV-04",
            current_version="REV-04",
        )
    assert exc.value.status_code == 409



def test_task_creation_checks_controlled_method_before_optional_assignment():
    from pathlib import Path

    api = (Path(__file__).resolve().parents[1] / "app" / "api" / "core.py").read_text(encoding="utf-8")
    start = api.index("async def create_task(")
    end = api.index('@router.post("/tasks/{task_id}/reassign"', start)
    body = api[start:end]
    assert "_validate_task_method_document_for_creation(" in body
    assert body.index("_validate_task_method_document_for_creation(") < body.index("if payload.assigned_to is not None:")
    assert ".with_for_update()" in body
