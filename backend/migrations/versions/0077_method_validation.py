"""Add controlled method validation and verification register."""
from alembic import op
import sqlalchemy as sa
revision="0077_method_validation"
down_revision="0076_management_review_actions"
branch_labels=None
depends_on=None
def upgrade():
    op.create_table("method_validations",
        sa.Column("id",sa.Integer(),primary_key=True),
        sa.Column("validation_code",sa.String(80),nullable=False,unique=True),
        sa.Column("method_document_id",sa.Integer(),sa.ForeignKey("controlled_documents.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("method_version",sa.String(40),nullable=False),
        sa.Column("activity_type",sa.String(20),nullable=False),
        sa.Column("intended_use",sa.Text(),nullable=False),
        sa.Column("product_family",sa.String(120),nullable=False),
        sa.Column("test_stage",sa.String(60),nullable=False),
        sa.Column("characteristics",sa.JSON(),nullable=False),
        sa.Column("acceptance_criteria",sa.JSON(),nullable=False),
        sa.Column("protocol_reference",sa.String(1000),nullable=False),
        sa.Column("evidence_references",sa.JSON(),nullable=False),
        sa.Column("conclusion",sa.Text()),
        sa.Column("status",sa.String(24),nullable=False),
        sa.Column("created_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT"),nullable=False),
        sa.Column("reviewed_by",sa.Integer(),sa.ForeignKey("users.id",ondelete="RESTRICT")),
        sa.Column("reviewed_at",sa.DateTime(timezone=True)),
        sa.Column("created_at",sa.DateTime(timezone=True),nullable=False))
    op.create_index("ix_method_validations_validation_code","method_validations",["validation_code"])
    op.create_index("ix_method_validations_method_document_id","method_validations",["method_document_id"])
    op.create_index("ix_method_validations_product_family","method_validations",["product_family"])
    op.create_index("ix_method_validations_test_stage","method_validations",["test_stage"])
    op.create_index("ix_method_validations_status","method_validations",["status"])
def downgrade():
    for name in ["status","test_stage","product_family","method_document_id","validation_code"]:
        op.drop_index(f"ix_method_validations_{name}",table_name="method_validations")
    op.drop_table("method_validations")
