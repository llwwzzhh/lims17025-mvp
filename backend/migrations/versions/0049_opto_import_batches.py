"""Store original laboratory test-system export files and parsed import batches."""
from alembic import op
import sqlalchemy as sa

revision = "0049_opto_import_batches"
down_revision = "0048_opto_raw_readings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_optocoupler_import_batches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("file_format", sa.String(length=10), nullable=False),
        sa.Column("content_type", sa.String(length=200), nullable=True),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("raw_file_data", sa.LargeBinary(), nullable=False),
        sa.Column("column_mapping", sa.JSON(), nullable=False),
        sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id"), nullable=False),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("equipment.id"), nullable=False),
        sa.Column("method_document_id", sa.Integer(), sa.ForeignKey("controlled_documents.id"), nullable=False),
        sa.Column("method_version", sa.String(length=40), nullable=False),
        sa.Column("specification_revision", sa.String(length=40), nullable=False),
        sa.Column("parsed_rows", sa.JSON(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("valid_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("invalid_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="previewed"),
        sa.Column("imported_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("committed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_laboratory_optocoupler_import_batches_sha256", "laboratory_optocoupler_import_batches", ["sha256"])
    op.create_index("ix_laboratory_optocoupler_import_batches_sample_id", "laboratory_optocoupler_import_batches", ["sample_id"])
    op.create_index("ix_laboratory_optocoupler_import_batches_product_id", "laboratory_optocoupler_import_batches", ["product_id"])
    op.create_index("ix_laboratory_optocoupler_import_batches_status", "laboratory_optocoupler_import_batches", ["status"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_optocoupler_import_batches_status", table_name="laboratory_optocoupler_import_batches")
    op.drop_index("ix_laboratory_optocoupler_import_batches_product_id", table_name="laboratory_optocoupler_import_batches")
    op.drop_index("ix_laboratory_optocoupler_import_batches_sample_id", table_name="laboratory_optocoupler_import_batches")
    op.drop_index("ix_laboratory_optocoupler_import_batches_sha256", table_name="laboratory_optocoupler_import_batches")
    op.drop_table("laboratory_optocoupler_import_batches")
