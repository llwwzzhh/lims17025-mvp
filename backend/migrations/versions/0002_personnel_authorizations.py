"""Add personnel authorization records."""
from alembic import op
import sqlalchemy as sa

revision = "0002_personnel_authorizations"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "personnel_authorizations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("test_type", sa.String(120), nullable=False),
        sa.Column("method_code", sa.String(120), nullable=False),
        sa.Column("scope_description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="active"),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("authorized_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("evidence_reference", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_personnel_authorizations_user_id", "personnel_authorizations", ["user_id"])
    op.create_index("ix_personnel_authorizations_test_type", "personnel_authorizations", ["test_type"])
    op.create_index("ix_personnel_authorizations_method_code", "personnel_authorizations", ["method_code"])
    op.create_index("ix_personnel_authorizations_status", "personnel_authorizations", ["status"])


def downgrade() -> None:
    op.drop_index("ix_personnel_authorizations_status", table_name="personnel_authorizations")
    op.drop_index("ix_personnel_authorizations_method_code", table_name="personnel_authorizations")
    op.drop_index("ix_personnel_authorizations_test_type", table_name="personnel_authorizations")
    op.drop_index("ix_personnel_authorizations_user_id", table_name="personnel_authorizations")
    op.drop_table("personnel_authorizations")
