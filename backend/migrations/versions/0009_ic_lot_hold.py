"""Add controlled hold and release metadata to IC lots."""
from alembic import op
import sqlalchemy as sa

revision = "0009_ic_lot_hold"
down_revision = "0008_opto_nonconformities"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ic_lots", sa.Column("hold_previous_status", sa.String(length=30), nullable=True))
    op.add_column("ic_lots", sa.Column("hold_reason", sa.Text(), nullable=True))
    op.add_column("ic_lots", sa.Column("hold_nc_id", sa.Integer(), nullable=True))
    op.add_column("ic_lots", sa.Column("held_by", sa.Integer(), nullable=True))
    op.add_column("ic_lots", sa.Column("held_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("ic_lots", sa.Column("release_reason", sa.Text(), nullable=True))
    op.add_column("ic_lots", sa.Column("released_by", sa.Integer(), nullable=True))
    op.add_column("ic_lots", sa.Column("released_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key("fk_ic_lots_hold_nc", "ic_lots", "nonconformities", ["hold_nc_id"], ["id"])
    op.create_foreign_key("fk_ic_lots_held_by", "ic_lots", "users", ["held_by"], ["id"])
    op.create_foreign_key("fk_ic_lots_released_by", "ic_lots", "users", ["released_by"], ["id"])
    op.create_index("ix_ic_lots_hold_nc_id", "ic_lots", ["hold_nc_id"])


def downgrade() -> None:
    op.drop_index("ix_ic_lots_hold_nc_id", table_name="ic_lots")
    op.drop_constraint("fk_ic_lots_released_by", "ic_lots", type_="foreignkey")
    op.drop_constraint("fk_ic_lots_held_by", "ic_lots", type_="foreignkey")
    op.drop_constraint("fk_ic_lots_hold_nc", "ic_lots", type_="foreignkey")
    for column in ("released_at", "released_by", "release_reason", "held_at", "held_by", "hold_nc_id", "hold_reason", "hold_previous_status"):
        op.drop_column("ic_lots", column)
