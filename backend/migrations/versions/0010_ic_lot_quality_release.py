"""Add final quality release authorization fields to IC lots."""
from alembic import op
import sqlalchemy as sa

revision = "0010_ic_lot_quality_release"
down_revision = "0009_ic_lot_hold"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ic_lots", sa.Column("quality_release_reason", sa.Text(), nullable=True))
    op.add_column("ic_lots", sa.Column("quality_released_by", sa.Integer(), nullable=True))
    op.add_column("ic_lots", sa.Column("quality_released_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        "fk_ic_lots_quality_released_by", "ic_lots", "users",
        ["quality_released_by"], ["id"],
    )


def downgrade() -> None:
    op.drop_constraint("fk_ic_lots_quality_released_by", "ic_lots", type_="foreignkey")
    op.drop_column("ic_lots", "quality_released_at")
    op.drop_column("ic_lots", "quality_released_by")
    op.drop_column("ic_lots", "quality_release_reason")
