"""Track customer notification and acknowledgement of superseded reliability reports."""
from alembic import op
import sqlalchemy as sa

revision = "0064_lab_rel_report_notice"
down_revision = "0063_lab_rel_obs_correction"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_reliability_report_notices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("original_report_id", sa.Integer(), sa.ForeignKey("laboratory_reliability_reports.id"), nullable=False),
        sa.Column("replacement_report_id", sa.Integer(), sa.ForeignKey("laboratory_reliability_reports.id"), nullable=False),
        sa.Column("original_delivery_id", sa.Integer(), sa.ForeignKey("laboratory_reliability_report_deliveries.id"), nullable=False),
        sa.Column("recipient_name", sa.String(200), nullable=False),
        sa.Column("recipient_email", sa.String(320), nullable=True),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="pending_notification"),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notification_evidence_reference", sa.String(1000), nullable=True),
        sa.Column("notification_notes", sa.Text(), nullable=True),
        sa.Column("notified_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("acknowledged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acknowledgement_reference", sa.String(1000), nullable=True),
        sa.Column("acknowledgement_notes", sa.Text(), nullable=True),
        sa.Column("acknowledged_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("original_delivery_id", name="uq_lab_rel_notice_original_delivery"),
    )
    op.create_index("ix_laboratory_reliability_report_notices_original_report_id", "laboratory_reliability_report_notices", ["original_report_id"])
    op.create_index("ix_laboratory_reliability_report_notices_replacement_report_id", "laboratory_reliability_report_notices", ["replacement_report_id"])
    op.create_index("ix_laboratory_reliability_report_notices_status", "laboratory_reliability_report_notices", ["status"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_reliability_report_notices_status", table_name="laboratory_reliability_report_notices")
    op.drop_index("ix_laboratory_reliability_report_notices_replacement_report_id", table_name="laboratory_reliability_report_notices")
    op.drop_index("ix_laboratory_reliability_report_notices_original_report_id", table_name="laboratory_reliability_report_notices")
    op.drop_table("laboratory_reliability_report_notices")
