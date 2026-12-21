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


def _replace_fk(table: str, column: str, parent: str, ondelete: str | None) -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if table not in tables or parent not in tables:
        raise RuntimeError(f"Required table missing for protected evidence relationship: {table} -> {parent}")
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
