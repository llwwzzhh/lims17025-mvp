"""Prevent duplicate impact assessments for the same method transition."""

from alembic import op
import sqlalchemy as sa

revision = "0143_method_change_transition_unique"
down_revision = "0142_document_version_identity_unique"
branch_labels = None
depends_on = None

CONSTRAINT_NAME = "uq_method_change_impact_transition"


def upgrade() -> None:
    bind = op.get_bind()
    duplicate = bind.execute(
        sa.text(
            """
            SELECT method_document_id, from_version, to_version, COUNT(*) AS duplicate_count
            FROM method_change_impact_assessments
            GROUP BY method_document_id, from_version, to_version
            HAVING COUNT(*) > 1
            LIMIT 1
            """
        )
    ).first()
    if duplicate is not None:
        raise RuntimeError(
            "Cannot enforce unique method change transitions: "
            f"document_id={duplicate.method_document_id}, "
            f"from_version={duplicate.from_version}, to_version={duplicate.to_version}, "
            f"duplicate_count={duplicate.duplicate_count}. Resolve duplicate assessments explicitly."
        )
    existing = {
        item.get("name")
        for item in sa.inspect(bind).get_unique_constraints("method_change_impact_assessments")
    }
    if CONSTRAINT_NAME not in existing:
        op.create_unique_constraint(
            CONSTRAINT_NAME,
            "method_change_impact_assessments",
            ["method_document_id", "from_version", "to_version"],
        )


def downgrade() -> None:
    existing = {
        item.get("name")
        for item in sa.inspect(op.get_bind()).get_unique_constraints("method_change_impact_assessments")
    }
    if CONSTRAINT_NAME in existing:
        op.drop_constraint(
            CONSTRAINT_NAME, "method_change_impact_assessments", type_="unique"
        )
