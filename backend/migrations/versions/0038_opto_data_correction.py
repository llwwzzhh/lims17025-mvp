"""Add controlled optocoupler laboratory data corrections."""
from alembic import op
import sqlalchemy as sa

revision = "0038_opto_data_correction"
down_revision = "0037_opto_report_appeals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_optocoupler_data_corrections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_reports.id"), nullable=False),
        sa.Column("complaint_id", sa.Integer(), sa.ForeignKey("laboratory_complaints.id"), nullable=False),
        sa.Column("test_record_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_test_records.id"), nullable=False),
        sa.Column("previous_values", sa.JSON(), nullable=False),
        sa.Column("corrected_values", sa.JSON(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence_reference", sa.String(length=1000), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="pending"),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("report_id", "test_record_id", name="uq_lab_opto_correction_report_record"),
    )
    op.create_index("ix_laboratory_optocoupler_data_corrections_report_id", "laboratory_optocoupler_data_corrections", ["report_id"])
    op.create_index("ix_laboratory_optocoupler_data_corrections_complaint_id", "laboratory_optocoupler_data_corrections", ["complaint_id"])
    op.create_index("ix_laboratory_optocoupler_data_corrections_test_record_id", "laboratory_optocoupler_data_corrections", ["test_record_id"])
    op.create_index("ix_laboratory_optocoupler_data_corrections_status", "laboratory_optocoupler_data_corrections", ["status"])


def downgrade() -> None:
    op.drop_table("laboratory_optocoupler_data_corrections")
