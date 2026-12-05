"""Enforce unique version identifiers within controlled documents."""

from alembic import op
import sqlalchemy as sa

revision = "0142_document_version_identity_unique"
down_revision = "0141_calibration_impact_reliability_scope"
branch_labels = None
depends_on = None

CONSTRAINT_NAME = "uq_document_versions_document_version"


def upgrade() -> None:
    bind = op.get_bind()
    duplicate = bind.execute(
        sa.text(
            """
            SELECT document_id, version, COUNT(*) AS duplicate_count
            FROM document_versions
            GROUP BY document_id, version
            HAVING COUNT(*) > 1
            LIMIT 1
            """
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot enforce controlled document version uniqueness: "
            f"document_id={duplicate.document_id}, version={duplicate.version}, "
            f"duplicate_count={duplicate.duplicate_count}. Resolve duplicate history explicitly."
        )
    existing = {
        item.get("name")
        for item in sa.inspect(bind).get_unique_constraints("document_versions")
    }
    if CONSTRAINT_NAME not in existing:
        op.create_unique_constraint(
            CONSTRAINT_NAME,
            "document_versions",
            ["document_id", "version"],
        )


def downgrade() -> None:
    existing = {
        item.get("name")
        for item in sa.inspect(op.get_bind()).get_unique_constraints("document_versions")
    }
    if CONSTRAINT_NAME in existing:
        op.drop_constraint(CONSTRAINT_NAME, "document_versions", type_="unique")
