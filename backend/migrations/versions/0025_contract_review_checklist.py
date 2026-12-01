"""Add auditable laboratory contract review checklist."""
from alembic import op
import sqlalchemy as sa

revision = "0025_contract_review"
down_revision = "0024_lab_confidentiality"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "contracts",
        sa.Column("review_checklist", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )


def downgrade() -> None:
    op.drop_column("contracts", "review_checklist")
