"""Track report-level actions resulting from calibration impact assessment."""
from alembic import op
import sqlalchemy as sa

revision = "0047_cal_impact_report_actions"
down_revision = "0046_calibration_impact_nc"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "equipment_calibration_impact_report_actions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("assessment_id", sa.Integer(), sa.ForeignKey("equipment_calibration_impact_assessments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("action_type", sa.String(length=30), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="planned"),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("evidence_reference", sa.String(length=1000), nullable=True),
        sa.Column("replacement_report_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("assessment_id", "report_id", name="uq_cal_impact_report_action"),
    )
    op.create_index("ix_cal_impact_report_assessment", "equipment_calibration_impact_report_actions", ["assessment_id"])
    op.create_index("ix_cal_impact_report_report", "equipment_calibration_impact_report_actions", ["report_id"])
    op.create_index("ix_equipment_calibration_impact_report_actions_status", "equipment_calibration_impact_report_actions", ["status"])


def downgrade() -> None:
    op.drop_index("ix_equipment_calibration_impact_report_actions_status", table_name="equipment_calibration_impact_report_actions")
    op.drop_index("ix_cal_impact_report_report", table_name="equipment_calibration_impact_report_actions")
    op.drop_index("ix_cal_impact_report_assessment", table_name="equipment_calibration_impact_report_actions")
    op.drop_table("equipment_calibration_impact_report_actions")
