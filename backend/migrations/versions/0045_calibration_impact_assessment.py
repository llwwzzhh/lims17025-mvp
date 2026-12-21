"""Persist technical assessments for equipment calibration impact."""
from alembic import op
import sqlalchemy as sa

revision = "0045_calibration_impact"
down_revision = "0044_opto_failure_class"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "equipment_calibration_impact_assessments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("equipment.id"), nullable=False),
        sa.Column("calibration_id", sa.Integer(), sa.ForeignKey("equipment_calibrations.id"), nullable=False),
        sa.Column("candidate_test_record_ids", sa.JSON(), nullable=False),
        sa.Column("affected_report_ids", sa.JSON(), nullable=False),
        sa.Column("assessment_rationale", sa.Text(), nullable=False),
        sa.Column("evidence_reference", sa.String(length=1000), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("disposition", sa.String(length=30), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_equipment_calibration_impact_assessments_equipment_id", "equipment_calibration_impact_assessments", ["equipment_id"])
    op.create_index("ix_equipment_calibration_impact_assessments_calibration_id", "equipment_calibration_impact_assessments", ["calibration_id"])
    op.create_index("ix_equipment_calibration_impact_assessments_status", "equipment_calibration_impact_assessments", ["status"])


def downgrade() -> None:
    op.drop_index("ix_equipment_calibration_impact_assessments_status", table_name="equipment_calibration_impact_assessments")
    op.drop_index("ix_equipment_calibration_impact_assessments_calibration_id", table_name="equipment_calibration_impact_assessments")
    op.drop_index("ix_equipment_calibration_impact_assessments_equipment_id", table_name="equipment_calibration_impact_assessments")
    op.drop_table("equipment_calibration_impact_assessments")
