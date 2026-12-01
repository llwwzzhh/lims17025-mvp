"""Create controlled laboratory testing capability scope register."""
from alembic import op
import sqlalchemy as sa

revision = "0028_laboratory_capabilities"
down_revision = "0027_sample_custody"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_test_capabilities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("capability_code", sa.String(length=80), nullable=False),
        sa.Column("test_item_code", sa.String(length=80), nullable=False),
        sa.Column("test_item_name", sa.String(length=200), nullable=False),
        sa.Column("product_family", sa.String(length=120), nullable=False),
        sa.Column("package_type", sa.String(length=120), nullable=True),
        sa.Column("method_document_id", sa.Integer(), sa.ForeignKey("controlled_documents.id"), nullable=False),
        sa.Column("method_version", sa.String(length=40), nullable=False),
        sa.Column("range_min", sa.Float(), nullable=True),
        sa.Column("range_max", sa.Float(), nullable=True),
        sa.Column("range_unit", sa.String(length=40), nullable=True),
        sa.Column("uncertainty_statement", sa.String(length=1000), nullable=True),
        sa.Column("test_site", sa.String(length=240), nullable=False),
        sa.Column("accreditation_status", sa.String(length=30), nullable=False, server_default="non_accredited"),
        sa.Column("accreditation_body", sa.String(length=120), nullable=True),
        sa.Column("accreditation_certificate_no", sa.String(length=120), nullable=True),
        sa.Column("accreditation_scope_reference", sa.String(length=500), nullable=True),
        sa.Column("evidence_reference", sa.String(length=500), nullable=True),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="draft"),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("capability_code", name="uq_laboratory_test_capability_code"),
    )
    op.create_index("ix_laboratory_test_capabilities_capability_code", "laboratory_test_capabilities", ["capability_code"])
    op.create_index("ix_laboratory_test_capabilities_test_item_code", "laboratory_test_capabilities", ["test_item_code"])
    op.create_index("ix_laboratory_test_capabilities_product_family", "laboratory_test_capabilities", ["product_family"])
    op.create_index("ix_laboratory_test_capabilities_accreditation_status", "laboratory_test_capabilities", ["accreditation_status"])
    op.create_index("ix_laboratory_test_capabilities_valid_until", "laboratory_test_capabilities", ["valid_until"])
    op.create_index("ix_laboratory_test_capabilities_status", "laboratory_test_capabilities", ["status"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_test_capabilities_status", table_name="laboratory_test_capabilities")
    op.drop_index("ix_laboratory_test_capabilities_valid_until", table_name="laboratory_test_capabilities")
    op.drop_index("ix_laboratory_test_capabilities_accreditation_status", table_name="laboratory_test_capabilities")
    op.drop_index("ix_laboratory_test_capabilities_product_family", table_name="laboratory_test_capabilities")
    op.drop_index("ix_laboratory_test_capabilities_test_item_code", table_name="laboratory_test_capabilities")
    op.drop_index("ix_laboratory_test_capabilities_capability_code", table_name="laboratory_test_capabilities")
    op.drop_table("laboratory_test_capabilities")
