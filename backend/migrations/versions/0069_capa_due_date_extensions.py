"""Add controlled CAPA due-date extension approvals."""
from alembic import op
import sqlalchemy as sa

revision = "0069_capa_due_date_extensions"
down_revision = "0068_nonconformity_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "capa_due_date_extensions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("action_id", sa.Integer(), sa.ForeignKey("capa_actions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("previous_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("requested_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence_reference", sa.String(length=1000), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("requested_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
    )
    op.create_index("ix_capa_due_date_extensions_action_id", "capa_due_date_extensions", ["action_id"])
    op.create_index("ix_capa_due_date_extensions_status", "capa_due_date_extensions", ["status"])


def downgrade() -> None:
    op.drop_index("ix_capa_due_date_extensions_status", table_name="capa_due_date_extensions")
    op.drop_index("ix_capa_due_date_extensions_action_id", table_name="capa_due_date_extensions")
    op.drop_table("capa_due_date_extensions")
