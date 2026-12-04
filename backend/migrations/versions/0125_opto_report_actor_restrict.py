"""Retain actor attribution for optocoupler laboratory evidence and reports."""
from alembic import op
import sqlalchemy as sa

revision = "0125_opto_report_actor_restrict"
down_revision = "0124_fa_history_actor_restrict"
branch_labels = None
depends_on = None


_ACTOR_COLUMNS = (
    ("laboratory_optocoupler_test_records", "recorded_by", "fk_lab_opto_test_records_recorded_by_users"),
    ("laboratory_optocoupler_reports", "created_by", "fk_lab_opto_reports_created_by_users"),
    ("laboratory_optocoupler_reports", "technical_reviewed_by", "fk_lab_opto_reports_technical_reviewed_by_users"),
    ("laboratory_optocoupler_reports", "approved_by", "fk_lab_opto_reports_approved_by_users"),
    ("laboratory_optocoupler_report_deliveries", "delivered_by", "fk_lab_opto_deliveries_delivered_by_users"),
    ("laboratory_optocoupler_data_corrections", "requested_by", "fk_lab_opto_corrections_requested_by_users"),
    ("laboratory_optocoupler_data_corrections", "reviewed_by", "fk_lab_opto_corrections_reviewed_by_users"),
    ("laboratory_optocoupler_report_notices", "notified_by", "fk_lab_opto_notices_notified_by_users"),
    ("laboratory_optocoupler_import_templates", "created_by", "fk_lab_opto_templates_created_by_users"),
    ("laboratory_optocoupler_import_templates", "activated_by", "fk_lab_opto_templates_activated_by_users"),
    ("laboratory_optocoupler_retests", "initiated_by", "fk_lab_opto_retests_initiated_by_users"),
    ("laboratory_optocoupler_import_batches", "imported_by", "fk_lab_opto_batches_imported_by_users"),
    ("laboratory_optocoupler_import_batches", "committed_by", "fk_lab_opto_batches_committed_by_users"),
)


def _replace_actor_foreign_key(*, table: str, column: str, constraint_name: str, ondelete: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        raise RuntimeError(f"{table} table is missing")

    existing = None
    for foreign_key in inspector.get_foreign_keys(table):
        if foreign_key.get("constrained_columns") == [column]:
            existing = foreign_key
            break

    current_ondelete = (
        ((existing.get("options") or {}).get("ondelete") or "NO ACTION").upper()
        if existing else None
    )
    if existing and current_ondelete == ondelete:
        return
    if existing and not existing.get("name"):
        raise RuntimeError(f"{table}.{column} foreign key has no discoverable name")

    with op.batch_alter_table(table) as batch_op:
        if existing:
            batch_op.drop_constraint(existing["name"], type_="foreignkey")
        batch_op.create_foreign_key(
            constraint_name, "users", [column], ["id"], ondelete=ondelete,
        )


def upgrade() -> None:
    for table, column, constraint_name in _ACTOR_COLUMNS:
        _replace_actor_foreign_key(
            table=table, column=column, constraint_name=constraint_name, ondelete="RESTRICT",
        )


def downgrade() -> None:
    for table, column, constraint_name in reversed(_ACTOR_COLUMNS):
        _replace_actor_foreign_key(
            table=table, column=column, constraint_name=constraint_name, ondelete="NO ACTION",
        )
