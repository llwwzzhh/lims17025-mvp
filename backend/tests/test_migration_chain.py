"""Guard the Alembic revision graph against disconnected or ambiguous history."""

from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory


def _script_directory() -> ScriptDirectory:
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    return ScriptDirectory.from_config(config)


def test_migration_history_has_exactly_one_head():
    assert len(_script_directory().get_heads()) == 1


def test_every_migration_parent_resolves_inside_the_revision_graph():
    scripts = _script_directory()
    revisions = {revision.revision: revision for revision in scripts.walk_revisions()}
    assert revisions
    for revision in revisions.values():
        parents = revision.down_revision
        if parents is None:
            continue
        parent_ids = (parents,) if isinstance(parents, str) else parents
        assert parent_ids
        for parent_id in parent_ids:
            assert parent_id in revisions, (
                f"Migration {revision.revision} references missing parent {parent_id}"
            )

def test_post_baseline_tables_are_excluded_from_dynamic_bootstrap_creation():
    import ast

    migration_dir = Path(__file__).resolve().parents[1] / "migrations" / "versions"
    baseline_path = migration_dir / "0001_initial_schema.py"
    baseline_tree = ast.parse(baseline_path.read_text(encoding="utf-8"))
    assignment = next(
        node for node in baseline_tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "POST_BASELINE_TABLES" for target in node.targets)
    )
    excluded = set(ast.literal_eval(assignment.value))
    assert "test_tasks" in excluded
    task_table = next(
        node for node in ast.walk(baseline_tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "op"
        and node.func.attr == "create_table"
        and node.args and isinstance(node.args[0], ast.Constant)
        and node.args[0].value == "test_tasks"
    )
    task_columns = {
        node.args[0].value for node in task_table.args[1:]
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "Column"
        and node.args and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
    }
    assert not task_columns.intersection({
        "external_provider_id", "external_due_at", "completion_evidence",
        "cancelled_at", "cancellation_reason",
    })
    created_by_later_revisions = set()
    for migration_path in migration_dir.glob("*.py"):
        if migration_path == baseline_path or migration_path.name == "__init__.py":
            continue
        tree = ast.parse(migration_path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "op"
                and node.func.attr == "create_table"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                created_by_later_revisions.add(node.args[0].value)
    missing = created_by_later_revisions - excluded
    assert not missing, (
        "Tables created by later revisions must be excluded from the dynamic bootstrap baseline: "
        + ", ".join(sorted(missing))
    )


def test_task_table_is_dropped_after_baseline_dependents():
    import ast

    migration_path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0001_initial_schema.py"
    tree = ast.parse(migration_path.read_text(encoding="utf-8"))
    downgrade = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "downgrade")
    calls = [
        node.func.attr for node in ast.walk(downgrade)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
    ]
    drop_task = next(i for i, node in enumerate(ast.walk(downgrade))
                     if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                     and node.func.attr == "drop_table" and node.args
                     and isinstance(node.args[0], ast.Constant) and node.args[0].value == "test_tasks")
    drop_all = next(i for i, node in enumerate(ast.walk(downgrade))
                    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "drop_all")
    assert drop_all < drop_task
