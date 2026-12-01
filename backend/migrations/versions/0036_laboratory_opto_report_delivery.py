"""Record immutable customer delivery evidence for approved laboratory reports."""
from alembic import op
import sqlalchemy as sa

revision = "0036_laboratory_opto_report_delivery"
down_revision = "0035_laboratory_opto_reports"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Some legacy migration histories may mark the report revision without
    # materializing its table. Repair that narrowly before adding its child table.
    if "laboratory_optocoupler_reports" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "laboratory_optocoupler_reports",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("report_code", sa.String(length=80), nullable=False),
            sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
            sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=False),
            sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id"), nullable=False),
            sa.Column("specification_revision", sa.String(length=40), nullable=False),
            sa.Column("status", sa.String(length=30), nullable=False, server_default="draft"),
            sa.Column("content", sa.JSON(), nullable=False),
            sa.Column("revision_reason", sa.Text(), nullable=True),
            sa.Column("supersedes_report_id", sa.Integer(), sa.ForeignKey("laboratory_optocoupler_reports.id"), nullable=True),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("technical_reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("technical_reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("report_code", "version", name="uq_laboratory_opto_report_code_version"),
        )
        for col in ("report_code", "sample_id", "product_id", "status", "supersedes_report_id"):
            op.create_index(f"ix_laboratory_optocoupler_reports_{col}", "laboratory_optocoupler_reports", [col])
    if "laboratory_optocoupler_report_deliveries" not in sa.inspect(op.get_bind()).get_table_names():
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
