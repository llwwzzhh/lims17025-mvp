"""Preserve source product, lot, sample and complaint links for issued reports."""
from alembic import op
import sqlalchemy as sa

revision = "0098_preserve_opto_and_package_report_sources"
down_revision = "0097_preserve_semiconductor_report_evidence"
branch_labels = None
depends_on = None

FOREIGN_KEYS = (
    ("ic_optocoupler_reports", "product_id", "ic_products"),
    ("ic_optocoupler_reports", "lot_id", "ic_lots"),
    ("laboratory_optocoupler_reports", "sample_id", "samples"),
    ("laboratory_optocoupler_reports", "product_id", "ic_products"),
    ("laboratory_optocoupler_data_corrections", "complaint_id", "laboratory_complaints"),
    ("ic_package_inspection_reports", "lot_id", "ic_lots"),
    ("ic_package_inspection_reports", "supersedes_report_id", "ic_package_inspection_reports"),
)


def _replace_fk(table, column, parent, ondelete):
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names() or parent not in inspector.get_table_names():
        raise RuntimeError(f"Required table missing for report source relationship: {table} -> {parent}")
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
    for table, column, parent in FOREIGN_KEYS:
        _replace_fk(table, column, parent, "RESTRICT")


def downgrade():
    for table, column, parent in reversed(FOREIGN_KEYS):
        _replace_fk(table, column, parent, None)
