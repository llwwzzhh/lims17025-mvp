"""Backfill the persisted laboratory test stage from controlled task templates."""

from alembic import op

revision = "0241_lab_opto_stage_backfill"
down_revision = "0240_lab_opto_active_use"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        UPDATE laboratory_optocoupler_test_records AS result
           SET test_stage = template.test_type
          FROM test_tasks AS task
          JOIN test_templates AS template ON template.id = task.template_id
         WHERE result.task_id = task.id
           AND result.test_stage = 'other'
    """)


def downgrade() -> None:
    # The previous migration defaulted historical rows to 'other'. Do not erase
    # the more accurate category recovered from the immutable task/template link.
    pass
