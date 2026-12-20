"""Persist the laboratory test stage on optocoupler result records."""

from alembic import op
import sqlalchemy as sa

revision = "0241_lab_opto_result_test_stage"
down_revision = "0240_lab_opto_active_use"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "laboratory_optocoupler_test_records",
        sa.Column("test_stage", sa.String(length=30), server_default="other", nullable=False),
    )
    # Preserve the actual controlled test category for task-linked historical results.
    op.execute("""
        UPDATE laboratory_optocoupler_test_records AS result
           SET test_stage = template.test_type
          FROM test_tasks AS task
          JOIN test_templates AS template ON template.id = task.template_id
         WHERE result.task_id = task.id
    """)
    op.create_index(
        "ix_laboratory_optocoupler_test_records_test_stage",
        "laboratory_optocoupler_test_records",
        ["test_stage"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_laboratory_optocoupler_test_records_test_stage",
        table_name="laboratory_optocoupler_test_records",
    )
    op.drop_column("laboratory_optocoupler_test_records", "test_stage")
