"""Add controlled CAPA action lifecycle for laboratory nonconformities."""
from alembic import op
import sqlalchemy as sa

revision = "0043_capa_actions"
down_revision = "0042_complaint_nc_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "capa_actions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("nonconformity_id", sa.Integer(), sa.ForeignKey("nonconformities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("supersedes_action_id", sa.Integer(), sa.ForeignKey("capa_actions.id"), nullable=True),
        sa.Column("action_type", sa.String(20), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="proposed"),
        sa.Column("proposed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("proposed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approval_notes", sa.Text(), nullable=True),
        sa.Column("implementation_summary", sa.Text(), nullable=True),
        sa.Column("implementation_evidence", sa.String(1000), nullable=True),
        sa.Column("implemented_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("implemented_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_outcome", sa.String(20), nullable=True),
        sa.Column("verification_evidence", sa.String(1000), nullable=True),
        sa.Column("verification_notes", sa.Text(), nullable=True),
        sa.Column("verified_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
    )
    for column in ("nonconformity_id", "supersedes_action_id", "action_type", "owner_id", "due_at", "status"):
        op.create_index(f"ix_capa_actions_{column}", "capa_actions", [column])


def downgrade() -> None:
    for column in ("status", "due_at", "owner_id", "action_type", "supersedes_action_id", "nonconformity_id"):
        op.drop_index(f"ix_capa_actions_{column}", table_name="capa_actions")
    op.drop_table("capa_actions")
