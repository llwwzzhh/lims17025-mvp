"""Add revision-controlled sample and aliquot retention plans."""
from alembic import op
import sqlalchemy as sa

revision = "0031_sample_retention"
down_revision = "0030_merge_technical_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "sample_retention_plans" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "sample_retention_plans",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=False),
            sa.Column("aliquot_id", sa.Integer(), sa.ForeignKey("sample_aliquots.id"), nullable=True),
            sa.Column("revision", sa.Integer(), nullable=False),
            sa.Column("retention_until", sa.DateTime(timezone=True), nullable=False),
            sa.Column("storage_location", sa.String(length=200), nullable=False),
            sa.Column("storage_conditions", sa.Text(), nullable=False),
            sa.Column("responsible_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("change_reason", sa.Text(), nullable=False),
            sa.Column("status", sa.String(length=30), nullable=False, server_default="draft"),
            sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        )
        op.create_index("ix_sample_retention_plans_sample_id", "sample_retention_plans", ["sample_id"])
        op.create_index("ix_sample_retention_plans_aliquot_id", "sample_retention_plans", ["aliquot_id"])
        op.create_index("ix_sample_retention_plans_retention_until", "sample_retention_plans", ["retention_until"])
        op.create_index("ix_sample_retention_plans_status", "sample_retention_plans", ["status"])


def downgrade() -> None:
    if "sample_retention_plans" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_index("ix_sample_retention_plans_status", table_name="sample_retention_plans")
        op.drop_index("ix_sample_retention_plans_retention_until", table_name="sample_retention_plans")
        op.drop_index("ix_sample_retention_plans_aliquot_id", table_name="sample_retention_plans")
        op.drop_index("ix_sample_retention_plans_sample_id", table_name="sample_retention_plans")
        op.drop_table("sample_retention_plans")
