"""Persist immutable, server-verified external report file attachments."""
from alembic import op
import sqlalchemy as sa

revision = "0118_external_result_files"
down_revision = "0117_external_result_nonconformity_links"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("external_test_result_files"):
        op.create_table(
            "external_test_result_files",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("submission_id", sa.Integer(), sa.ForeignKey("external_test_result_submissions.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("storage_key", sa.String(80), nullable=False, unique=True),
            sa.Column("file_name", sa.String(255), nullable=False),
            sa.Column("content_type", sa.String(160), nullable=False),
            sa.Column("size_bytes", sa.BigInteger(), nullable=False),
            sa.Column("sha256", sa.String(64), nullable=False),
            sa.Column("uploaded_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("submission_id", name="uq_external_result_file_submission"),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("external_test_result_files")}
    if "ix_external_test_result_files_submission_id" not in indexes:
        op.create_index("ix_external_test_result_files_submission_id", "external_test_result_files", ["submission_id"])


def downgrade() -> None:
    op.drop_index("ix_external_test_result_files_submission_id", table_name="external_test_result_files")
    op.drop_table("external_test_result_files")
