"""Regression tests for controlled quality objective pause and closure."""
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError


def _approved_objective():
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.quality_objectives import QualityObjective

    now = datetime.now(timezone.utc)
    item = QualityObjective(
        id=901,
        objective_code="QO-LIFECYCLE-901",
        title="Optocoupler quality objective",
        description="Monitor quality performance for the independent optocoupler laboratory.",
        metric_name="Report on-time rate",
        unit="%",
        target_operator="gte",
        target_value=95.0,
        measurement_frequency="monthly",
        data_source="Controlled report delivery ledger",
        owner_id=3,
        period_start=now,
        period_end=now + timedelta(days=365),
        status="active",
        approved_by=8,
        approved_at=now,
        created_by=7,
        created_at=now,
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    return item


def test_quality_objective_allows_only_status_only_pause_and_close_transitions():
    from app.models.quality_objectives import _guard_quality_objective_update

    for old_status, new_status in (
        ("active", "paused"),
        ("active", "closed"),
        ("paused", "closed"),
    ):
        item = _approved_objective()
        item.status = old_status
        # Establish the prior state as loaded, then exercise the ORM update guard.
        from sqlalchemy.orm.attributes import set_committed_value
        set_committed_value(item, "status", old_status)
        item.status = new_status
        _guard_quality_objective_update(None, None, item)

    for old_status, new_status in (
        ("paused", "active"),
        ("closed", "active"),
        ("closed", "paused"),
        ("draft", "paused"),
    ):
        item = _approved_objective()
        from sqlalchemy.orm.attributes import set_committed_value
        set_committed_value(item, "status", old_status)
        item.status = new_status
        with pytest.raises(ValueError, match="controlled pause"):
            _guard_quality_objective_update(None, None, item)


def test_quality_objective_pause_close_cannot_change_definition_or_approval_provenance():
    from app.models.quality_objectives import _guard_quality_objective_update

    item = _approved_objective()
    item.status = "paused"
    item.title = "Tampered objective title"
    with pytest.raises(ValueError, match="controlled pause"):
        _guard_quality_objective_update(None, None, item)

    item = _approved_objective()
    item.status = "closed"
    item.approved_by = 9
    with pytest.raises(ValueError, match="controlled pause"):
        _guard_quality_objective_update(None, None, item)


def test_quality_objective_lifecycle_action_requires_substantive_reason():
    from app.schemas_quality_objectives import QualityObjectiveLifecycleAction

    QualityObjectiveLifecycleAction(rationale="暂停原因已评估，等待设备校准和资源条件恢复后再另行建立受控目标。")
    with pytest.raises(ValidationError):
        QualityObjectiveLifecycleAction(rationale="暂停")


def test_quality_objective_pause_close_api_and_database_guard_are_audited_and_controlled():
    root = Path(__file__).resolve().parents[1]
    migration = (
        root / "migrations" / "versions"
        / "0236_quality_objective_pause_close.py"
    ).read_text(encoding="utf-8")
    api = (root / "app" / "api" / "quality_objectives.py").read_text(encoding="utf-8")

    assert 'revision = "0236_quality_objective_pause_close"' in migration
    assert 'down_revision = "0235_quality_objective_active_user_guard"' in migration
    assert "OLD.status = 'active' AND NEW.status IN ('paused', 'closed')" in migration
    assert "OLD.status = 'paused' AND NEW.status = 'closed'" in migration
    assert "NEW.approved_by IS NOT DISTINCT FROM OLD.approved_by" in migration
    assert "NEW.approved_at IS NOT DISTINCT FROM OLD.approved_at" in migration
    assert "@router.post(\"/{objective_id}/pause\"" in api
    assert "@router.post(\"/{objective_id}/close\"" in api
    assert '"rationale": rationale' in api
    assert 'action=f"quality.objective.{target_status}"' in api
