"""Create private FA attachment metadata."""
from alembic import op
import sqlalchemy as sa

revision = "0015_fa_attachments"
down_revision = "0014_fa_evidence_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ic_failure_analysis_attachments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("case_id", sa.Integer(), sa.ForeignKey("ic_failure_analysis_cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("media_type", sa.String(length=100), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=100), nullable=False),
        sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("size_bytes > 0", name="ck_ic_fa_attachment_positive_size"),
        sa.UniqueConstraint("storage_key", name="uq_ic_fa_attachment_storage_key"),
    )
    op.create_index("ix_ic_failure_analysis_attachments_case_id", "ic_failure_analysis_attachments", ["case_id"])
    op.create_index("ix_ic_failure_analysis_attachments_sha256", "ic_failure_analysis_attachments", ["sha256"])


def downgrade() -> None:
    op.drop_index("ix_ic_failure_analysis_attachments_sha256", table_name="ic_failure_analysis_attachments")
    op.drop_index("ix_ic_failure_analysis_attachments_case_id", table_name="ic_failure_analysis_attachments")
    op.drop_table("ic_failure_analysis_attachments")
