"""Prevent cascade deletion of reliability and FA evidence records."""
from alembic import op
import sqlalchemy as sa

revision = "0093_preserve_reliability_and_fa_evidence"
down_revision = "0092_document_version_restrict_delete"
branch_labels = None
depends_on = None

NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}

FOREIGN_KEYS = (
    ("ic_reliability_observations", "study_id", "ic_reliability_studies", "CASCADE", "RESTRICT"),
    ("ic_failure_analysis_evidence", "case_id", "ic_failure_analysis_cases", "CASCADE", "RESTRICT"),
    ("ic_failure_analysis_attachments", "case_id", "ic_failure_analysis_cases", "CASCADE", "RESTRICT"),
)


def _replace_fk(table: str, column: str, parent: str, ondelete: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        raise RuntimeError(f"{table} table is missing; cannot preserve evidence history")

    existing = [
        fk for fk in inspector.get_foreign_keys(table)
        if fk.get("constrained_columns") == [column]
        and fk.get("referred_table") == parent
    ]
    with op.batch_alter_table(
        table,
        recreate="always",
        naming_convention=NAMING_CONVENTION,
    ) as batch:
        for fk in existing:
            batch.drop_constraint(
                fk.get("name") or f"fk_{table}_{column}_{parent}",
                type_="foreignkey",
            )
        batch.create_foreign_key(
            f"fk_{table}_{column}_{parent}",
            parent,
            [column],
            ["id"],
            ondelete=ondelete,
        )


def upgrade() -> None:
    for table, column, parent, _old, new in FOREIGN_KEYS:
        _replace_fk(table, column, parent, new)


def downgrade() -> None:
    for table, column, parent, old, _new in reversed(FOREIGN_KEYS):
        _replace_fk(table, column, parent, old)
