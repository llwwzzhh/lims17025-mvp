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


def _replace_fk(table: str, column: str, parent: str, ondelete: str | None) -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if table not in tables or parent not in tables:
        raise RuntimeError(f"Required table missing for report source relationship: {table} -> {parent}")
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
    for table, column, parent in FOREIGN_KEYS:
        _replace_fk(table, column, parent, "RESTRICT")


def downgrade():
    for table, column, parent in reversed(FOREIGN_KEYS):
        _replace_fk(table, column, parent, None)
