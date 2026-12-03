"""Add reviewer rejection outcome to sample disposition workflow."""
from alembic import op
import sqlalchemy as sa

revision = "0112_sample_disposition_rejection"
down_revision = "0111_retention_release_lock"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {item["name"] for item in inspector.get_columns("sample_dispositions")}
    if "rejected_by" not in columns:
        op.add_column("sample_dispositions", sa.Column("rejected_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True))
    if "rejected_at" not in columns:
        op.add_column("sample_dispositions", sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True))
    if "rejection_reason" not in columns:
        op.add_column("sample_dispositions", sa.Column("rejection_reason", sa.Text(), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    columns = {item["name"] for item in inspector.get_columns("sample_dispositions")}
    for name in ("rejection_reason", "rejected_at", "rejected_by"):
        if name in columns:
            op.drop_column("sample_dispositions", name)
