"""Track outsourced task delivery deadlines and immutable change history."""
from alembic import op
import sqlalchemy as sa

revision = "0116_external_task_delivery_deadlines"
down_revision = "0115_external_test_results"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if inspector.has_table("test_tasks"):
        columns = {item["name"] for item in inspector.get_columns("test_tasks")}
        if "external_due_at" not in columns:
            op.add_column("test_tasks", sa.Column("external_due_at", sa.DateTime(timezone=True), nullable=True))
        indexes = {item["name"] for item in sa.inspect(bind).get_indexes("test_tasks")}
        if "ix_test_tasks_external_due_at" not in indexes:
            op.create_index("ix_test_tasks_external_due_at", "test_tasks", ["external_due_at"])

    inspector = sa.inspect(bind)
    if not inspector.has_table("external_task_delivery_deadline_events"):
        op.create_table(
            "external_task_delivery_deadline_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("task_id", sa.Integer(), sa.ForeignKey("test_tasks.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("previous_due_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("new_due_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("change_reason", sa.Text(), nullable=False),
            sa.Column("changed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("external_task_delivery_deadline_events")}
    if "ix_external_task_delivery_deadline_events_task_id" not in indexes:
        op.create_index("ix_external_task_delivery_deadline_events_task_id", "external_task_delivery_deadline_events", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_external_task_delivery_deadline_events_task_id", table_name="external_task_delivery_deadline_events")
    op.drop_table("external_task_delivery_deadline_events")
    op.drop_index("ix_test_tasks_external_due_at", table_name="test_tasks")
    op.drop_column("test_tasks", "external_due_at")
