"""Link outsourced test tasks to an approved external provider."""
from alembic import op
import sqlalchemy as sa

revision = "0114_task_external_provider"
down_revision = "0113_external_provider_control"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("test_tasks"):
        return
    columns = {item["name"] for item in inspector.get_columns("test_tasks")}
    if "external_provider_id" not in columns:
        op.add_column(
            "test_tasks",
            sa.Column(
                "external_provider_id",
                sa.Integer(),
                sa.ForeignKey("laboratory_external_providers.id", ondelete="RESTRICT"),
                nullable=True,
            ),
        )
    indexes = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("test_tasks")}
    if "ix_test_tasks_external_provider_id" not in indexes:
        op.create_index("ix_test_tasks_external_provider_id", "test_tasks", ["external_provider_id"])


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("test_tasks"):
        return
    indexes = {item["name"] for item in inspector.get_indexes("test_tasks")}
    if "ix_test_tasks_external_provider_id" in indexes:
        op.drop_index("ix_test_tasks_external_provider_id", table_name="test_tasks")
    columns = {item["name"] for item in inspector.get_columns("test_tasks")}
    if "external_provider_id" in columns:
        op.drop_column("test_tasks", "external_provider_id")
