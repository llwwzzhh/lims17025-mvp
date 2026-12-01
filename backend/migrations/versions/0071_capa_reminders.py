"""Persist deduplicated in-app CAPA reminders."""
from alembic import op
import sqlalchemy as sa

revision = "0071_capa_reminders"
down_revision = "0070_capa_evidence_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "capa_reminders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("action_id", sa.Integer(), sa.ForeignKey("capa_actions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recipient_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reminder_type", sa.String(length=30), nullable=False),
        sa.Column("due_at_snapshot", sa.DateTime(timezone=True), nullable=False),
        sa.Column("message", sa.String(length=1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("action_id", "recipient_id", "reminder_type", "due_at_snapshot", name="uq_capa_reminder_recipient_window"),
    )
    op.create_index("ix_capa_reminders_action_id", "capa_reminders", ["action_id"])
    op.create_index("ix_capa_reminders_recipient_id", "capa_reminders", ["recipient_id"])
    op.create_index("ix_capa_reminders_recipient_read", "capa_reminders", ["recipient_id", "read_at"])


def downgrade() -> None:
    op.drop_index("ix_capa_reminders_recipient_read", table_name="capa_reminders")
    op.drop_index("ix_capa_reminders_recipient_id", table_name="capa_reminders")
    op.drop_index("ix_capa_reminders_action_id", table_name="capa_reminders")
    op.drop_table("capa_reminders")
