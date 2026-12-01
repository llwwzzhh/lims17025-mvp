"""Add append-only personnel competence assessments."""
from alembic import op
import sqlalchemy as sa

revision = "0072_personnel_competence_assessments"
down_revision = "0071_capa_reminders"
branch_labels = None
depends_on = None


def upgrade() -> None:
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
