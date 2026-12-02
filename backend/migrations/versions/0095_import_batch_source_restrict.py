"""Protect raw import-batch source files from deletion through test-record links."""
from alembic import op
import sqlalchemy as sa

revision = "0095_import_batch_source_restrict"
down_revision = "0094_opto_report_history_restrict"
branch_labels = None
depends_on = None


def _replace_fk(ondelete: str | None) -> None:
    table = "laboratory_optocoupler_test_records"
    parent = "laboratory_optocoupler_import_batches"
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names() or parent not in inspector.get_table_names():
        raise RuntimeError(f"{table} or referenced table {parent} is missing")
    existing = [
        fk for fk in inspector.get_foreign_keys(table)
        if fk.get("constrained_columns") == ["import_batch_id"] and fk.get("referred_table") == parent
    ]
    if len(existing) == 1 and (existing[0].get("options") or {}).get("ondelete") == ondelete:
        return
    for fk in existing:
        if not fk.get("name"):
            raise RuntimeError("Import batch foreign key has no discoverable name")
        op.drop_constraint(fk["name"], table, type_="foreignkey")
    op.create_foreign_key(None, table, parent, ["import_batch_id"], ["id"], ondelete=ondelete)


def upgrade():
    _replace_fk("RESTRICT")


def downgrade():
    _replace_fk(None)
