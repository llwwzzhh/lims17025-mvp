"""Prevent deletion of original or retest semiconductor optocoupler observations."""
from alembic import op
import sqlalchemy as sa

revision = "0096_ic_opto_retest_restrict"
down_revision = "0095_import_batch_source_restrict"
branch_labels = None
depends_on = None


def _replace_fk(column, ondelete):
    table = "ic_optocoupler_retests"
    parent = "ic_optocoupler_test_records"
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        raise RuntimeError("ic_optocoupler_retests table is missing")
    existing = [
        fk for fk in inspector.get_foreign_keys(table)
        if fk.get("constrained_columns") == [column]
        and fk.get("referred_table") == parent
    ]
    with op.batch_alter_table(
        table,
        recreate="always",
        naming_convention={"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"},
    ) as batch:
        for fk in existing:
            batch.drop_constraint(
                fk.get("name") or f"fk_{table}_{column}_{parent}",
                type_="foreignkey",
            )
        batch.create_foreign_key(
            f"fk_{table}_{column}_{parent}", parent, [column], ["id"],
            ondelete=ondelete,
        )


def upgrade():
    _replace_fk("original_test_record_id", "RESTRICT")
    _replace_fk("retest_test_record_id", "RESTRICT")


def downgrade():
    _replace_fk("retest_test_record_id", None)
    _replace_fk("original_test_record_id", None)
