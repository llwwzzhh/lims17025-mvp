"""Create independent laboratory impartiality risk register."""
from alembic import op
import sqlalchemy as sa

revision = "0023_laboratory_impartiality_risks"
down_revision = "0022_package_inspection_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_impartiality_risks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("risk_code", sa.String(length=80), nullable=False),
        sa.Column("category", sa.String(length=60), nullable=False),
        sa.Column("activity_scope", sa.String(length=240), nullable=False),
        sa.Column("risk_source", sa.String(length=240), nullable=False),
        sa.Column("risk_description", sa.Text(), nullable=False),
        sa.Column("affected_party", sa.String(length=240), nullable=True),
        sa.Column("inherent_likelihood", sa.Integer(), nullable=False),
        sa.Column("inherent_impact", sa.Integer(), nullable=False),
        sa.Column("existing_controls", sa.Text(), nullable=False),
        sa.Column("proposed_actions", sa.Text(), nullable=True),
        sa.Column("residual_likelihood", sa.Integer(), nullable=True),
        sa.Column("residual_impact", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=30), server_default="identified", nullable=False),
        sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("review_decision", sa.String(length=30), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_laboratory_impartiality_risks_risk_code", "laboratory_impartiality_risks", ["risk_code"], unique=True)
    op.create_index("ix_laboratory_impartiality_risks_category", "laboratory_impartiality_risks", ["category"])
    op.create_index("ix_laboratory_impartiality_risks_status", "laboratory_impartiality_risks", ["status"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_impartiality_risks_status", table_name="laboratory_impartiality_risks")
    op.drop_index("ix_laboratory_impartiality_risks_category", table_name="laboratory_impartiality_risks")
    op.drop_index("ix_laboratory_impartiality_risks_risk_code", table_name="laboratory_impartiality_risks")
    op.drop_table("laboratory_impartiality_risks")
