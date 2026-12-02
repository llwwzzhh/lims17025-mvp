"""Protect issued optocoupler report and retest history from parent deletion."""
from alembic import op
import sqlalchemy as sa

revision = "0094_opto_report_history_restrict"
down_revision = "0093_preserve_reliability_and_fa_evidence"
branch_labels = None
depends_on = None

NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}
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


def _replace_fk(table: str, column: str, parent: str, ondelete: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        raise RuntimeError(f"{table} table is missing; cannot protect report history")
    existing = [
        fk for fk in inspector.get_foreign_keys(table)
        if fk.get("constrained_columns") == [column]
        and fk.get("referred_table") == parent
    ]
    with op.batch_alter_table(
        table, recreate="always", naming_convention=NAMING_CONVENTION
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


def upgrade() -> None:
    for table, column, parent in FOREIGN_KEYS:
        _replace_fk(table, column, parent, "RESTRICT")


def downgrade() -> None:
    for table, column, parent in reversed(FOREIGN_KEYS):
        _replace_fk(table, column, parent, None)
