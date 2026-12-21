"""Add two-party sample custody handover tracking."""
from alembic import op
import sqlalchemy as sa

revision = "0027_sample_custody"
down_revision = "0026_sample_receipt"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("samples")}
    if "current_location" not in columns:
        op.add_column("samples", sa.Column("current_location", sa.String(length=200), nullable=True))

    if "sample_custody_transfers" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "sample_custody_transfers",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=False),
            sa.Column("from_location", sa.String(length=200), nullable=False),
            sa.Column("to_location", sa.String(length=200), nullable=False),
            sa.Column("sender_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("recipient_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
            sa.Column("dispatch_condition", sa.Text(), nullable=False),
            sa.Column("received_condition", sa.Text(), nullable=True),
            sa.Column("decision_notes", sa.Text(), nullable=True),
            sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        )
        op.create_index("ix_sample_custody_transfers_sample_id", "sample_custody_transfers", ["sample_id"])
        op.create_index("ix_sample_custody_transfers_recipient_user_id", "sample_custody_transfers", ["recipient_user_id"])
        op.create_index("ix_sample_custody_transfers_status", "sample_custody_transfers", ["status"])


def downgrade() -> None:
    if "sample_custody_transfers" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_index("ix_sample_custody_transfers_status", table_name="sample_custody_transfers")
        op.drop_index("ix_sample_custody_transfers_recipient_user_id", table_name="sample_custody_transfers")
        op.drop_index("ix_sample_custody_transfers_sample_id", table_name="sample_custody_transfers")
        op.drop_table("sample_custody_transfers")
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("samples")}
    if "current_location" in columns:
        op.drop_column("samples", "current_location")
