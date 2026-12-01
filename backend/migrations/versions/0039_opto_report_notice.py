"""Track replacement report deliveries and customer supersession notices."""
from alembic import op
import sqlalchemy as sa

revision = "0039_opto_report_notice"
down_revision = "0038_opto_data_correction"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "laboratory_optocoupler_report_deliveries",
        sa.Column("replaces_delivery_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_opto_delivery_replaces_delivery",
        "laboratory_optocoupler_report_deliveries",
        "laboratory_optocoupler_report_deliveries",
        ["replaces_delivery_id"], ["id"],
    )
    op.create_index(
        "ix_laboratory_optocoupler_report_deliveries_replaces_delivery_id",
        "laboratory_optocoupler_report_deliveries",
        ["replaces_delivery_id"], unique=True,
    )
    op.create_table(
        "laboratory_optocoupler_report_notices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("original_report_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_reports.id"), nullable=False),
        sa.Column("replacement_report_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_reports.id"), nullable=False),
        sa.Column("original_delivery_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_report_deliveries.id"), nullable=False),
        sa.Column("replacement_delivery_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_report_deliveries.id"), nullable=False),
        sa.Column("notice_type", sa.String(20), nullable=False, server_default="superseded"),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("recipient_name", sa.String(200), nullable=False),
        sa.Column("recipient_email", sa.String(320), nullable=True),
        sa.Column("notified_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("evidence_reference", sa.String(1000), nullable=False),
        sa.Column("notes", sa.String(2000), nullable=True),
        sa.Column("notified_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("original_delivery_id", name="uq_lab_opto_notice_original_delivery"),
    )
    op.create_index("ix_laboratory_optocoupler_report_notices_original_report_id", "laboratory_optocoupler_report_notices", ["original_report_id"])
    op.create_index("ix_laboratory_optocoupler_report_notices_replacement_report_id", "laboratory_optocoupler_report_notices", ["replacement_report_id"])
    op.create_index("ix_laboratory_optocoupler_report_notices_original_delivery_id", "laboratory_optocoupler_report_notices", ["original_delivery_id"])
    op.create_index("ix_laboratory_optocoupler_report_notices_replacement_delivery_id", "laboratory_optocoupler_report_notices", ["replacement_delivery_id"])


def downgrade() -> None:
    op.drop_table("laboratory_optocoupler_report_notices")
    op.drop_index("ix_laboratory_optocoupler_report_deliveries_replaces_delivery_id", table_name="laboratory_optocoupler_report_deliveries")
    op.drop_constraint("fk_opto_delivery_replaces_delivery", "laboratory_optocoupler_report_deliveries", type_="foreignkey")
    op.drop_column("laboratory_optocoupler_report_deliveries", "replaces_delivery_id")
