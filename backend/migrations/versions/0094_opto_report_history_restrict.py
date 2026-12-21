"""Protect issued optocoupler report and retest history from parent deletion."""
from alembic import op
import sqlalchemy as sa

revision = "0094_opto_report_history_restrict"
down_revision = "0093_preserve_reliability_and_fa_evidence"
branch_labels = None
depends_on = None

FOREIGN_KEYS = (
    ("laboratory_optocoupler_reports", "supersedes_report_id", "laboratory_optocoupler_reports"),
    ("laboratory_optocoupler_report_deliveries", "report_id", "laboratory_optocoupler_reports"),
    ("laboratory_optocoupler_report_deliveries", "replaces_delivery_id", "laboratory_optocoupler_report_deliveries"),
    ("laboratory_optocoupler_data_corrections", "report_id", "laboratory_optocoupler_reports"),
    ("laboratory_optocoupler_data_corrections", "test_record_id", "laboratory_optocoupler_test_records"),
    ("laboratory_optocoupler_report_notices", "original_report_id", "laboratory_optocoupler_reports"),
    ("laboratory_optocoupler_report_notices", "replacement_report_id", "laboratory_optocoupler_reports"),
    ("laboratory_optocoupler_report_notices", "original_delivery_id", "laboratory_optocoupler_report_deliveries"),
    ("laboratory_optocoupler_report_notices", "replacement_delivery_id", "laboratory_optocoupler_report_deliveries"),
    ("laboratory_optocoupler_retests", "original_test_record_id", "laboratory_optocoupler_test_records"),
    ("laboratory_optocoupler_retests", "retest_test_record_id", "laboratory_optocoupler_test_records"),
    ("laboratory_optocoupler_import_batches", "retest_of_record_id", "laboratory_optocoupler_test_records"),
)


def _replace_fk(table: str, column: str, parent: str, ondelete: str | None) -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if table not in tables or parent not in tables:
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


def upgrade() -> None:
    for table, column, parent in FOREIGN_KEYS:
        _replace_fk(table, column, parent, "RESTRICT")


def downgrade() -> None:
    for table, column, parent in reversed(FOREIGN_KEYS):
        _replace_fk(table, column, parent, None)
