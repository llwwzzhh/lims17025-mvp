"""Add controlled reliability observation correction requests."""
from alembic import op
import sqlalchemy as sa

revision = "0063_lab_rel_obs_correction"
down_revision = "0062_lab_rel_revision"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_reliability_observation_corrections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("laboratory_reliability_reports.id"), nullable=False),
        sa.Column("observation_id", sa.Integer(), sa.ForeignKey("laboratory_reliability_observations.id"), nullable=False),
        sa.Column("field_name", sa.String(200), nullable=False),
        sa.Column("original_value", sa.JSON(), nullable=True),
        sa.Column("proposed_value", sa.JSON(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence_reference", sa.String(1000), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="pending_review"),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_lab_rel_obs_correction_report_status", "laboratory_reliability_observation_corrections", ["report_id", "status"])
    op.create_index("ix_laboratory_reliability_observation_corrections_report_id", "laboratory_reliability_observation_corrections", ["report_id"])
    op.create_index("ix_laboratory_reliability_observation_corrections_observation_id", "laboratory_reliability_observation_corrections", ["observation_id"])
    op.create_index("ix_laboratory_reliability_observation_corrections_status", "laboratory_reliability_observation_corrections", ["status"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_reliability_observation_corrections_status", table_name="laboratory_reliability_observation_corrections")
    op.drop_index("ix_laboratory_reliability_observation_corrections_observation_id", table_name="laboratory_reliability_observation_corrections")
    op.drop_index("ix_laboratory_reliability_observation_corrections_report_id", table_name="laboratory_reliability_observation_corrections")
    op.drop_index("ix_lab_rel_obs_correction_report_status", table_name="laboratory_reliability_observation_corrections")
    op.drop_table("laboratory_reliability_observation_corrections")
