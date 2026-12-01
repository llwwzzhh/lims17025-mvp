"""Add quality objectives and immutable KPI measurements."""
from alembic import op
import sqlalchemy as sa

revision = "0074_quality_objectives"
down_revision = "0073_quality_management_reviews"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "quality_objectives",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("objective_code", sa.String(80), nullable=False, unique=True),
        sa.Column("title", sa.String(240), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("metric_name", sa.String(160), nullable=False),
        sa.Column("unit", sa.String(40), nullable=False),
        sa.Column("target_operator", sa.String(10), nullable=False),
        sa.Column("target_value", sa.Float(), nullable=False),
        sa.Column("measurement_frequency", sa.String(30), nullable=False),
        sa.Column("data_source", sa.String(240), nullable=False),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("period_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("period_end", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_quality_objectives_objective_code", "quality_objectives", ["objective_code"])
    op.create_index("ix_quality_objectives_status", "quality_objectives", ["status"])
    op.create_table(
        "quality_objective_measurements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("objective_id", sa.Integer(), sa.ForeignKey("quality_objectives.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("period_label", sa.String(80), nullable=False),
        sa.Column("measured_value", sa.Float(), nullable=False),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("data_reference", sa.String(1000), nullable=False),
        sa.Column("analysis", sa.Text(), nullable=False),
        sa.Column("corrective_action_required", sa.Boolean(), nullable=False),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("snapshot", sa.JSON(), nullable=False),
    )
    op.create_index("ix_quality_objective_measurements_objective_id", "quality_objective_measurements", ["objective_id"])


def downgrade() -> None:
    op.drop_index("ix_quality_objective_measurements_objective_id", table_name="quality_objective_measurements")
    op.drop_table("quality_objective_measurements")
    op.drop_index("ix_quality_objectives_status", table_name="quality_objectives")
    op.drop_index("ix_quality_objectives_objective_code", table_name="quality_objectives")
    op.drop_table("quality_objectives")
