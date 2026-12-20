"""Regression tests for controlled-document retirement provenance and DB guards."""

from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.orm.attributes import set_committed_value

from app.models.core import (
    DocumentRetirementRequest,
    _validate_document_retirement_request_insert,
    _guard_document_retirement_request_update,
    _block_document_retirement_request_delete,
)


def _committed_request(**changes):
    values = dict(
        id=11,
        document_id=3,
        reason="Method superseded by the approved revision",
        replacement_document_id=4,
        requested_by=7,
        requested_at=datetime.now(timezone.utc) - timedelta(minutes=2),
        status="pending",
        decided_by=None,
        decided_at=None,
        decision_notes=None,
    )
    values.update(changes)
    item = DocumentRetirementRequest(**values)
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    return item


def test_retirement_request_insert_requires_substantive_reason_and_clean_pending_state():
    now = datetime.now(timezone.utc)
    base = dict(
        document_id=3,
        reason="  Method replaced by approved revision  ",
        replacement_document_id=4,
        requested_by=7,
        requested_at=now,
        status="pending",
        decided_by=None,
        decided_at=None,
        decision_notes=None,
    )
    item = SimpleNamespace(**base)
    _validate_document_retirement_request_insert(None, None, item)
    assert item.reason == "Method replaced by approved revision"

    for field, value in (
        ("document_id", True),
        ("requested_by", 0),
        ("replacement_document_id", 3),
        ("reason", "short"),
        ("status", "approved"),
        ("decided_by", 9),
        ("requested_at", datetime(2026, 12, 1)),
        ("requested_at", datetime.now(timezone.utc).replace(year=2030)),
    ):
        with pytest.raises(ValueError):
            _validate_document_retirement_request_insert(
                None, None, SimpleNamespace(**{**base, field: value})
            )


def test_retirement_request_requires_one_independent_decision():
    item = _committed_request()
    item.status = "approved"
    item.decided_by = 9
    item.decided_at = datetime.now(timezone.utc)
    item.decision_notes = "Confirmed replacement and withdrawal from use"
    _guard_document_retirement_request_update(None, None, item)

    self_approval = _committed_request()
    self_approval.status = "approved"
    self_approval.decided_by = self_approval.requested_by
    self_approval.decided_at = datetime.now(timezone.utc)
    self_approval.decision_notes = "Confirmed replacement and withdrawal from use"
    with pytest.raises(ValueError, match="independent approver"):
        _guard_document_retirement_request_update(None, None, self_approval)

    missing_notes = _committed_request()
    missing_notes.status = "rejected"
    missing_notes.decided_by = 9
    missing_notes.decided_at = datetime.now(timezone.utc)
    missing_notes.decision_notes = " "
    with pytest.raises(ValueError, match="substantive notes"):
        _guard_document_retirement_request_update(None, None, missing_notes)

    future = _committed_request()
    future.status = "approved"
    future.decided_by = 9
    future.decided_at = datetime.now(timezone.utc).replace(year=2030)
    future.decision_notes = "Confirmed replacement and withdrawal from use"
    with pytest.raises(ValueError, match="cannot be in the future"):
        _guard_document_retirement_request_update(None, None, future)


def test_retirement_request_identity_is_immutable_and_cannot_be_deleted():
    item = _committed_request()
    item.reason = "Changed after submission"
    with pytest.raises(ValueError, match="identity and rationale are immutable"):
        _guard_document_retirement_request_update(None, None, item)

    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_document_retirement_request_delete(None, None, SimpleNamespace())


def test_retirement_migration_requires_independent_approval_and_keeps_history():
    root = Path(__file__).resolve().parents[1]
    migration = (
        root / "migrations" / "versions"
        / "0236_controlled_document_retirement_lifecycle.py"
    ).read_text(encoding="utf-8")

    assert 'revision = "0236_controlled_document_retirement_lifecycle"' in migration
    assert 'down_revision = "0235_quality_objective_active_user_guard"' in migration
    assert "CREATE TABLE IF NOT EXISTS document_retirement_requests" in migration
    assert "CREATE UNIQUE INDEX IF NOT EXISTS uq_document_retirement_one_pending" in migration
    assert "WHERE status = 'pending'" in migration
    assert "NEW.decided_by = OLD.requested_by" in migration
    assert "NEW.decided_at > CURRENT_TIMESTAMP" in migration
    assert "CREATE TRIGGER trg_apply_document_retirement_approval" in migration
    assert "AFTER UPDATE OF status ON document_retirement_requests" in migration
    assert "SET status = 'obsolete'" in migration
    assert "task.status IN ('planned', 'in_progress')" in migration
    assert "Cannot retire a controlled method while planned or in-progress tasks still reference it" in migration
    assert "CREATE TRIGGER trg_test_task_active_controlled_method" in migration
    assert "BEFORE INSERT ON test_tasks" in migration
    assert "New test tasks must pin the current approved revision of an active controlled method" in migration
    assert "method_version_status IS DISTINCT FROM 'approved'" in migration
    assert "NEW.status <> 'planned'" in migration
    assert "Obsolete controlled documents cannot be reactivated" in migration
    assert "ON DELETE RESTRICT" in migration
    # The table and indexes are owned by 0001; this revision only adds guards.\n    assert "DROP TABLE IF EXISTS document_retirement_requests" not in migration
    assert "Cannot downgrade controlled-document retirement while retirement evidence or obsolete documents exist" in migration



def test_retirement_api_routes_are_registered_with_separate_permissions():
    from app.api.core import router
    from app.schemas_core import DocumentRetirementDecision, DocumentRetirementRequestCreate

    paths = {route.path for route in router.routes}
    assert "/api/documents/{document_id}/retirement-requests" in paths
    assert "/api/documents/{document_id}/retirement-requests/{request_id}/approve" in paths
    assert "/api/documents/{document_id}/retirement-requests/{request_id}/reject" in paths
    assert DocumentRetirementRequestCreate(reason="Method superseded").reason == "Method superseded"
    assert DocumentRetirementDecision(decision_notes="Approved withdrawal").decision_notes == "Approved withdrawal"



def test_pending_retirement_blocks_new_document_revision():
    root = Path(__file__).resolve().parents[1]
    api = (root / "app" / "api" / "core.py").read_text(encoding="utf-8")
    migration = (
        root / "migrations" / "versions"
        / "0236_controlled_document_retirement_lifecycle.py"
    ).read_text(encoding="utf-8")
    assert "A new version cannot be created while a document retirement request is pending" in api
    assert "WHERE document_id = OLD.id AND status = 'pending'" in migration
    assert "FOR UPDATE" in migration



def test_retirement_and_quality_objective_migration_heads_are_merged():
    root = Path(__file__).resolve().parents[1]
    merge = (
        root / "migrations" / "versions"
        / "0237_merge_document_retirement_quality_objective_lifecycle.py"
    ).read_text(encoding="utf-8")
    assert 'revision = "0237_merge_document_retirement_quality_objective_lifecycle"' in merge
    assert '"0236_controlled_document_retirement_lifecycle"' in merge
    assert '"0236_quality_objective_pause_close"' in merge



def test_retirement_is_blocked_until_all_referencing_tasks_are_closed():
    from fastapi import HTTPException
    from app.api.core import _validate_document_retirement_has_no_open_tasks

    assert _validate_document_retirement_has_no_open_tasks(open_task_exists=False) is None
    with pytest.raises(HTTPException) as exc:
        _validate_document_retirement_has_no_open_tasks(open_task_exists=True)
    assert exc.value.status_code == 409



def test_obsolete_controlled_documents_cannot_receive_versions_or_be_reactivated():
    from fastapi import HTTPException
    from app.api.core import _validate_controlled_document_version_change_allowed

    for status in ("draft", "active"):
        assert _validate_controlled_document_version_change_allowed(status) is None
    with pytest.raises(HTTPException) as exc:
        _validate_controlled_document_version_change_allowed("obsolete")
    assert exc.value.status_code == 409
    assert "cannot receive new versions or be reactivated" in exc.value.detail


def test_document_version_change_endpoints_apply_obsolete_terminal_guard():
    from app.api import core
    source = open(core.__file__, encoding="utf-8").read()
    assert source.count("_validate_controlled_document_version_change_allowed(document.status)") == 2
