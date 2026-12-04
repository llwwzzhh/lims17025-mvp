"""Persist equipment usage and task IDs in calibration impact snapshots."""
from alembic import op
import sqlalchemy as sa

revision = "0140_calibration_impact_usage_snapshot"
down_revision = "0139_report_supersession"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("equipment_calibration_impact_assessments")}
    if "candidate_usage_record_ids" not in columns:
        op.add_column(
            "equipment_calibration_impact_assessments",
            sa.Column("candidate_usage_record_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        )
    if "candidate_task_ids" not in columns:
        op.add_column(
            "equipment_calibration_impact_assessments",
            sa.Column("candidate_task_ids", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        )


def downgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("equipment_calibration_impact_assessments")}
    if "candidate_task_ids" in columns:
        op.drop_column("equipment_calibration_impact_assessments", "candidate_task_ids")
    if "candidate_usage_record_ids" in columns:
        op.drop_column("equipment_calibration_impact_assessments", "candidate_usage_record_ids")
