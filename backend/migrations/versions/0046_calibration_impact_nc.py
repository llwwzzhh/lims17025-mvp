"""Link calibration impact assessments to controlled nonconformities."""
from alembic import op
import sqlalchemy as sa

revision = "0046_calibration_impact_nc"
down_revision = "0045_calibration_impact"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "equipment_calibration_impact_nonconformities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("assessment_id", sa.Integer(), sa.ForeignKey("equipment_calibration_impact_assessments.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("nonconformity_id", sa.Integer(), sa.ForeignKey("nonconformities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("linkage_reason", sa.Text(), nullable=False),
        sa.Column("linked_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("assessment_id", "nonconformity_id", name="uq_calibration_impact_nc"),
    )
    op.create_index("ix_equipment_calibration_impact_nonconformities_assessment_id", "equipment_calibration_impact_nonconformities", ["assessment_id"])
    op.create_index("ix_equipment_calibration_impact_nonconformities_nonconformity_id", "equipment_calibration_impact_nonconformities", ["nonconformity_id"])


def downgrade() -> None:
    op.drop_index("ix_equipment_calibration_impact_nonconformities_nonconformity_id", table_name="equipment_calibration_impact_nonconformities")
    op.drop_index("ix_equipment_calibration_impact_nonconformities_assessment_id", table_name="equipment_calibration_impact_nonconformities")
    op.drop_table("equipment_calibration_impact_nonconformities")
