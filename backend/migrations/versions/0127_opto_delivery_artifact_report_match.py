"""Require report artifacts to match the report on their delivery record."""
from alembic import op
import sqlalchemy as sa

revision = "0127_opto_delivery_artifact_report_match"
down_revision = "0126_opto_notice_type_unique"
branch_labels = None
depends_on = None

_PARENT = "laboratory_optocoupler_report_deliveries"
_PARENT_UNIQUE = "uq_lab_opto_delivery_id_report"
_CHILDREN = (
    ("laboratory_optocoupler_report_artifacts", "fk_lab_opto_artifact_delivery_report"),
    ("laboratory_optocoupler_legacy_delivery_artifacts", "fk_lab_opto_legacy_artifact_delivery_report"),
)


def _assert_existing_links_match() -> None:
    bind = op.get_bind()
    for table, label in (
        ("laboratory_optocoupler_report_artifacts", "system archive"),
        ("laboratory_optocoupler_legacy_delivery_artifacts", "legacy archive"),
    ):
        if table not in sa.inspect(bind).get_table_names():
            raise RuntimeError(f"{table} table is missing")
        mismatch = bind.execute(sa.text(
            f"SELECT child.id FROM {table} AS child "
            f"JOIN {_PARENT} AS delivery ON delivery.id = child.delivery_id "
            "WHERE delivery.report_id != child.report_id LIMIT 1"
        )).first()
        if mismatch:
            raise RuntimeError(
                f"{label} record {mismatch[0]} points to a different report than its delivery; "
                "repair the data before applying this migration"
            )


def upgrade() -> None:
    _assert_existing_links_match()
    inspector = sa.inspect(op.get_bind())
    parent_uniques = inspector.get_unique_constraints(_PARENT)
    if not any(item.get("column_names") == ["id", "report_id"] for item in parent_uniques):
        with op.batch_alter_table(_PARENT) as batch_op:
            batch_op.create_unique_constraint(_PARENT_UNIQUE, ["id", "report_id"])

    for table, constraint_name in _CHILDREN:
        foreign_keys = sa.inspect(op.get_bind()).get_foreign_keys(table)
        if any(item.get("constrained_columns") == ["delivery_id", "report_id"] for item in foreign_keys):
            continue
        with op.batch_alter_table(table) as batch_op:
            batch_op.create_foreign_key(
                constraint_name, _PARENT, ["delivery_id", "report_id"], ["id", "report_id"],
                ondelete="RESTRICT",
            )


def downgrade() -> None:
    for table, constraint_name in reversed(_CHILDREN):
        foreign_keys = sa.inspect(op.get_bind()).get_foreign_keys(table)
        existing = next((item for item in foreign_keys
                         if item.get("name") == constraint_name), None)
        if existing is not None:
            with op.batch_alter_table(table) as batch_op:
                batch_op.drop_constraint(constraint_name, type_="foreignkey")
    parent_uniques = sa.inspect(op.get_bind()).get_unique_constraints(_PARENT)
    existing_parent = next((item for item in parent_uniques
                             if item.get("name") == _PARENT_UNIQUE), None)
    if existing_parent is not None:
        with op.batch_alter_table(_PARENT) as batch_op:
            batch_op.drop_constraint(_PARENT_UNIQUE, type_="unique")
