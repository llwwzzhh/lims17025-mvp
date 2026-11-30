"""Add equipment calibration, intermediate check and maintenance history."""
from alembic import op
import sqlalchemy as sa

revision = "0003_equipment_lifecycle"
down_revision = "0002_personnel_authorizations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "equipment_calibrations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("equipment.id"), nullable=False),
        sa.Column("certificate_number", sa.String(120), nullable=False, unique=True),
        sa.Column("calibrated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result", sa.String(20), nullable=False),
        sa.Column("certificate_reference", sa.String(500), nullable=True),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_equipment_calibrations_equipment_id", "equipment_calibrations", ["equipment_id"])
    op.create_index("ix_equipment_calibrations_valid_until", "equipment_calibrations", ["valid_until"])
    op.create_table(
        "equipment_checks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("equipment.id"), nullable=False),
        sa.Column("check_type", sa.String(60), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result", sa.String(20), nullable=False),
        sa.Column("observations", sa.Text(), nullable=False),
        sa.Column("performed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
    )
    op.create_index("ix_equipment_checks_equipment_id", "equipment_checks", ["equipment_id"])
    op.create_table(
        "equipment_maintenance",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("equipment.id"), nullable=False),
        sa.Column("maintenance_type", sa.String(60), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("performed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_due_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("performed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_equipment_maintenance_equipment_id", "equipment_maintenance", ["equipment_id"])


def downgrade() -> None:
    op.drop_index("ix_equipment_maintenance_equipment_id", table_name="equipment_maintenance")
    op.drop_table("equipment_maintenance")
    op.drop_index("ix_equipment_checks_equipment_id", table_name="equipment_checks")
    op.drop_table("equipment_checks")
    op.drop_index("ix_equipment_calibrations_valid_until", table_name="equipment_calibrations")
    op.drop_index("ix_equipment_calibrations_equipment_id", table_name="equipment_calibrations")
    op.drop_table("equipment_calibrations")
