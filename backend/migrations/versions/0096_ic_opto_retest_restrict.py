"""Prevent deletion of original or retest semiconductor optocoupler observations."""
from alembic import op
import sqlalchemy as sa

revision = "0096_ic_opto_retest_restrict"
down_revision = "0095_import_batch_source_restrict"
branch_labels = None
depends_on = None


def _replace_fk(column: str, ondelete: str | None) -> None:
    table = "ic_optocoupler_retests"
    parent = "ic_optocoupler_test_records"
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names() or parent not in inspector.get_table_names():
        raise RuntimeError(f"{table} or referenced table {parent} is missing")
    existing = [
        fk for fk in inspector.get_foreign_keys(table)
        if fk.get("constrained_columns") == [column] and fk.get("referred_table") == parent
    ]
    if len(existing) == 1 and (existing[0].get("options") or {}).get("ondelete") == ondelete:
        return
    for fk in existing:
        if not fk.get("name"):
            raise RuntimeError(f"{table}.{column} foreign key has no discoverable name")
        op.drop_constraint(fk["name"], table, type_="foreignkey")
    op.create_foreign_key(None, table, parent, [column], ["id"], ondelete=ondelete)


def upgrade():
    _replace_fk("original_test_record_id", "RESTRICT")
    _replace_fk("retest_test_record_id", "RESTRICT")


def downgrade():
    _replace_fk("retest_test_record_id", None)
    _replace_fk("original_test_record_id", None)
