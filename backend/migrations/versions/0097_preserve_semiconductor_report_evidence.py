"""Preserve reliability reports and FA evidence source relationships."""
from alembic import op
import sqlalchemy as sa

revision = "0097_preserve_semiconductor_report_evidence"
down_revision = "0096_ic_opto_retest_restrict"
branch_labels = None
depends_on = None

FOREIGN_KEYS = (
    ("ic_reliability_reports", "study_id", "ic_reliability_studies"),
    ("ic_reliability_reports", "supersedes_report_id", "ic_reliability_reports"),
    ("ic_failure_analysis_events", "case_id", "ic_failure_analysis_cases"),
    ("ic_failure_analysis_evidence", "case_id", "ic_failure_analysis_cases"),
    ("ic_failure_analysis_evidence", "document_version_id", "document_versions"),
    ("ic_failure_analysis_evidence", "raw_data_record_id", "raw_data_records"),
    ("ic_failure_analysis_evidence", "reliability_observation_id", "ic_reliability_observations"),
    ("ic_failure_analysis_evidence", "electrical_measurement_id", "ic_electrical_measurements"),
    ("ic_failure_analysis_evidence", "package_inspection_id", "ic_package_inspections"),
    ("ic_failure_analysis_attachments", "case_id", "ic_failure_analysis_cases"),
)


def _replace_fk(table, column, parent, ondelete):
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names() or parent not in inspector.get_table_names():
        raise RuntimeError(f"Required table missing for protected evidence relationship: {table} -> {parent}")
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
