"""Store immutable outsourced test report submissions and reviews."""
from alembic import op
import sqlalchemy as sa

revision = "0115_external_test_results"
down_revision = "0114_task_external_provider"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("external_test_result_submissions"):
        op.create_table(
            "external_test_result_submissions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("task_id", sa.Integer(), sa.ForeignKey("test_tasks.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("provider_id", sa.Integer(), sa.ForeignKey("laboratory_external_providers.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("report_number", sa.String(120), nullable=False),
            sa.Column("report_date", sa.DateTime(timezone=True), nullable=False),
            sa.Column("archive_reference", sa.String(500), nullable=False),
            sa.Column("file_name", sa.String(255), nullable=False),
            sa.Column("file_sha256", sa.String(64), nullable=False),
            sa.Column("result_summary", sa.Text(), nullable=False),
            sa.Column("received_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("task_id", "report_number", name="uq_external_result_task_report"),
        )
    inspector = sa.inspect(bind)
    indexes = {item["name"] for item in inspector.get_indexes("external_test_result_submissions")}
    for name, columns in (
        ("ix_external_test_result_submissions_task_id", ["task_id"]),
        ("ix_external_test_result_submissions_provider_id", ["provider_id"]),
    ):
        if name not in indexes:
            op.create_index(name, "external_test_result_submissions", columns)

    if not inspector.has_table("external_test_result_reviews"):
        op.create_table(
            "external_test_result_reviews",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("submission_id", sa.Integer(), sa.ForeignKey("external_test_result_submissions.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("decision", sa.String(20), nullable=False),
            sa.Column("review_notes", sa.Text(), nullable=False),
            sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("submission_id", name="uq_external_result_review_submission"),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("external_test_result_reviews")}
    if "ix_external_test_result_reviews_submission_id" not in indexes:
        op.create_index("ix_external_test_result_reviews_submission_id", "external_test_result_reviews", ["submission_id"])


def downgrade() -> None:
    op.drop_index("ix_external_test_result_reviews_submission_id", table_name="external_test_result_reviews")
    op.drop_table("external_test_result_reviews")
    op.drop_index("ix_external_test_result_submissions_provider_id", table_name="external_test_result_submissions")
    op.drop_index("ix_external_test_result_submissions_task_id", table_name="external_test_result_submissions")
    op.drop_table("external_test_result_submissions")
