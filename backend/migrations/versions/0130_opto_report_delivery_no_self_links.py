"""Reject self-referential report predecessor and delivery replacement links."""
from alembic import op
import sqlalchemy as sa

revision = "0130_opto_report_delivery_no_self_links"
down_revision = "0129_opto_revision_report_code_match"
branch_labels = None
depends_on = None

_REPORTS = "laboratory_optocoupler_reports"
_DELIVERIES = "laboratory_optocoupler_report_deliveries"
_CHECKS = (
    (_REPORTS, "ck_lab_opto_report_not_own_predecessor",
     "supersedes_report_id IS NULL OR supersedes_report_id != id",
     "supersedes_report_id"),
    (_DELIVERIES, "ck_lab_opto_delivery_not_own_replacement",
     "replaces_delivery_id IS NULL OR replaces_delivery_id != id",
     "replaces_delivery_id"),
)


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table, name, expression, column in _CHECKS:
        if table not in tables:
            raise RuntimeError(f"{table} table is missing")
        mismatch = bind.execute(sa.text(
            f"SELECT id FROM {table} WHERE {column} = id LIMIT 1"
        )).first()
        if mismatch:
            raise RuntimeError(
                f"{table} row {mismatch[0]} contains a self-reference; "
                "repair the chain before applying this migration"
            )
        existing = {item.get("name") for item in sa.inspect(bind).get_check_constraints(table)}
        if name not in existing:
            with op.batch_alter_table(table) as batch_op:
                batch_op.create_check_constraint(name, expression)


def downgrade() -> None:
    for table, name, _expression, _column in reversed(_CHECKS):
        existing = {item.get("name") for item in sa.inspect(op.get_bind()).get_check_constraints(table)}
        if name in existing:
            with op.batch_alter_table(table) as batch_op:
                batch_op.drop_constraint(name, type_="check")
