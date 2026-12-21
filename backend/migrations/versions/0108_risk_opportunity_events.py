"""Add immutable risk and opportunity lifecycle events."""
from alembic import op
import sqlalchemy as sa

revision = "0108_risk_opportunity_events"
down_revision = "0107_report_code_version_unique"
branch_labels = None
depends_on = "0075_laboratory_risk_opportunities"


def upgrade() -> None:
    op.create_table(
        "laboratory_risk_opportunity_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("risk_opportunity_id", sa.Integer(), sa.ForeignKey("laboratory_risk_opportunities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "ix_laboratory_risk_opportunity_events_risk_opportunity_id",
        "laboratory_risk_opportunity_events",
        ["risk_opportunity_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_laboratory_risk_opportunity_events_risk_opportunity_id",
        table_name="laboratory_risk_opportunity_events",
    )
    op.drop_table("laboratory_risk_opportunity_events")
