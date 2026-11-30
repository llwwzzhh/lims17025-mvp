"""Add semiconductor IC product, lot and test traceability tables."""
from alembic import op
import sqlalchemy as sa

revision = "0004_semiconductor_ic"
down_revision = "0003_equipment_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ic_products",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_code", sa.String(80), nullable=False, unique=True),
        sa.Column("product_name", sa.String(200), nullable=False),
        sa.Column("device_family", sa.String(100), nullable=False),
        sa.Column("process_node", sa.String(60)),
        sa.Column("wafer_size_mm", sa.Integer()),
        sa.Column("package_type", sa.String(100)),
        sa.Column("datasheet_revision", sa.String(40)),
        sa.Column("lifecycle_status", sa.String(30), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ic_products_product_code", "ic_products", ["product_code"])
    op.create_index("ix_ic_products_product_name", "ic_products", ["product_name"])
    op.create_index("ix_ic_products_device_family", "ic_products", ["device_family"])

    op.create_table(
        "ic_lots",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("lot_number", sa.String(100), nullable=False, unique=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id"), nullable=False),
        sa.Column("wafer_lot", sa.String(100)),
        sa.Column("assembly_lot", sa.String(100)),
        sa.Column("wafer_id", sa.String(100)),
        sa.Column("sample_stage", sa.String(30), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("traceability_data", sa.JSON(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
    )
    op.create_index("ix_ic_lots_lot_number", "ic_lots", ["lot_number"])
    op.create_index("ix_ic_lots_product_id", "ic_lots", ["product_id"])
    op.create_index("ix_ic_lots_wafer_lot", "ic_lots", ["wafer_lot"])
    op.create_index("ix_ic_lots_assembly_lot", "ic_lots", ["assembly_lot"])
    op.create_index("ix_ic_lots_sample_stage", "ic_lots", ["sample_stage"])
    op.create_index("ix_ic_lots_status", "ic_lots", ["status"])

    op.create_table(
        "ic_test_programs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("program_code", sa.String(100), nullable=False, unique=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id"), nullable=False),
        sa.Column("revision", sa.String(40), nullable=False),
        sa.Column("test_stage", sa.String(30), nullable=False),
        sa.Column("method_document_id", sa.Integer(), sa.ForeignKey("controlled_documents.id"), nullable=False),
        sa.Column("method_version", sa.String(40), nullable=False),
        sa.Column("test_conditions", sa.JSON(), nullable=False),
        sa.Column("test_limits", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ic_test_programs_program_code", "ic_test_programs", ["program_code"])
    op.create_index("ix_ic_test_programs_product_id", "ic_test_programs", ["product_id"])
    op.create_index("ix_ic_test_programs_test_stage", "ic_test_programs", ["test_stage"])
    op.create_index("ix_ic_test_programs_status", "ic_test_programs", ["status"])

    op.create_table(
        "ic_test_runs",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_number", sa.String(100), nullable=False, unique=True),
        sa.Column("lot_id", sa.Integer(), sa.ForeignKey("ic_lots.id"), nullable=False),
        sa.Column("program_id", sa.Integer(), sa.ForeignKey("ic_test_programs.id"), nullable=False),
        sa.Column("tester_equipment_id", sa.Integer(), sa.ForeignKey("equipment.id")),
        sa.Column("handler_or_prober_id", sa.Integer(), sa.ForeignKey("equipment.id")),
        sa.Column("loadboard_or_probecard_id", sa.Integer(), sa.ForeignKey("equipment.id")),
        sa.Column("temperature_c", sa.Float()),
        sa.Column("supply_voltage_v", sa.Float()),
        sa.Column("operator_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("tested_quantity", sa.Integer(), nullable=False),
        sa.Column("pass_quantity", sa.Integer(), nullable=False),
        sa.Column("fail_quantity", sa.Integer(), nullable=False),
        sa.Column("yield_percent", sa.Float()),
        sa.Column("raw_data_reference", sa.String(500)),
        sa.Column("raw_data_sha256", sa.String(64)),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("notes", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ic_test_runs_run_number", "ic_test_runs", ["run_number"])
    op.create_index("ix_ic_test_runs_lot_id", "ic_test_runs", ["lot_id"])
    op.create_index("ix_ic_test_runs_program_id", "ic_test_runs", ["program_id"])
    op.create_index("ix_ic_test_runs_status", "ic_test_runs", ["status"])

    op.create_table(
        "ic_test_results",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("test_run_id", sa.Integer(), sa.ForeignKey("ic_test_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("unit_identifier", sa.String(120), nullable=False),
        sa.Column("site_number", sa.Integer()),
        sa.Column("x_coordinate", sa.Integer()),
        sa.Column("y_coordinate", sa.Integer()),
        sa.Column("bin_code", sa.String(40)),
        sa.Column("overall_result", sa.String(20), nullable=False),
        sa.Column("measurements", sa.JSON(), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ic_test_results_test_run_id", "ic_test_results", ["test_run_id"])
    op.create_index("ix_ic_test_results_unit_identifier", "ic_test_results", ["unit_identifier"])
    op.create_index("ix_ic_test_results_bin_code", "ic_test_results", ["bin_code"])
    op.create_index("ix_ic_test_results_overall_result", "ic_test_results", ["overall_result"])


def downgrade() -> None:
    op.drop_index("ix_ic_test_results_overall_result", table_name="ic_test_results")
    op.drop_index("ix_ic_test_results_bin_code", table_name="ic_test_results")
    op.drop_index("ix_ic_test_results_unit_identifier", table_name="ic_test_results")
    op.drop_index("ix_ic_test_results_test_run_id", table_name="ic_test_results")
    op.drop_table("ic_test_results")
    op.drop_index("ix_ic_test_runs_status", table_name="ic_test_runs")
    op.drop_index("ix_ic_test_runs_program_id", table_name="ic_test_runs")
    op.drop_index("ix_ic_test_runs_lot_id", table_name="ic_test_runs")
    op.drop_index("ix_ic_test_runs_run_number", table_name="ic_test_runs")
    op.drop_table("ic_test_runs")
    op.drop_index("ix_ic_test_programs_status", table_name="ic_test_programs")
    op.drop_index("ix_ic_test_programs_test_stage", table_name="ic_test_programs")
    op.drop_index("ix_ic_test_programs_product_id", table_name="ic_test_programs")
    op.drop_index("ix_ic_test_programs_program_code", table_name="ic_test_programs")
    op.drop_table("ic_test_programs")
    op.drop_index("ix_ic_lots_status", table_name="ic_lots")
    op.drop_index("ix_ic_lots_sample_stage", table_name="ic_lots")
    op.drop_index("ix_ic_lots_assembly_lot", table_name="ic_lots")
    op.drop_index("ix_ic_lots_wafer_lot", table_name="ic_lots")
    op.drop_index("ix_ic_lots_product_id", table_name="ic_lots")
    op.drop_index("ix_ic_lots_lot_number", table_name="ic_lots")
    op.drop_table("ic_lots")
    op.drop_index("ix_ic_products_device_family", table_name="ic_products")
    op.drop_index("ix_ic_products_product_name", table_name="ic_products")
    op.drop_index("ix_ic_products_product_code", table_name="ic_products")
    op.drop_table("ic_products")
