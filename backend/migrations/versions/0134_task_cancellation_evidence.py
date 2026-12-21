"""Persist auditable task cancellation metadata."""
from alembic import op
import sqlalchemy as sa

revision = "0134_task_cancellation_evidence"
down_revision = "0133_task_completion_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "test_tasks" not in set(sa.inspect(bind).get_table_names()):
        raise RuntimeError("Test tasks table must exist before adding cancellation evidence")
    columns = {item["name"] for item in sa.inspect(bind).get_columns("test_tasks")}
    if "cancelled_at" not in columns:
        op.add_column("test_tasks", sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True))
    if "cancellation_reason" not in columns:
        op.add_column("test_tasks", sa.Column("cancellation_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if "test_tasks" not in set(sa.inspect(bind).get_table_names()):
        return
    columns = {item["name"] for item in sa.inspect(bind).get_columns("test_tasks")}
    if "cancellation_reason" in columns:
        op.drop_column("test_tasks", "cancellation_reason")
    if "cancelled_at" in columns:
        op.drop_column("test_tasks", "cancelled_at")
