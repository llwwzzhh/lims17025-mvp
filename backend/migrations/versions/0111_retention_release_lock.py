"""Keep release-requested retention plans uniquely reserved."""
from alembic import op
import sqlalchemy as sa

revision = "0111_retention_release_lock"
down_revision = "0110_sample_retention_release"
branch_labels = None
depends_on = None

INDEX_NAME = "uq_sample_retention_plan_active_target"


def _replace_index(predicate: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if "sample_retention_plans" not in inspector.get_table_names():
        raise RuntimeError("sample_retention_plans table is missing")
    indexes = {item["name"] for item in inspector.get_indexes("sample_retention_plans")}
    if INDEX_NAME in indexes:
        op.drop_index(INDEX_NAME, table_name="sample_retention_plans")
    op.create_index(
        INDEX_NAME,
        "sample_retention_plans",
        ["sample_id", sa.text("coalesce(aliquot_id, 0)")],
        unique=True,
        sqlite_where=sa.text(predicate),
        postgresql_where=sa.text(predicate),
    )


def upgrade() -> None:
    _replace_index("status IN ('active', 'release_requested')")


def downgrade() -> None:
    _replace_index("status = 'active'")
