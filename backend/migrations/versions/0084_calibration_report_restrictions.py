"""Add controlled, independently approved report-use restrictions."""
from alembic import op
import sqlalchemy as sa

revision = "0084_calibration_report_restrictions"
down_revision = "0083_standalone_report_recall_notices"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "equipment_calibration_report_restrictions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("report_action_id", sa.Integer(), sa.ForeignKey("equipment_calibration_impact_report_actions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("restriction_scope", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_notes", sa.Text(), nullable=True),
        sa.Column("released_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_reason", sa.Text(), nullable=True),
        sa.Column("release_evidence", sa.String(1000), nullable=True),
        sa.UniqueConstraint("report_action_id", name="uq_calibration_report_restriction_action"),
    )
    op.create_index(
        "ix_equipment_calibration_report_restrictions_report_id",
        "equipment_calibration_report_restrictions", ["report_id"],
    )
    op.create_index(
        "ix_equipment_calibration_report_restrictions_status",
        "equipment_calibration_report_restrictions", ["status"],
    )
    op.create_index(
        "ix_cal_report_restriction_report_status",
        "equipment_calibration_report_restrictions", ["report_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_cal_report_restriction_report_status", table_name="equipment_calibration_report_restrictions")
    op.drop_index("ix_equipment_calibration_report_restrictions_status", table_name="equipment_calibration_report_restrictions")
    op.drop_index("ix_equipment_calibration_report_restrictions_report_id", table_name="equipment_calibration_report_restrictions")
    op.drop_table("equipment_calibration_report_restrictions")
