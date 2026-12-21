"""Add controlled customer sample and aliquot disposition workflow."""
from alembic import op
import sqlalchemy as sa

revision = "0034_sample_disposition"
down_revision = "0033_merge_lab_workflows"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "sample_dispositions" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "sample_dispositions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=False),
            sa.Column("aliquot_id", sa.Integer(), sa.ForeignKey("sample_aliquots.id"), nullable=True),
            sa.Column("action", sa.String(length=30), nullable=False),
            sa.Column("reason", sa.Text(), nullable=False),
            sa.Column("customer_authorization_reference", sa.String(length=500), nullable=False),
            sa.Column("disposition_method", sa.String(length=500), nullable=True),
            sa.Column("customer_recipient_name", sa.String(length=200), nullable=True),
            sa.Column("witness_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("status", sa.String(length=30), nullable=False, server_default="requested"),
            sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("completion_evidence", sa.String(length=1000), nullable=True),
        )
        op.create_index("ix_sample_dispositions_sample_id", "sample_dispositions", ["sample_id"])
        op.create_index("ix_sample_dispositions_aliquot_id", "sample_dispositions", ["aliquot_id"])
        op.create_index("ix_sample_dispositions_status", "sample_dispositions", ["status"])


def downgrade() -> None:
    if "sample_dispositions" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_index("ix_sample_dispositions_status", table_name="sample_dispositions")
        op.drop_index("ix_sample_dispositions_aliquot_id", table_name="sample_dispositions")
        op.drop_index("ix_sample_dispositions_sample_id", table_name="sample_dispositions")
        op.drop_table("sample_dispositions")
