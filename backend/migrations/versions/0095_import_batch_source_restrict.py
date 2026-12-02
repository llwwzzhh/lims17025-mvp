"""Protect raw import-batch source files from deletion through test-record links."""
from alembic import op
import sqlalchemy as sa

revision = "0095_import_batch_source_restrict"
down_revision = "0094_opto_report_history_restrict"
branch_labels = None
depends_on = None


def _replace_fk(ondelete):
    inspector = sa.inspect(op.get_bind())
    table = "laboratory_optocoupler_test_records"
    if table not in inspector.get_table_names():
        raise RuntimeError("laboratory_optocoupler_test_records table is missing")
    existing = [
        fk for fk in inspector.get_foreign_keys(table)
        if fk.get("constrained_columns") == ["import_batch_id"]
        and fk.get("referred_table") == "laboratory_optocoupler_import_batches"
    ]
    with op.batch_alter_table(
        table,
        recreate="always",
        naming_convention={"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"},
    ) as batch:
        for fk in existing:
            batch.drop_constraint(
                fk.get("name") or "fk_laboratory_optocoupler_test_records_import_batch_id_laboratory_optocoupler_import_batches",
                type_="foreignkey",
            )
        batch.create_foreign_key(
            "fk_laboratory_optocoupler_test_records_import_batch_id_laboratory_optocoupler_import_batches",
            "laboratory_optocoupler_import_batches",
            ["import_batch_id"],
            ["id"],
            ondelete=ondelete,
        )


def upgrade():
    _replace_fk("RESTRICT")


def downgrade():
    _replace_fk(None)
