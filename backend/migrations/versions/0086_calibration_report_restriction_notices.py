"""Track customer notices and acknowledgements for report-use restrictions."""
from alembic import op
import sqlalchemy as sa

revision = "0086_calibration_report_restriction_notices"
down_revision = "0085_calibration_retest_work_items"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "equipment_calibration_report_restriction_notices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("restriction_id", sa.Integer(), sa.ForeignKey("equipment_calibration_report_restrictions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("original_delivery_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_report_deliveries.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("recipient_name", sa.String(200), nullable=False),
        sa.Column("recipient_email", sa.String(320), nullable=True),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence_reference", sa.String(1000), nullable=False),
        sa.Column("notes", sa.String(2000), nullable=True),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledged_by_name", sa.String(200), nullable=True),
        sa.Column("acknowledgement_reference", sa.String(1000), nullable=True),
        sa.Column("acknowledgement_recorded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
    )
    op.create_index(
        "ix_equipment_calibration_report_restriction_notices_restriction_id",
        "equipment_calibration_report_restriction_notices", ["restriction_id"],
    )
    op.create_index(
        "ix_equipment_calibration_report_restriction_notices_original_delivery_id",
        "equipment_calibration_report_restriction_notices", ["original_delivery_id"],
    )
    op.create_index(
        "ix_cal_report_restriction_notice_restriction",
        "equipment_calibration_report_restriction_notices", ["restriction_id", "sent_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_cal_report_restriction_notice_restriction", table_name="equipment_calibration_report_restriction_notices")
    op.drop_index("ix_equipment_calibration_report_restriction_notices_original_delivery_id", table_name="equipment_calibration_report_restriction_notices")
    op.drop_index("ix_equipment_calibration_report_restriction_notices_restriction_id", table_name="equipment_calibration_report_restriction_notices")
    op.drop_table("equipment_calibration_report_restriction_notices")
