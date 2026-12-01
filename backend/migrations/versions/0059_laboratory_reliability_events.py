"""Add append-only lifecycle events for independent-lab reliability studies."""
from alembic import op
import sqlalchemy as sa

revision = "0059_laboratory_reliability_events"
down_revision = "0058_laboratory_reliability"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_reliability_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("study_id", sa.Integer(), sa.ForeignKey("laboratory_reliability_studies.id"), nullable=False),
        sa.Column("event_type", sa.String(length=30), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("event_data", sa.JSON(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_laboratory_reliability_events_study_id", "laboratory_reliability_events", ["study_id"])
    op.create_index("ix_laboratory_reliability_events_event_type", "laboratory_reliability_events", ["event_type"])
    op.create_index("ix_lab_reliability_event_study_time", "laboratory_reliability_events", ["study_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_lab_reliability_event_study_time", table_name="laboratory_reliability_events")
    op.drop_index("ix_laboratory_reliability_events_event_type", table_name="laboratory_reliability_events")
    op.drop_index("ix_laboratory_reliability_events_study_id", table_name="laboratory_reliability_events")
    op.drop_table("laboratory_reliability_events")
