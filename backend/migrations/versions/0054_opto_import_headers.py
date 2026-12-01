"""Persist detected source headers for laboratory test export batches."""
from alembic import op
import sqlalchemy as sa

revision = "0054_opto_import_headers"
down_revision = "0053_opto_source_verdict"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "laboratory_optocoupler_import_batches",
        sa.Column("source_headers", sa.JSON(), nullable=False, server_default="[]"),
    )


def downgrade() -> None:
    op.drop_column("laboratory_optocoupler_import_batches", "source_headers")
