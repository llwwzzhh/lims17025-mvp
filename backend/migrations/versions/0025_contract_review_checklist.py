"""Add auditable laboratory contract review checklist."""
from alembic import op
import sqlalchemy as sa

revision = "0025_contract_review"
down_revision = "0024_lab_confidentiality"
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing_columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("contracts")}
    if "review_checklist" not in existing_columns:
        op.add_column(
            "contracts",
            sa.Column("review_checklist", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
        )


def downgrade() -> None:
    existing_columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("contracts")}
    if "review_checklist" in existing_columns:
        op.drop_column("contracts", "review_checklist")
