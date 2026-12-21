"""Persist evidence for controlled test task completion."""
from alembic import op
import sqlalchemy as sa

revision = "0133_task_completion_evidence"
down_revision = "0132_laboratory_opto_test_task_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if "test_tasks" not in set(sa.inspect(bind).get_table_names()):
        raise RuntimeError("Test tasks table must exist before adding completion evidence")
    columns = {item["name"] for item in sa.inspect(bind).get_columns("test_tasks")}
    if "completion_evidence" not in columns:
        op.add_column("test_tasks", sa.Column("completion_evidence", sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    if "test_tasks" not in set(sa.inspect(bind).get_table_names()):
        return
    columns = {item["name"] for item in sa.inspect(bind).get_columns("test_tasks")}
    if "completion_evidence" in columns:
        op.drop_column("test_tasks", "completion_evidence")
