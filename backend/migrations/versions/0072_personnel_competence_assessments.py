"""Add append-only personnel competence assessments."""
from alembic import op
import sqlalchemy as sa

revision = "0072_personnel_competence_assessments"
down_revision = "0071_capa_reminders"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Alembic's default version_num column is VARCHAR(32), but this and later
    # revision identifiers exceed that limit. Widen it before Alembic stores
    # this revision so fresh installs and existing upgrades can continue.
    version_columns = sa.inspect(op.get_bind()).get_columns("alembic_version")
    version_column = next((column for column in version_columns if column["name"] == "version_num"), None)
    current_length = getattr(version_column["type"], "length", None) if version_column else None
    if current_length is not None and current_length < 128:
        op.alter_column(
            "alembic_version", "version_num",
            existing_type=sa.String(length=current_length),
            type_=sa.String(length=128),
            existing_nullable=False,
        )
    op.create_table(
        "personnel_competence_assessments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("test_type", sa.String(120), nullable=False),
        sa.Column("method_code", sa.String(120), nullable=False),
        sa.Column("assessment_type", sa.String(40), nullable=False),
        sa.Column("outcome", sa.String(30), nullable=False),
        sa.Column("assessment_notes", sa.Text(), nullable=False),
        sa.Column("evidence_reference", sa.String(500), nullable=False),
        sa.Column("assessed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("review_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("assessor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_personnel_competence_assessments_user_id", "personnel_competence_assessments", ["user_id"])
    op.create_index("ix_personnel_competence_assessments_test_type", "personnel_competence_assessments", ["test_type"])
    op.create_index("ix_personnel_competence_assessments_method_code", "personnel_competence_assessments", ["method_code"])
    op.create_index("ix_personnel_competence_assessments_outcome", "personnel_competence_assessments", ["outcome"])


def downgrade() -> None:
    op.drop_index("ix_personnel_competence_assessments_outcome", table_name="personnel_competence_assessments")
    op.drop_index("ix_personnel_competence_assessments_method_code", table_name="personnel_competence_assessments")
    op.drop_index("ix_personnel_competence_assessments_test_type", table_name="personnel_competence_assessments")
    op.drop_index("ix_personnel_competence_assessments_user_id", table_name="personnel_competence_assessments")
    op.drop_table("personnel_competence_assessments")
