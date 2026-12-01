"""Add package inspection controlled method and NC traceability."""
from alembic import op
import sqlalchemy as sa

revision = "0019_pkg_inspection_controls"
down_revision = "0018_rel_report_revisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("ic_package_inspections", sa.Column("method_document_id", sa.Integer(), nullable=True))
    op.add_column("ic_package_inspections", sa.Column("method_version", sa.String(length=40), nullable=True))
    op.add_column("ic_package_inspections", sa.Column("equipment_id", sa.Integer(), nullable=True))
    op.add_column("ic_package_inspections", sa.Column("nonconformity_id", sa.Integer(), nullable=True))
    op.create_foreign_key("fk_pkg_inspection_method_document", "ic_package_inspections", "controlled_documents", ["method_document_id"], ["id"])
    op.create_foreign_key("fk_pkg_inspection_equipment", "ic_package_inspections", "equipment", ["equipment_id"], ["id"])
    op.create_foreign_key("fk_pkg_inspection_nonconformity", "ic_package_inspections", "nonconformities", ["nonconformity_id"], ["id"])


def downgrade() -> None:
    op.drop_constraint("fk_pkg_inspection_nonconformity", "ic_package_inspections", type_="foreignkey")
    op.drop_constraint("fk_pkg_inspection_equipment", "ic_package_inspections", type_="foreignkey")
    op.drop_constraint("fk_pkg_inspection_method_document", "ic_package_inspections", type_="foreignkey")
    op.drop_column("ic_package_inspections", "nonconformity_id")
    op.drop_column("ic_package_inspections", "equipment_id")
    op.drop_column("ic_package_inspections", "method_version")
    op.drop_column("ic_package_inspections", "method_document_id")
