"""Create equipment usage records linked to laboratory tasks."""
from alembic import op
import sqlalchemy as sa

revision = "0135_equipment_usage_records"
down_revision = "0134_task_cancellation_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "equipment_usage_records" not in set(inspector.get_table_names()):
        op.create_table(
            "equipment_usage_records",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("equipment.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("task_id", sa.Integer(), sa.ForeignKey("test_tasks.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("operator_user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("end_status", sa.String(length=20), nullable=True),
            sa.Column("purpose", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("task_id", name="uq_equipment_usage_task"),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("equipment_usage_records")}
    if "ix_equipment_usage_equipment_started" not in indexes:
        op.create_index(
            "ix_equipment_usage_equipment_started",
            "equipment_usage_records",
            ["equipment_id", "started_at"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    if "equipment_usage_records" not in set(sa.inspect(bind).get_table_names()):
        return
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("equipment_usage_records")}
    if "ix_equipment_usage_equipment_started" in indexes:
        op.drop_index("ix_equipment_usage_equipment_started", table_name="equipment_usage_records")
    op.drop_table("equipment_usage_records")
