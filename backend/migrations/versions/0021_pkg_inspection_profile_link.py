"""Link package inspection records to approved inspection profiles."""
from alembic import op
import sqlalchemy as sa

revision = "0021_pkg_inspection_profile_link"
down_revision = "0020_package_inspection_profiles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ic_package_inspections", sa.Column("profile_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_pkg_inspection_profile", "ic_package_inspections", "ic_package_inspection_profiles", ["profile_id"], ["id"])
    op.create_index("ix_ic_package_inspections_profile_id", "ic_package_inspections", ["profile_id"])


def downgrade() -> None:
    op.drop_index("ix_ic_package_inspections_profile_id", table_name="ic_package_inspections")
    op.drop_constraint("fk_pkg_inspection_profile", "ic_package_inspections", type_="foreignkey")
    op.drop_column("ic_package_inspections", "profile_id")
