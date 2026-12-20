"""Bootstrap administrator creation must never bypass Alembic migrations."""

import ast
from pathlib import Path

import pytest

from app.bootstrap_admin import require_current_migration_revision


def test_bootstrap_admin_accepts_only_the_current_migration_head():
    require_current_migration_revision("0240_current_head", "0240_current_head")


@pytest.mark.parametrize("current_revision", [None, "", "0001_initial_schema", "stale_revision"])
def test_bootstrap_admin_rejects_missing_or_stale_migration_revision(current_revision):
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        require_current_migration_revision(current_revision, "0240_current_head")


def test_bootstrap_admin_does_not_create_or_mutate_schema():
    source_path = Path(__file__).resolve().parents[1] / "app" / "bootstrap_admin.py"
    tree = ast.parse(source_path.read_text(encoding="utf-8"))
    schema_creation_calls = [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in {"create_all", "create_table"}
    ]
    assert schema_creation_calls == []
