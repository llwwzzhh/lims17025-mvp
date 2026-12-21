"""Add internal audit and management review registers."""
from alembic import op
import sqlalchemy as sa

revision = "0073_quality_management_reviews"
down_revision = "0072_personnel_competence_assessments"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "internal_audits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("audit_code", sa.String(80), nullable=False, unique=True),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("scope", sa.Text(), nullable=False),
        sa.Column("criteria", sa.Text(), nullable=False),
        sa.Column("audit_type", sa.String(40), nullable=False),
        sa.Column("planned_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("planned_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lead_auditor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("auditor_ids", sa.JSON(), nullable=False),
        sa.Column("checklist", sa.JSON(), nullable=False),
        sa.Column("findings", sa.JSON(), nullable=False),
        sa.Column("conclusion", sa.Text(), nullable=True),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_internal_audits_audit_code", "internal_audits", ["audit_code"])
    op.create_index("ix_internal_audits_status", "internal_audits", ["status"])
    op.create_table(
        "management_reviews",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("review_code", sa.String(80), nullable=False, unique=True),
        sa.Column("review_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("participants", sa.JSON(), nullable=False),
        sa.Column("inputs", sa.JSON(), nullable=False),
        sa.Column("outputs", sa.JSON(), nullable=False),
        sa.Column("action_items", sa.JSON(), nullable=False),
        sa.Column("conclusion", sa.Text(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("prepared_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_management_reviews_review_code", "management_reviews", ["review_code"])
    op.create_index("ix_management_reviews_status", "management_reviews", ["status"])


def downgrade() -> None:
    op.drop_index("ix_management_reviews_status", table_name="management_reviews")
    op.drop_index("ix_management_reviews_review_code", table_name="management_reviews")
    op.drop_table("management_reviews")
    op.drop_index("ix_internal_audits_status", table_name="internal_audits")
    op.drop_index("ix_internal_audits_audit_code", table_name="internal_audits")
    op.drop_table("internal_audits")
