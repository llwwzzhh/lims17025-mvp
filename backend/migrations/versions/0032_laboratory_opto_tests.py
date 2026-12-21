"""Create customer-sample optocoupler measurements for independent laboratory work."""
from alembic import op
import sqlalchemy as sa

revision = "0032_laboratory_opto_tests"
down_revision = "0031_sample_retention"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_optocoupler_test_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id"), nullable=False),
        sa.Column("unit_identifier", sa.String(length=120), nullable=False),
        sa.Column("parameter_code", sa.String(length=60), nullable=False),
        sa.Column("measured_value", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=30), nullable=False),
        sa.Column("lower_limit", sa.Float(), nullable=True),
        sa.Column("upper_limit", sa.Float(), nullable=True),
        sa.Column("verdict", sa.String(length=20), nullable=False),
        sa.Column("test_conditions", sa.JSON(), nullable=False),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("equipment.id"), nullable=False),
        sa.Column("method_document_id", sa.Integer(), sa.ForeignKey("controlled_documents.id"), nullable=False),
        sa.Column("method_version", sa.String(length=40), nullable=False),
        sa.Column("specification_revision", sa.String(length=40), nullable=False),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=False),
    )
    for col in ("sample_id", "product_id", "unit_identifier", "parameter_code", "verdict", "equipment_id"):
        op.create_index(f"ix_laboratory_optocoupler_test_records_{col}", "laboratory_optocoupler_test_records", [col])
    op.add_column("nonconformities", sa.Column("laboratory_optocoupler_test_record_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_nc_laboratory_opto_test_record",
        "nonconformities",
        "laboratory_optocoupler_test_records",
        ["laboratory_optocoupler_test_record_id"],
        ["id"],
    )
    op.create_index(
        "ix_nonconformities_laboratory_opto_record_id",
        "nonconformities",
        ["laboratory_optocoupler_test_record_id"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_nonconformities_laboratory_opto_record_id", table_name="nonconformities")
    op.drop_constraint("fk_nc_laboratory_opto_test_record", "nonconformities", type_="foreignkey")
    op.drop_column("nonconformities", "laboratory_optocoupler_test_record_id")
    for col in ("equipment_id", "verdict", "parameter_code", "unit_identifier", "product_id", "sample_id"):
        op.drop_index(f"ix_laboratory_optocoupler_test_records_{col}", table_name="laboratory_optocoupler_test_records")
    op.drop_table("laboratory_optocoupler_test_records")
