"""Add independently approved sample aliquot preparation."""
from alembic import op
import sqlalchemy as sa

revision = "0028_sample_aliquot"
down_revision = "0027_sample_custody"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "sample_aliquots" not in sa.inspect(op.get_bind()).get_table_names():
        op.create_table(
            "sample_aliquots",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=False),
            sa.Column("aliquot_code", sa.String(length=100), nullable=False),
            sa.Column("quantity", sa.Integer(), nullable=False),
            sa.Column("unit", sa.String(length=20), nullable=False, server_default="pcs"),
            sa.Column("purpose", sa.String(length=240), nullable=False),
            sa.Column("preparation_method_document_id", sa.Integer(), sa.ForeignKey("controlled_documents.id"), nullable=False),
            sa.Column("preparation_method_version", sa.String(length=40), nullable=False),
            sa.Column("preparation_condition", sa.Text(), nullable=False),
            sa.Column("storage_location", sa.String(length=200), nullable=False),
            sa.Column("status", sa.String(length=30), nullable=False, server_default="draft"),
            sa.Column("prepared_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
            sa.Column("prepared_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
            sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
            sa.UniqueConstraint("aliquot_code", name="uq_sample_aliquots_aliquot_code"),
        )
        op.create_index("ix_sample_aliquots_sample_id", "sample_aliquots", ["sample_id"])
        op.create_index("ix_sample_aliquots_aliquot_code", "sample_aliquots", ["aliquot_code"], unique=True)
        op.create_index("ix_sample_aliquots_status", "sample_aliquots", ["status"])


def downgrade() -> None:
    if "sample_aliquots" in sa.inspect(op.get_bind()).get_table_names():
        op.drop_index("ix_sample_aliquots_status", table_name="sample_aliquots")
        op.drop_index("ix_sample_aliquots_aliquot_code", table_name="sample_aliquots")
        op.drop_index("ix_sample_aliquots_sample_id", table_name="sample_aliquots")
        op.drop_table("sample_aliquots")
