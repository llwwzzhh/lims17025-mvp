"""Create revision-controlled reports for customer-submitted optocoupler samples."""
from alembic import op
import sqlalchemy as sa

revision = "0035_laboratory_opto_reports"
down_revision = "0034_sample_disposition"
branch_labels = None
depends_on = None


def upgrade() -> None:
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


def downgrade() -> None:
    for col in ("supersedes_report_id", "status", "product_id", "sample_id", "report_code"):
        op.drop_index(f"ix_laboratory_optocoupler_reports_{col}", table_name="laboratory_optocoupler_reports")
    op.drop_table("laboratory_optocoupler_reports")
