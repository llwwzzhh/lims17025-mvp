"""Add two-person, evidence-backed sample retention release review."""
from alembic import op
import sqlalchemy as sa

revision = "0110_sample_retention_release"
down_revision = "0109_reliability_study_aliquot"
branch_labels = None
depends_on = None


def upgrade() -> None:
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("sample_retention_plans")}
    additions = [
        sa.Column("release_requested_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("release_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_request_reason", sa.Text(), nullable=True),
        sa.Column("release_request_evidence", sa.String(length=1000), nullable=True),
        sa.Column("released_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("release_approval_evidence", sa.String(length=1000), nullable=True),
    ]
    for column in additions:
        if column.name not in columns:
            op.add_column("sample_retention_plans", column)


def downgrade() -> None:
    columns = {item["name"] for item in sa.inspect(op.get_bind()).get_columns("sample_retention_plans")}
    for name in (
        "release_approval_evidence", "released_at", "released_by",
        "release_request_evidence", "release_request_reason",
        "release_requested_at", "release_requested_by",
    ):
        if name in columns:
            op.drop_column("sample_retention_plans", name)
