"""Add immutable uploaded evidence to nonconformity investigations."""
from alembic import op
import sqlalchemy as sa

revision = "0068_nonconformity_evidence"
down_revision = "0067_nonconformity_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nonconformity_evidence",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("nonconformity_id", sa.Integer(), sa.ForeignKey("nonconformities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("event_id", sa.Integer(), sa.ForeignKey("nonconformity_events.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("media_type", sa.String(length=100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=100), nullable=False, unique=True),
        sa.Column("evidence_type", sa.String(length=60), nullable=False, server_default="investigation"),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_nonconformity_evidence_nonconformity_id", "nonconformity_evidence", ["nonconformity_id"])
    op.create_index("ix_nonconformity_evidence_event_id", "nonconformity_evidence", ["event_id"])
    op.create_index("ix_nonconformity_evidence_sha256", "nonconformity_evidence", ["sha256"])


def downgrade() -> None:
    op.drop_index("ix_nonconformity_evidence_sha256", table_name="nonconformity_evidence")
    op.drop_index("ix_nonconformity_evidence_event_id", table_name="nonconformity_evidence")
    op.drop_index("ix_nonconformity_evidence_nonconformity_id", table_name="nonconformity_evidence")
    op.drop_table("nonconformity_evidence")
