"""Add controlled calibration-impact retest work items."""
from alembic import op
import sqlalchemy as sa

revision = "0085_calibration_retest_work_items"
down_revision = "0084_calibration_report_restrictions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "equipment_calibration_retest_work_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("report_action_id", sa.Integer(), sa.ForeignKey("equipment_calibration_impact_report_actions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("assessment_id", sa.Integer(), sa.ForeignKey("equipment_calibration_impact_assessments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_reports.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("original_test_record_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_test_records.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("assigned_to", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="assigned"),
        sa.Column("retest_test_record_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_test_records.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("import_batch_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_import_batches.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("completed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("report_action_id", name="uq_calibration_retest_action"),
        sa.UniqueConstraint("retest_test_record_id", name="uq_calibration_retest_result"),
    )
    op.create_index("ix_equipment_calibration_retest_work_items_report_action_id", "equipment_calibration_retest_work_items", ["report_action_id"])
    op.create_index("ix_equipment_calibration_retest_work_items_assessment_id", "equipment_calibration_retest_work_items", ["assessment_id"])
    op.create_index("ix_equipment_calibration_retest_work_items_report_id", "equipment_calibration_retest_work_items", ["report_id"])
    op.create_index("ix_equipment_calibration_retest_work_items_original_test_record_id", "equipment_calibration_retest_work_items", ["original_test_record_id"])
    op.create_index("ix_equipment_calibration_retest_work_items_assigned_to", "equipment_calibration_retest_work_items", ["assigned_to"])
    op.create_index("ix_equipment_calibration_retest_work_items_status", "equipment_calibration_retest_work_items", ["status"])


def downgrade() -> None:
    op.drop_index("ix_equipment_calibration_retest_work_items_status", table_name="equipment_calibration_retest_work_items")
    op.drop_index("ix_equipment_calibration_retest_work_items_assigned_to", table_name="equipment_calibration_retest_work_items")
    op.drop_index("ix_equipment_calibration_retest_work_items_original_test_record_id", table_name="equipment_calibration_retest_work_items")
    op.drop_index("ix_equipment_calibration_retest_work_items_report_id", table_name="equipment_calibration_retest_work_items")
    op.drop_index("ix_equipment_calibration_retest_work_items_assessment_id", table_name="equipment_calibration_retest_work_items")
    op.drop_index("ix_equipment_calibration_retest_work_items_report_action_id", table_name="equipment_calibration_retest_work_items")
    op.drop_table("equipment_calibration_retest_work_items")
