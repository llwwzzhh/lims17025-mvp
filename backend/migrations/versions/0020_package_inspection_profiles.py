"""Add controlled package inspection profiles."""
from alembic import op
import sqlalchemy as sa

revision = "0020_package_inspection_profiles"
down_revision = "0019_pkg_inspection_controls"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ic_package_inspection_profiles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("profile_code", sa.String(length=80), nullable=False),
        sa.Column("revision", sa.String(length=40), nullable=False),
        sa.Column("package_type", sa.String(length=100), nullable=False),
        sa.Column("inspection_items", sa.JSON(), nullable=False),
        sa.Column("change_reason", sa.String(length=1000), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="draft"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("profile_code", "revision", name="uq_pkg_inspection_profile_revision"),
    )
    op.create_index("ix_ic_package_inspection_profiles_profile_code", "ic_package_inspection_profiles", ["profile_code"])
    op.create_index("ix_ic_package_inspection_profiles_package_type", "ic_package_inspection_profiles", ["package_type"])
    op.create_index("ix_ic_package_inspection_profiles_status", "ic_package_inspection_profiles", ["status"])


def downgrade() -> None:
    op.drop_index("ix_ic_package_inspection_profiles_status", table_name="ic_package_inspection_profiles")
    op.drop_index("ix_ic_package_inspection_profiles_package_type", table_name="ic_package_inspection_profiles")
    op.drop_index("ix_ic_package_inspection_profiles_profile_code", table_name="ic_package_inspection_profiles")
    op.drop_table("ic_package_inspection_profiles")
