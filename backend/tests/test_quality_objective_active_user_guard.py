"""Regression tests for active-user provenance in quality objectives."""
from pathlib import Path


def test_quality_objective_active_user_migration_guards_owner_creator_and_approver():
    root = Path(__file__).resolve().parents[1]
    migration = (
        root / "migrations" / "versions"
        / "0235_quality_objective_active_user_guard.py"
    ).read_text(encoding="utf-8")

    assert 'revision = "0235_quality_objective_active_user_guard"' in migration
    assert 'down_revision = "0234_quality_objective_approval_lifecycle"' in migration
    assert "NEW.owner_id AND is_active = TRUE" in migration
    assert "NEW.created_by AND is_active = TRUE" in migration
    assert "NEW.approved_by AND is_active = TRUE" in migration
    assert "TG_OP = 'INSERT' OR NEW.owner_id IS DISTINCT FROM OLD.owner_id" in migration
    assert "TG_OP = 'INSERT' OR NEW.created_by IS DISTINCT FROM OLD.created_by" in migration
    assert "NEW.approved_by IS DISTINCT FROM OLD.approved_by" in migration
    assert "BEFORE INSERT OR UPDATE ON quality_objectives" in migration
    assert "Quality objective owner must be an active user" in migration
    assert "Quality objective creator must be an active user" in migration
    assert "Quality objective approver must be an active user" in migration
    assert "DROP TRIGGER IF EXISTS trg_quality_objective_active_users" in migration
    assert "DROP FUNCTION IF EXISTS guard_quality_objective_active_users()" in migration
