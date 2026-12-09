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
