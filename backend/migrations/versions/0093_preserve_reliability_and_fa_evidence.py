"""Prevent cascade deletion of reliability and FA evidence records."""
from alembic import op
import sqlalchemy as sa

revision = "0093_preserve_reliability_and_fa_evidence"
down_revision = "0092_document_version_restrict_delete"
branch_labels = None
depends_on = None

FOREIGN_KEYS = (
    ("ic_reliability_observations", "study_id", "ic_reliability_studies", "CASCADE", "RESTRICT"),
    ("ic_failure_analysis_evidence", "case_id", "ic_failure_analysis_cases", "CASCADE", "RESTRICT"),
    ("ic_failure_analysis_attachments", "case_id", "ic_failure_analysis_cases", "CASCADE", "RESTRICT"),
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


def upgrade() -> None:
    for table, column, parent, _old, new in FOREIGN_KEYS:
        _replace_fk(table, column, parent, new)


def downgrade() -> None:
    for table, column, parent, old, _new in reversed(FOREIGN_KEYS):
        _replace_fk(table, column, parent, old)
