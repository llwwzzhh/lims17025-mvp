"""Track management review decision execution."""
from alembic import op
import sqlalchemy as sa
revision = "0076_management_review_actions"
down_revision = "0075_laboratory_risk_opportunities"
branch_labels = None
depends_on = None
def upgrade():
    op.create_table("management_review_actions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("review_id", sa.Integer(), sa.ForeignKey("management_reviews.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("action_code", sa.String(80), nullable=False, unique=True),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("completion_evidence", sa.Text()),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_management_review_actions_review_id","management_review_actions",["review_id"])
    op.create_index("ix_management_review_actions_action_code","management_review_actions",["action_code"])
    op.create_index("ix_management_review_actions_owner_id","management_review_actions",["owner_id"])
    op.create_index("ix_management_review_actions_status","management_review_actions",["status"])
    op.create_table("management_review_action_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("action_id", sa.Integer(), sa.ForeignKey("management_review_actions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_management_review_action_events_action_id","management_review_action_events",["action_id"])
def downgrade():
    op.drop_index("ix_management_review_action_events_action_id",table_name="management_review_action_events")
    op.drop_table("management_review_action_events")
    for name in ["status","owner_id","action_code","review_id"]:
        op.drop_index(f"ix_management_review_actions_{name}",table_name="management_review_actions")
    op.drop_table("management_review_actions")
