"""Add independent laboratory sample receipt inspection and custody gate."""
from alembic import op
import sqlalchemy as sa

revision = "0026_sample_receipt"
down_revision = "0025_contract_review"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("samples")}
    if "receipt_status" not in columns:
        op.add_column(
            "samples",
            sa.Column("receipt_status", sa.String(length=30), nullable=False, server_default="pending"),
        )
        op.create_index("ix_samples_receipt_status", "samples", ["receipt_status"])

    if "sample_receipt_inspections" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "sample_receipt_inspections",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=False),
            sa.Column("quantity_received", sa.Integer(), nullable=False),
            sa.Column("packaging_condition", sa.String(length=30), nullable=False),
            sa.Column("seal_condition", sa.String(length=30), nullable=True),
            sa.Column("identification_match", sa.Boolean(), nullable=False),
            sa.Column("decision", sa.String(length=30), nullable=False),
            sa.Column("condition_notes", sa.Text(), nullable=True),
            sa.Column("discrepancy_notes", sa.Text(), nullable=True),
            sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_sample_receipt_inspections_sample_id", "sample_receipt_inspections", ["sample_id"])
        op.create_index("ix_sample_receipt_inspections_decision", "sample_receipt_inspections", ["decision"])


def downgrade() -> None:
    if "sample_receipt_inspections" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_index("ix_sample_receipt_inspections_decision", table_name="sample_receipt_inspections")
        op.drop_index("ix_sample_receipt_inspections_sample_id", table_name="sample_receipt_inspections")
        op.drop_table("sample_receipt_inspections")
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("samples")}
    if "receipt_status" in columns:
        op.drop_index("ix_samples_receipt_status", table_name="samples")
        op.drop_column("samples", "receipt_status")
