"""Record immutable customer delivery evidence for approved laboratory reports."""
from alembic import op
import sqlalchemy as sa

revision = "0036_laboratory_opto_report_delivery"
down_revision = "0035_laboratory_opto_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_optocoupler_report_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_reports.id"), nullable=False),
        sa.Column("channel", sa.String(length=20), nullable=False),
        sa.Column("recipient_name", sa.String(length=200), nullable=False),
        sa.Column("recipient_email", sa.String(length=320), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence_reference", sa.String(length=1000), nullable=False),
        sa.Column("notes", sa.String(length=2000), nullable=True),
        sa.Column("delivered_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_laboratory_optocoupler_report_deliveries_report_id",
        "laboratory_optocoupler_report_deliveries", ["report_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_laboratory_optocoupler_report_deliveries_report_id",
                  table_name="laboratory_optocoupler_report_deliveries")
    op.drop_table("laboratory_optocoupler_report_deliveries")
