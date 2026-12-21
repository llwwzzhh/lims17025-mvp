from datetime import datetime, timezone
import pytest
from pydantic import ValidationError
from app.schemas_management_review_actions import ManagementReviewActionCreate, ManagementReviewActionUpdate

def test_management_review_action_requires_timezone_and_traceable_fields():
    payload=ManagementReviewActionCreate(review_id=1,action_code="MR-ACT-001",description="Validate the optocoupler reliability method and retain evidence.",owner_id=2,due_at=datetime(2026,12,31,tzinfo=timezone.utc))
    assert payload.review_id==1
    with pytest.raises(ValidationError):
        ManagementReviewActionCreate(review_id=1,action_code="MR-ACT-002",description="Validate the optocoupler reliability method and retain evidence.",owner_id=2,due_at=datetime(2026,12,31))

def test_management_review_action_rejects_boolean_ids():
    for field in ("review_id", "owner_id"):
        values = dict(
            review_id=1, action_code="MR-ACT-BOOL",
            description="Validate the optocoupler reliability method and retain evidence.",
            owner_id=2, due_at=datetime(2026, 12, 31, tzinfo=timezone.utc),
        )
        values[field] = True
        with pytest.raises(ValidationError):
            ManagementReviewActionCreate(**values)


def test_action_update_requires_evidence_only_when_completed():
    ManagementReviewActionUpdate(status="completed",completion_evidence="Approved validation protocol and raw evidence archived.")
    with pytest.raises(ValidationError):
        ManagementReviewActionUpdate(status="completed",completion_evidence="short")
    with pytest.raises(ValidationError):
        ManagementReviewActionUpdate(status="completed")
    with pytest.raises(ValidationError):
        ManagementReviewActionUpdate(status="done",completion_evidence="A sufficiently long evidence description.")

    in_progress = ManagementReviewActionUpdate(status="in_progress")
    assert in_progress.completion_evidence is None
    cancelled = ManagementReviewActionUpdate(status="cancelled",cancellation_reason="Management review action is no longer applicable after the approved scope change.")
    assert cancelled.cancellation_reason.startswith("Management review action")
    with pytest.raises(ValidationError):
        ManagementReviewActionUpdate(status="cancelled")
    with pytest.raises(ValidationError):
        ManagementReviewActionUpdate(status="cancelled",cancellation_reason="short")
    with pytest.raises(ValidationError):
        ManagementReviewActionUpdate(status="in_progress",cancellation_reason="Not applicable after scope change")


def test_management_review_action_and_parent_review_queries_are_locked():
    from sqlalchemy.dialects import postgresql
    from app.api.management_review_actions import (
        _locked_management_review_action_query,
        _locked_management_review_query,
    )

    for statement, table in (
        (_locked_management_review_action_query(4), "management_review_actions"),
        (_locked_management_review_query(2), "management_reviews"),
    ):
        sql=str(statement.compile(dialect=postgresql.dialect())).lower()
        assert "for update" in sql
        assert table in sql


def test_management_review_action_code_is_unique():
    from app.models.management_review_actions import ManagementReviewAction

    assert any(
        index.unique and "action_code" in index.columns
        for index in ManagementReviewAction.__table__.indexes
    )


def test_overdue_management_review_action_query_excludes_closed_actions_and_orders_by_due_date():
    from datetime import datetime, timezone
    from sqlalchemy.dialects import postgresql
    from app.api.management_review_actions import _overdue_management_review_actions_query

    now = datetime(2026, 12, 3, tzinfo=timezone.utc)
    sql = str(_overdue_management_review_actions_query(now).compile(
        dialect=postgresql.dialect()
    )).lower()
    assert "management_review_actions.status in" in sql
    assert "management_review_actions.due_at <" in sql
    assert "order by management_review_actions.due_at asc, management_review_actions.id asc" in sql
    assert "limit" in sql


def test_management_review_action_lifecycle_rejects_skipped_or_reopened_states():
    from fastapi import HTTPException
    from app.api.management_review_actions import _validate_management_review_action_transition

    _validate_management_review_action_transition("open", "in_progress")
    _validate_management_review_action_transition("open", "cancelled")
    _validate_management_review_action_transition("in_progress", "completed")
    _validate_management_review_action_transition("in_progress", "cancelled")
    for current, requested in (
        ("open", "completed"),
        ("completed", "in_progress"),
        ("completed", "cancelled"),
        ("cancelled", "in_progress"),
    ):
        with pytest.raises(HTTPException) as exc:
            _validate_management_review_action_transition(current, requested)
        assert exc.value.status_code == 409


def test_management_review_action_due_date_must_be_future_and_timezone_aware():
    from datetime import timedelta
    from fastapi import HTTPException
    from app.api.management_review_actions import _validate_management_review_action_due_at

    now = datetime(2026, 12, 9, 12, tzinfo=timezone.utc)
    _validate_management_review_action_due_at(now + timedelta(seconds=1), now=now)
    for due_at in (now, now - timedelta(seconds=1), now.replace(tzinfo=None)):
        with pytest.raises(HTTPException) as exc:
            _validate_management_review_action_due_at(due_at, now=now)
        assert exc.value.status_code == 422


def test_management_review_action_execution_requires_active_owner():
    from types import SimpleNamespace
    from fastapi import HTTPException
    from app.api.management_review_actions import _validate_management_review_action_owner_active

    class FakeDB:
        def __init__(self, users):
            self.users = users

        async def get(self, model, user_id, **kwargs):
            return self.users.get(user_id)

    import asyncio
    asyncio.run(_validate_management_review_action_owner_active(
        FakeDB({61: SimpleNamespace(is_active=True)}), 61
    ))
    for users in ({61: SimpleNamespace(is_active=False)}, {}):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(_validate_management_review_action_owner_active(FakeDB(users), 61))
        assert exc.value.status_code == 409

def test_management_review_action_model_insert_requires_approved_parent_and_clean_open_state():
    from types import SimpleNamespace
    from app.models.management_review_actions import _validate_action_insert

    now = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)
    class Connection:
        def __init__(self, status):
            self.status = status
        def execute(self, statement, params):
            assert params == {"review_id": 7}
            return self
        def scalar_one_or_none(self):
            return self.status

    action = SimpleNamespace(
        review_id=7, owner_id=8, created_by=9, status=None,
        action_code="MR-ACT-DB-01",
        description="Validate the updated optocoupler test method and retain records.",
        due_at=now.replace(day=20), created_at=None, updated_at=None,
        completion_evidence=None,
    )
    _validate_action_insert(None, Connection("approved"), action)
    assert action.status == "open"
    assert action.created_at.tzinfo is not None
    assert action.updated_at == action.created_at

    with pytest.raises(ValueError, match="approved review"):
        _validate_action_insert(None, Connection("draft"), action)
    for changes in (
        {"status": "completed"},
        {"owner_id": True},
        {"created_by": 0},
        {"description": "short"},
        {"due_at": now.replace(tzinfo=None)},
        {"completion_evidence": "forged completion"},
    ):
        candidate = SimpleNamespace(**(action.__dict__ | changes))
        with pytest.raises(ValueError):
            _validate_action_insert(None, Connection("approved"), candidate)


def test_management_review_action_model_update_rejects_identity_edits_and_skipped_states():
    from app.models.management_review_actions import ManagementReviewAction, _validate_action_update
    from sqlalchemy.orm.attributes import set_committed_value

    action = ManagementReviewAction()
    set_committed_value(action, "status", "open")
    action.status = "completed"
    action.completion_evidence = "Verified report, raw data and independent review record."
    action.updated_at = datetime.now(timezone.utc)
    with pytest.raises(ValueError, match="Invalid management review action lifecycle"):
        _validate_action_update(None, None, action)

    action = ManagementReviewAction()
    set_committed_value(action, "status", "in_progress")
    action.status = "completed"
    action.completion_evidence = "Verified report, raw data and independent review record."
    action.updated_at = datetime.now(timezone.utc)
    _validate_action_update(None, None, action)

    action = ManagementReviewAction()
    action.description = "Attempt to rewrite the approved action scope."
    with pytest.raises(ValueError, match="identity"):
        _validate_action_update(None, None, action)


def test_management_review_action_events_validate_transition_and_are_append_only():
    from types import SimpleNamespace
    from app.models.management_review_actions import (
        _validate_action_event_insert,
        _block_management_review_action_event_mutation,
        _block_management_review_action_event_delete,
        _block_action_mutation,
    )

    event = SimpleNamespace(
        action_id=1, actor_id=2, details={
            "from": "in_progress", "to": "completed",
            "evidence": "Verified evidence package and reviewed outcome.",
        }, event_type="status_changed", created_at=datetime.now(timezone.utc),
    )
    _validate_action_event_insert(None, None, event)
    event.details = {"from": "open", "to": "completed", "evidence": "Skipped"}
    with pytest.raises(ValueError, match="invalid lifecycle"):
        _validate_action_event_insert(None, None, event)
    event.details = {"from": "in_progress", "to": "cancelled", "cancellation_reason": "No"}
    with pytest.raises(ValueError, match="cancellation reason"):
        _validate_action_event_insert(None, None, event)
    with pytest.raises(ValueError, match="append-only"):
        _block_management_review_action_event_mutation(None, None, event)
    with pytest.raises(ValueError, match="append-only"):
        _block_management_review_action_event_delete(None, None, event)
    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_action_mutation(None, None, event)




def test_management_review_action_oversight_queries_are_aggregate_and_stable():
    from sqlalchemy.dialects import postgresql
    from app.api.management_review_actions import (
        _management_review_action_status_summary_query,
        _management_review_action_overdue_owner_query,
        _management_review_action_due_soon_query,
    )

    now = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
    status_sql = str(_management_review_action_status_summary_query().compile(
        dialect=postgresql.dialect()
    )).lower()
    overdue_sql = str(_management_review_action_overdue_owner_query(now).compile(
        dialect=postgresql.dialect()
    )).lower()
    due_soon_sql = str(_management_review_action_due_soon_query(
        now, now.replace(day=30)
    ).compile(dialect=postgresql.dialect())).lower()

    assert "count(management_review_actions.id)" in status_sql
    assert "group by management_review_actions.status" in status_sql
    assert "group by management_review_actions.owner_id" in overdue_sql
    assert "min(management_review_actions.due_at)" in overdue_sql
    assert "management_review_actions.status in" in overdue_sql
    assert "management_review_actions.due_at <" in overdue_sql
    assert "management_review_actions.due_at >=" in due_soon_sql
    assert "management_review_actions.due_at <=" in due_soon_sql



def test_management_review_action_pagination_uses_stable_order_and_matching_filters():
    from sqlalchemy.dialects import postgresql
    from app.api.management_review_actions import (
        _management_review_action_page_query,
        _management_review_action_overdue_page_query,
    )

    page, count = _management_review_action_page_query(
        limit=25, offset=50, review_id=9, status_filter="in_progress"
    )
    page_sql = str(page.compile(dialect=postgresql.dialect())).lower()
    count_sql = str(count.compile(dialect=postgresql.dialect())).lower()
    assert "order by management_review_actions.due_at asc, management_review_actions.id asc" in page_sql
    assert "limit" in page_sql and "offset" in page_sql
    assert "management_review_actions.review_id" in page_sql
    assert "management_review_actions.status" in page_sql
    assert "management_review_actions.review_id" in count_sql
    assert "management_review_actions.status" in count_sql

    now = datetime(2026, 12, 15, 12, tzinfo=timezone.utc)
    overdue_page, overdue_count = _management_review_action_overdue_page_query(
        now, limit=20, offset=40
    )
    overdue_sql = str(overdue_page.compile(dialect=postgresql.dialect())).lower()
    overdue_count_sql = str(overdue_count.compile(dialect=postgresql.dialect())).lower()
    assert "order by management_review_actions.due_at asc, management_review_actions.id asc" in overdue_sql
    assert "limit" in overdue_sql and "offset" in overdue_sql
    assert "management_review_actions.due_at <" in overdue_sql
    assert "management_review_actions.due_at <" in overdue_count_sql



def test_management_review_action_traceability_reconciles_immutable_event_history():
    from types import SimpleNamespace
    from app.api.management_review_actions import _build_management_review_action_traceability

    created_at = datetime(2026, 12, 1, tzinfo=timezone.utc)
    updated_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
    action = SimpleNamespace(
        id=71, action_code="MR-ACT-TRACE-71", review_id=8, owner_id=9,
        due_at=datetime(2026, 12, 31, tzinfo=timezone.utc),
        status="completed",
        completion_evidence="Validated method, reviewed raw data and archived approval evidence.",
    )
    events = [
        SimpleNamespace(
            id=1, event_type="created", details={"review_id": 8, "owner_id": 9},
            actor_id=10, created_at=created_at,
        ),
        SimpleNamespace(
            id=2, event_type="status_changed",
            details={
                "from": "open", "to": "in_progress", "evidence": None,
                "cancellation_reason": None,
            },
            actor_id=9, created_at=updated_at,
        ),
        SimpleNamespace(
            id=3, event_type="status_changed",
            details={
                "from": "in_progress", "to": "completed",
                "evidence": action.completion_evidence,
                "cancellation_reason": None,
            },
            actor_id=9, created_at=updated_at.replace(day=3),
        ),
    ]
    result = _build_management_review_action_traceability(action, events)
    assert result["traceability_status"] == "consistent"
    assert result["warnings"] == []
    assert result["event_count"] == 3
    assert result["events"][-1]["details"]["evidence"] == action.completion_evidence


def test_management_review_action_traceability_flags_missing_or_mismatched_events():
    from types import SimpleNamespace
    from app.api.management_review_actions import _build_management_review_action_traceability

    action = SimpleNamespace(
        id=72, action_code="MR-ACT-TRACE-72", review_id=8, owner_id=9,
        due_at=datetime(2026, 12, 31, tzinfo=timezone.utc),
        status="completed", completion_evidence="Evidence stored in current action row.",
    )
    result = _build_management_review_action_traceability(action, [])
    assert result["traceability_status"] == "attention_required"
    assert "created_event_missing_or_duplicated" in result["warnings"]
    assert "current_status_differs_from_event_history" in result["warnings"]
    assert "completion_evidence_differs_from_event_history" in result["warnings"]
