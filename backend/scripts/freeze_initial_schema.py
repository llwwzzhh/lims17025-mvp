#!/usr/bin/env python3
"""Generate the explicit 0001 Alembic revision from a pg_dump schema snapshot.

Triggered freeze generation from the verified CI snapshot artifact.

The input must be the schema-only dump produced by the 0001 migration itself.
This script deliberately excludes Alembic's own version table.
"""
from __future__ import annotations

import pathlib
import re
import shutil
import sys


def split_top_level(value: str) -> list[str]:
    parts, start, depth, quoted, i = [], 0, 0, False, 0
    while i < len(value):
        char = value[i]
        if char == "'":
            if quoted and i + 1 < len(value) and value[i + 1] == "'":
                i += 2
                continue
            quoted = not quoted
        elif not quoted:
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            elif char == "," and depth == 0:
                parts.append(value[start:i].strip())
                start = i + 1
        i += 1
    parts.append(value[start:].strip())
    return parts


def type_expression(value: str) -> str:
    value = value.strip().lower()
    match = re.fullmatch(r"character varying\((\d+)\)", value)
    if match:
        return f"sa.String(length={match.group(1)})"
    return {
        "integer": "sa.Integer()",
        "text": "sa.Text()",
        "timestamp with time zone": "sa.DateTime(timezone=True)",
        "json": "sa.JSON()",
        "boolean": "sa.Boolean()",
    }[value]


def column_expression(table: str, definition: str) -> str:
    match = re.match(r'("[^"]+"|[\w]+)\s+(.+)$', definition, re.S)
    if not match:
        raise ValueError(f"Cannot parse column in {table}: {definition}")
    name, rest = match.groups()
    name = name[1:-1].replace('""', '"') if name.startswith('"') else name
    type_match = re.match(
        r"(character varying\(\d+\)|timestamp with time zone|integer|text|json|boolean)(.*)$",
        rest, re.I | re.S,
    )
    if not type_match:
        raise ValueError(f"Unknown PostgreSQL type for {table}.{name}: {rest}")
    postgres_type, modifiers = type_match.groups()
    nullable = "NOT NULL" not in modifiers.upper()
    args = [repr(name), type_expression(postgres_type)]
    if name == "id":
        default = f"nextval('public.{table}_id_seq'::regclass)"
        args.append(f"server_default=sa.text({default!r})")
    else:
        default_match = re.search(r"DEFAULT\s+(.+?)(?=\s+NOT NULL|$)", modifiers, re.I | re.S)
        if default_match:
            default = default_match.group(1).strip()
            string_default = re.fullmatch(
                r"'((?:''|[^'])*)'::(?:character varying|text)", default, re.I
            )
            if string_default:
                default = repr(string_default.group(1).replace("''", "'"))
                args.append(f"server_default={default}")
            elif default.startswith("'") and default.endswith("'"):
                args.append(f"server_default={default!r}")
            else:
                args.append(f"server_default=sa.text({default!r})")
    args.append(f"nullable={nullable}")
    return "        sa.Column(" + ", ".join(args) + "),"


def generate(snapshot: pathlib.Path, migration: pathlib.Path) -> None:
    raw = snapshot.read_text(encoding="utf-8")
    raw = re.sub(r"(?m)^--.*$", "", raw)
    statements = [
        item.strip()
        for item in re.split(r";\s*(?:\n|$)", raw)
        if item.strip() and not item.strip().startswith("\\")
        and not item.strip().startswith(("SET ", "SELECT "))
    ]

    tables: dict[str, list[str]] = {}
    for statement in statements:
        match = re.match(r"CREATE TABLE public\.(\w+)\s*\((.*)\)\s*$", statement, re.S | re.I)
        if match:
            name, body = match.groups()
            if name != "alembic_version":
                tables[name] = split_top_level(body)

    constraints: dict[str, list[tuple[str, str]]] = {name: [] for name in tables}
    for statement in statements:
        match = re.match(
            r"ALTER TABLE ONLY public\.(\w+)\s+ADD CONSTRAINT (\w+) (.*)$",
            statement, re.S | re.I,
        )
        if match and match.group(1) in tables:
            constraints[match.group(1)].append((match.group(2), match.group(3).strip()))

    indexes: list[tuple[str, str, bool, str, str | None]] = []
    for statement in statements:
        match = re.match(
            r"CREATE (UNIQUE )?INDEX (\w+) ON public\.(\w+) USING btree \((.*?)\)(?: WHERE (.*))?$",
            statement, re.S | re.I,
        )
        if match:
            unique, name, table, columns, predicate = match.groups()
            if table in tables:
                indexes.append((table, name, bool(unique), columns.strip(), predicate))

    inline_checks: dict[str, list[tuple[str, str]]] = {name: [] for name in tables}
    for table, definitions in tables.items():
        for definition in definitions:
            match = re.match(r"CONSTRAINT\s+(\w+)\s+CHECK\s*\((.*)\)$", definition, re.S | re.I)
            if match:
                inline_checks[table].append((match.group(1), match.group(2)))

    dependencies = {name: set() for name in tables}
    for table, items in constraints.items():
        for _, definition in items:
            match = re.search(r"FOREIGN KEY \([^)]*\) REFERENCES public\.(\w+)\(", definition, re.I)
            if match and match.group(1) != table and match.group(1) in tables:
                dependencies[table].add(match.group(1))

    order: list[str] = []
    remaining = set(tables)
    while remaining:
        ready = sorted(name for name in remaining if dependencies[name].issubset(set(order)))
        if not ready:
            raise ValueError(f"Unresolved cyclic baseline foreign keys: {dependencies}")
        order.extend(ready)
        remaining.difference_update(ready)

    lines = [
        '"""Frozen initial PostgreSQL schema captured from the 0001 baseline database.',
        '',
        'This revision contains explicit DDL only. Later model changes belong in later',
        'Alembic revisions and must never be imported dynamically from ORM metadata.',
        '"""',
        "from alembic import op",
        "import sqlalchemy as sa",
        "",
        'revision = "0001_initial_schema"',
        "down_revision = None",
        "branch_labels = None",
        "depends_on = None",
        "",
        "",
        "def upgrade() -> None:",
    ]
    for table in order:
        if table != "user_roles":
            sequence = table + "_id_seq"
            lines.append(
                f"    op.execute(sa.schema.CreateSequence(sa.Sequence({sequence!r}, schema='public', data_type=sa.Integer())))"
            )
        lines.append("    op.create_table(")
        lines.append(f"        {table!r},")
        for definition in tables[table]:
            if definition.upper().startswith("CONSTRAINT "):
                continue
            lines.append(column_expression(table, definition))
        for name, expression in inline_checks[table]:
            lines.append(f"        sa.CheckConstraint({expression!r}, name={name!r}),")
        for name, definition in constraints[table]:
            upper = definition.upper()
            if upper.startswith("PRIMARY KEY"):
                columns = re.search(r"\((.*)\)", definition).group(1)
                args = ", ".join(repr(item.strip()) for item in columns.split(","))
                lines.append(f"        sa.PrimaryKeyConstraint({args}, name={name!r}),")
            elif upper.startswith("UNIQUE"):
                columns = re.search(r"\((.*)\)", definition).group(1)
                args = ", ".join(repr(item.strip()) for item in columns.split(","))
                lines.append(f"        sa.UniqueConstraint({args}, name={name!r}),")
            elif upper.startswith("CHECK"):
                expression = re.match(r"CHECK\s*\((.*)\)$", definition, re.S | re.I).group(1)
                lines.append(f"        sa.CheckConstraint({expression!r}, name={name!r}),")
            elif upper.startswith("FOREIGN KEY"):
                fk = re.match(
                    r"FOREIGN KEY \(([^)]+)\) REFERENCES public\.(\w+)\(([^)]+)\)(.*)$",
                    definition, re.I | re.S,
                )
                local, referenced_table, referenced_column, tail = fk.groups()
                options = ""
                if re.search(r"ON DELETE CASCADE", tail, re.I):
                    options = ", ondelete='CASCADE'"
                elif re.search(r"ON DELETE RESTRICT", tail, re.I):
                    options = ", ondelete='RESTRICT'"
                lines.append(
                    f"        sa.ForeignKeyConstraint([{local.strip()!r}], "
                    f"[{(referenced_table + '.' + referenced_column.strip())!r}], "
                    f"name={name!r}{options}),"
                )
            else:
                raise ValueError(f"Unsupported constraint {table}.{name}: {definition}")
        lines.append("    )")
        if table != "user_roles":
            sequence = table + "_id_seq"
            lines.append(
                f"    op.execute(sa.text({'ALTER SEQUENCE public.' + sequence + ' OWNED BY public.' + table + '.id'!r}))"
            )

    for table, name, unique, columns, predicate in indexes:
        expressions = []
        for column in split_top_level(columns):
            if re.search(r"\s+(ASC|DESC)(?:\s|$)", column, re.I):
                expressions.append(f"sa.text({column!r})")
            else:
                expressions.append(repr(column))
        suffix = f", postgresql_where=sa.text({predicate!r})" if predicate else ""
        lines.append(
            f"    op.create_index({name!r}, {table!r}, [{', '.join(expressions)}], "
            f"unique={unique}{suffix})"
        )

    lines.extend(["", "", "def downgrade() -> None:"])
    for table in reversed(order):
        lines.append(f"    op.drop_table({table!r})")
    migration.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: freeze_initial_schema.py SNAPSHOT.sql OUTPUT.py")
    source, destination = map(pathlib.Path, sys.argv[1:])
    generate(source, destination)
