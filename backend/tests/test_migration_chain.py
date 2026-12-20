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



EXPECTED_BASELINE_TABLES = {
    "audit_logs", "contracts", "controlled_documents", "customers",
    "data_corrections", "document_retirement_requests", "document_versions",
    "equipment", "nonconformities", "raw_data_records", "reports", "roles",
    "sample_events", "samples", "system_validation_records", "test_tasks",
    "test_templates", "user_roles", "users", "workflow_reviews",
}


def _baseline_snapshot():
    import re

    path = Path(__file__).resolve().parent / "fixtures" / "0001_initial_schema.sql"
    sql = path.read_text(encoding="utf-8")
    tables = {
        match.group(1): match.group(2)
        for match in re.finditer(
            r"CREATE TABLE public\.(\w+)\s*\((.*?)\n\);",
            sql,
            re.S,
        )
        if match.group(1) != "alembic_version"
    }
    return sql, tables


def _split_sql_items(value):
    items, start, depth, quoted, index = [], 0, 0, False, 0
    while index < len(value):
        char = value[index]
        if char == "'":
            if quoted and index + 1 < len(value) and value[index + 1] == "'":
                index += 2
                continue
            quoted = not quoted
        elif not quoted:
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            elif char == "," and depth == 0:
                items.append(value[start:index].strip())
                start = index + 1
        index += 1
    items.append(value[start:].strip())
    return items


def _op_calls(tree, operation):
    import ast

    return [
        node for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "op"
        and node.func.attr == operation
    ]


def test_0001_is_a_frozen_explicit_baseline_with_exact_table_and_column_snapshot():
    import ast
    import re

    migration_path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0001_initial_schema.py"
    tree = ast.parse(migration_path.read_text(encoding="utf-8"))
    sql, snapshot_tables = _baseline_snapshot()
    assert set(snapshot_tables) == EXPECTED_BASELINE_TABLES

    create_calls = _op_calls(tree, "create_table")
    created = {
        call.args[0].value: call
        for call in create_calls
        if call.args and isinstance(call.args[0], ast.Constant)
    }
    assert set(created) == EXPECTED_BASELINE_TABLES

    for table, body in snapshot_tables.items():
        snapshot_columns = {
            re.match(r'(?:"([^"]+)"|([A-Za-z_][A-Za-z0-9_]*))\s+', item).group(1)
            or re.match(r'(?:"([^"]+)"|([A-Za-z_][A-Za-z0-9_]*))\s+', item).group(2)
            for item in _split_sql_items(body)
            if not item.upper().startswith("CONSTRAINT ")
        }
        migration_columns = {
            node.args[0].value
            for node in created[table].args[1:]
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "Column"
            and node.args
            and isinstance(node.args[0], ast.Constant)
        }
        assert migration_columns == snapshot_columns, (
            f"{table} columns differ from the captured PostgreSQL 0001 snapshot: "
            f"missing={sorted(snapshot_columns - migration_columns)}, "
            f"extra={sorted(migration_columns - snapshot_columns)}"
        )

    assert not any(
        isinstance(node, ast.Attribute)
        and node.attr in {"create_all", "drop_all"}
        for node in ast.walk(tree)
    )
    assert not any(
        isinstance(node, ast.Name) and node.id in {"Base", "POST_BASELINE_TABLES"}
        for node in ast.walk(tree)
    )


def test_0001_snapshot_constraints_foreign_keys_and_indexes_are_complete():
    import ast
    import re

    migration_path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0001_initial_schema.py"
    tree = ast.parse(migration_path.read_text(encoding="utf-8"))
    sql, snapshot_tables = _baseline_snapshot()

    snapshot_constraints = set()
    snapshot_foreign_keys = set()
    for table, body in snapshot_tables.items():
        for item in _split_sql_items(body):
            match = re.match(r"CONSTRAINT\s+(\w+)\s+CHECK", item, re.I)
            if match:
                snapshot_constraints.add((table, match.group(1)))
    for match in re.finditer(
        r"ALTER TABLE ONLY public\.(\w+)\s+ADD CONSTRAINT (\w+) (.*?);",
        sql,
        re.S | re.I,
    ):
        table, name, definition = match.groups()
        if table not in snapshot_tables:
            continue
        snapshot_constraints.add((table, name))
        fk = re.match(
            r"FOREIGN KEY \(([^)]+)\) REFERENCES public\.(\w+)\(([^)]+)\)",
            definition.strip(),
            re.I,
        )
        if fk:
            local, target_table, target_column = fk.groups()
            snapshot_foreign_keys.add((table, name, local.strip(), target_table, target_column.strip()))

    migration_constraints = set()
    migration_foreign_keys = set()
    for call in _op_calls(tree, "create_table"):
        table = call.args[0].value
        for node in call.args[1:]:
            if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
                continue
            kind = node.func.attr
            if kind not in {"PrimaryKeyConstraint", "UniqueConstraint", "ForeignKeyConstraint", "CheckConstraint"}:
                continue
            name = next((kw.value.value for kw in node.keywords if kw.arg == "name" and isinstance(kw.value, ast.Constant)), None)
            assert name
            migration_constraints.add((table, name))
            if kind == "ForeignKeyConstraint":
                local = node.args[0].elts[0].value
                target = node.args[1].elts[0].value
                target_table, target_column = target.split(".", 1)
                migration_foreign_keys.add((table, name, local, target_table, target_column))

    assert migration_constraints == snapshot_constraints
    assert migration_foreign_keys == snapshot_foreign_keys

    check_expressions = {
        node.keywords[0].value.value: node.args[0].value
        for call in _op_calls(tree, "create_table")
        for node in call.args[1:]
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "CheckConstraint"
        and node.args
        and node.keywords
        and node.keywords[0].arg == "name"
    }
    assert "length(btrim(reason)) >= 10" in check_expressions["ck_document_retirement_request_reason"]
    assert "replacement_document_id <> document_id" in check_expressions["ck_document_retirement_not_self_replacement"]
    assert all(
        value in check_expressions["ck_document_retirement_request_status"]
        for value in ("pending", "approved", "rejected")
    )
    assert all(
        value in check_expressions["ck_document_retirement_decision_pair"]
        for value in ("decided_by IS NULL", "decided_at IS NULL", "decided_by IS NOT NULL", "decided_at IS NOT NULL")
    )

    snapshot_indexes = {
        match.group(1)
        for match in re.finditer(
            r"CREATE (?:UNIQUE )?INDEX (\w+) ON public\.(\w+) ",
            sql,
            re.I,
        )
        if match.group(2) in snapshot_tables
    }
    migration_indexes = {
        call.args[0].value
        for call in _op_calls(tree, "create_index")
        if call.args and isinstance(call.args[0], ast.Constant)
    }
    assert migration_indexes == snapshot_indexes


def test_0001_key_schema_contracts_and_cyclic_reference_order_are_explicit():
    import ast

    migration_path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0001_initial_schema.py"
    tree = ast.parse(migration_path.read_text(encoding="utf-8"))
    sql, snapshot_tables = _baseline_snapshot()
    required_columns = {
        "contracts": {"customer_id", "scope", "method_requirements", "review_status"},
        "samples": {"customer_id", "contract_id", "sample_code", "receipt_status"},
        "test_tasks": {"sample_id", "template_id", "equipment_id", "status"},
        "raw_data_records": {"task_id", "sample_id", "values", "source_sha256", "values_sha256"},
        "reports": {"task_id", "version", "content", "superseded_by_report_id"},
        "nonconformities": {"task_id", "sample_id", "report_id", "status"},
    }
    for table, expected in required_columns.items():
        actual = {
            re_match.group(1) or re_match.group(2)
            for item in _split_sql_items(snapshot_tables[table])
            if (re_match := __import__("re").match(r'(?:"([^"]+)"|([A-Za-z_][A-Za-z0-9_]*))\s+', item))
            and not item.upper().startswith("CONSTRAINT ")
        }
        assert expected <= actual

    upgrade = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "upgrade")
    create_order = [
        call.args[0].value for call in _op_calls(upgrade, "create_table")
        if call.args and isinstance(call.args[0], ast.Constant)
    ]
    position = {name: index for index, name in enumerate(create_order)}
    for match in __import__("re").finditer(
        r"ALTER TABLE ONLY public\.(\w+)\s+ADD CONSTRAINT \w+ FOREIGN KEY \([^)]+\) REFERENCES public\.(\w+)\(",
        sql,
        __import__("re").I,
    ):
        source, target = match.groups()
        if source != target and source in position and target in position:
            assert position[target] < position[source], f"FK dependency order invalid: {source} -> {target}"

    downgrade = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "downgrade")
    drop_order = [
        call.args[0].value for call in _op_calls(downgrade, "drop_table")
        if call.args and isinstance(call.args[0], ast.Constant)
    ]
    assert drop_order == list(reversed(create_order))
    assert len(_op_calls(upgrade, "create_index")) == 47
    assert len(_op_calls(upgrade, "create_table")) == 20


def test_0001_sequences_are_created_and_owned_by_their_primary_key_tables():
    import ast

    migration_path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0001_initial_schema.py"
    tree = ast.parse(migration_path.read_text(encoding="utf-8"))
    upgrade = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "upgrade")
    source = migration_path.read_text(encoding="utf-8")
    assert source.count("CreateSequence(sa.Sequence(") == 19
    assert source.count("data_type=sa.Integer()") == 19
    assert source.count("OWNED BY public.") == 19
    assert "Base.metadata" not in source
    assert "POST_BASELINE_TABLES" not in source
