"""Add independent approval lifecycle to raw-data corrections."""
from alembic import op
import sqlalchemy as sa

revision = "0138_data_correction_review"
down_revision = "0137_data_correction_value_digests"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    columns = {item["name"] for item in sa.inspect(bind).get_columns("data_corrections")}
    if "status" not in columns:
        op.add_column("data_corrections", sa.Column("status", sa.String(length=20), nullable=False, server_default="approved"))
    if "reviewed_by" not in columns:
        op.add_column("data_corrections", sa.Column("reviewed_by", sa.Integer(), nullable=True))
    foreign_keys = sa.inspect(bind).get_foreign_keys("data_corrections")
    if not any(item.get("constrained_columns") == ["reviewed_by"] and item.get("referred_table") == "users" for item in foreign_keys):
        op.create_foreign_key("fk_data_corrections_reviewed_by_users", "data_corrections", "users", ["reviewed_by"], ["id"])
    if "reviewed_at" not in columns:
        op.add_column("data_corrections", sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
    if "review_notes" not in columns:
        op.add_column("data_corrections", sa.Column("review_notes", sa.Text(), nullable=True))
    op.execute("UPDATE data_corrections SET status = 'approved' WHERE status IS NULL")
    op.alter_column("data_corrections", "status", server_default="pending")
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("data_corrections")}
    if "ix_data_corrections_status" not in indexes:
        op.create_index("ix_data_corrections_status", "data_corrections", ["status"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("data_corrections")}
    if "ix_data_corrections_status" in indexes:
        op.drop_index("ix_data_corrections_status", table_name="data_corrections")
    columns = {item["name"] for item in sa.inspect(bind).get_columns("data_corrections")}
    if "review_notes" in columns:
        op.drop_column("data_corrections", "review_notes")
    if "reviewed_at" in columns:
        op.drop_column("data_corrections", "reviewed_at")
    if "reviewed_by" in columns:
        foreign_keys = sa.inspect(bind).get_foreign_keys("data_corrections")
        for foreign_key in foreign_keys:
            if foreign_key.get("constrained_columns") == ["reviewed_by"] and foreign_key.get("referred_table") == "users" and foreign_key.get("name"):
                op.drop_constraint(foreign_key["name"], "data_corrections", type_="foreignkey")
        op.drop_column("data_corrections", "reviewed_by")
    if "status" in columns:
        op.drop_column("data_corrections", "status")
