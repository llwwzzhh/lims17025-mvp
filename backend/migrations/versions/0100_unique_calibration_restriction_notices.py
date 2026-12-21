"""Prevent duplicate customer notices for one restricted report delivery."""
from alembic import op
import sqlalchemy as sa

revision = "0100_unique_calibration_restriction_notices"
down_revision = "0099_preserve_sample_and_calibration_workflows"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    duplicates = bind.execute(sa.text(
        """
        SELECT restriction_id, original_delivery_id, COUNT(*) AS duplicate_count
        FROM equipment_calibration_report_restriction_notices
        GROUP BY restriction_id, original_delivery_id
        HAVING COUNT(*) > 1
        LIMIT 10
        """
    )).mappings().all()
    if duplicates:
        raise RuntimeError(
            "Cannot add uq_cal_restriction_notice_delivery: duplicate customer notice "
            "records already exist. Review and reconcile these records without deleting "
            f"audit evidence: {duplicates}"
        )
    with op.batch_alter_table("equipment_calibration_report_restriction_notices") as batch:
        batch.create_unique_constraint(
            "uq_cal_restriction_notice_delivery",
            ["restriction_id", "original_delivery_id"],
        )


def downgrade():
    with op.batch_alter_table("equipment_calibration_report_restriction_notices") as batch:
        batch.drop_constraint("uq_cal_restriction_notice_delivery", type_="unique")
