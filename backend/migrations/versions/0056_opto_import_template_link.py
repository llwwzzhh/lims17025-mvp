"""Record the exact mapping-template version used by each import batch."""
from alembic import op
import sqlalchemy as sa

revision = "0056_opto_import_template_link"
down_revision = "0055_opto_import_templates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("laboratory_optocoupler_import_batches", sa.Column("template_id", sa.Integer(), nullable=True))
    op.add_column("laboratory_optocoupler_import_batches", sa.Column("template_snapshot", sa.JSON(), nullable=False, server_default="{}"))
    op.create_foreign_key("fk_opto_import_batch_template", "laboratory_optocoupler_import_batches", "laboratory_optocoupler_import_templates", ["template_id"], ["id"])
    op.create_index("ix_laboratory_optocoupler_import_batches_template_id", "laboratory_optocoupler_import_batches", ["template_id"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_optocoupler_import_batches_template_id", table_name="laboratory_optocoupler_import_batches")
    op.drop_constraint("fk_opto_import_batch_template", "laboratory_optocoupler_import_batches", type_="foreignkey")
    op.drop_column("laboratory_optocoupler_import_batches", "template_snapshot")
    op.drop_column("laboratory_optocoupler_import_batches", "template_id")
