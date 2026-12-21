"""Create append-only nonconformity investigation and CAPA timeline."""
from alembic import op
import sqlalchemy as sa

revision = "0067_nonconformity_events"
down_revision = "0066_lab_rel_correction_impact"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nonconformity_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("nonconformity_id", sa.Integer(), sa.ForeignKey("nonconformities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_type", sa.String(length=60), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_nonconformity_events_nc_created", "nonconformity_events", ["nonconformity_id", "created_at"])
    op.create_index("ix_nonconformity_events_nonconformity_id", "nonconformity_events", ["nonconformity_id"])
    op.create_index("ix_nonconformity_events_event_type", "nonconformity_events", ["event_type"])
    op.create_index("ix_nonconformity_events_created_at", "nonconformity_events", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_nonconformity_events_created_at", table_name="nonconformity_events")
    op.drop_index("ix_nonconformity_events_event_type", table_name="nonconformity_events")
    op.drop_index("ix_nonconformity_events_nonconformity_id", table_name="nonconformity_events")
    op.drop_index("ix_nonconformity_events_nc_created", table_name="nonconformity_events")
    op.drop_table("nonconformity_events")
