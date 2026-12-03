"""Link outsourced test report submissions to laboratory nonconformities."""
from alembic import op
import sqlalchemy as sa

revision = "0117_external_result_nonconformity_links"
down_revision = "0116_external_task_delivery_deadlines"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if not inspector.has_table("external_test_result_nonconformity_links"):
        op.create_table(
            "external_test_result_nonconformity_links",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("submission_id", sa.Integer(), sa.ForeignKey("external_test_result_submissions.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("nonconformity_id", sa.Integer(), sa.ForeignKey("nonconformities.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("rationale", sa.Text(), nullable=False),
            sa.Column("linked_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
            sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("submission_id", "nonconformity_id", name="uq_external_result_nonconformity_link"),
        )
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes("external_test_result_nonconformity_links")}
    for name, columns in (
        ("ix_external_test_result_nonconformity_links_submission_id", ["submission_id"]),
        ("ix_external_test_result_nonconformity_links_nonconformity_id", ["nonconformity_id"]),
    ):
        if name not in indexes:
            op.create_index(name, "external_test_result_nonconformity_links", columns)


def downgrade() -> None:
    op.drop_index("ix_external_test_result_nonconformity_links_nonconformity_id", table_name="external_test_result_nonconformity_links")
    op.drop_index("ix_external_test_result_nonconformity_links_submission_id", table_name="external_test_result_nonconformity_links")
    op.drop_table("external_test_result_nonconformity_links")
