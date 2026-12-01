"""Add risk classification to nonconformities."""
from alembic import op
import sqlalchemy as sa

revision = "0041_nc_risk_level"
down_revision = "0040_nc_effect_verify"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("nonconformities", sa.Column("risk_level", sa.String(length=20), nullable=False, server_default="medium"))
    op.add_column("nonconformities", sa.Column("risk_assessment", sa.Text(), nullable=True))
    op.create_index("ix_nonconformities_risk_level", "nonconformities", ["risk_level"])


def downgrade() -> None:
    op.drop_index("ix_nonconformities_risk_level", table_name="nonconformities")
    op.drop_column("nonconformities", "risk_assessment")
    op.drop_column("nonconformities", "risk_level")
