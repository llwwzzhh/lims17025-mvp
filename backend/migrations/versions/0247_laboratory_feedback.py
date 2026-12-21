"""Add internal laboratory feedback and defect tracking."""
from alembic import op
import sqlalchemy as sa

revision = "0247_laboratory_feedback"
down_revision = "0246_laboratory_report_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_feedback",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("category", sa.String(length=80), nullable=False, server_default="other"),
        sa.Column("severity", sa.String(length=20), nullable=False, server_default="medium"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="submitted"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("assigned_to_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_laboratory_feedback_status_severity_created", "laboratory_feedback", ["status", "severity", "created_at"])
    op.create_index("ix_laboratory_feedback_created_by_created", "laboratory_feedback", ["created_by", "created_at"])
    op.create_table(
        "laboratory_feedback_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("feedback_id", sa.Integer(), sa.ForeignKey("laboratory_feedback.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("from_status", sa.String(length=20), nullable=True),
        sa.Column("to_status", sa.String(length=20), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_laboratory_feedback_events_feedback_created", "laboratory_feedback_events", ["feedback_id", "created_at"])
    op.create_table(
        "laboratory_feedback_screenshots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("feedback_id", sa.Integer(), sa.ForeignKey("laboratory_feedback.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("storage_key", sa.String(length=64), nullable=False, unique=True),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=80), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_laboratory_feedback_screenshots_feedback", "laboratory_feedback_screenshots", ["feedback_id"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_feedback_screenshots_feedback", table_name="laboratory_feedback_screenshots")
    op.drop_table("laboratory_feedback_screenshots")
    op.drop_index("ix_laboratory_feedback_events_feedback_created", table_name="laboratory_feedback_events")
    op.drop_table("laboratory_feedback_events")
    op.drop_index("ix_laboratory_feedback_created_by_created", table_name="laboratory_feedback")
    op.drop_index("ix_laboratory_feedback_status_severity_created", table_name="laboratory_feedback")
    op.drop_table("laboratory_feedback")
