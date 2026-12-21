"""Add optocoupler-specific specification and test record tables."""
from alembic import op
import sqlalchemy as sa

revision = "0006_optocoupler"
down_revision = "0005_ic_quality"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ic_optocoupler_specifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id"), nullable=False),
        sa.Column("channel_count", sa.Integer()),
        sa.Column("output_topology", sa.String(40)),
        sa.Column("isolation_voltage_vrms", sa.Float()),
        sa.Column("ctr_min_percent", sa.Float()),
        sa.Column("ctr_max_percent", sa.Float()),
        sa.Column("led_forward_current_ma", sa.Float()),
        sa.Column("led_forward_voltage_max_v", sa.Float()),
        sa.Column("collector_emitter_voltage_max_v", sa.Float()),
        sa.Column("collector_current_max_ma", sa.Float()),
        sa.Column("collector_emitter_saturation_voltage_max_v", sa.Float()),
        sa.Column("dark_current_max_ua", sa.Float()),
        sa.Column("rise_time_max_us", sa.Float()),
        sa.Column("fall_time_max_us", sa.Float()),
        sa.Column("propagation_delay_max_us", sa.Float()),
        sa.Column("cmti_min_kv_per_us", sa.Float()),
        sa.Column("isolation_resistance_min_gohm", sa.Float()),
        sa.Column("input_output_capacitance_max_pf", sa.Float()),
        sa.Column("led_reverse_voltage_max_v", sa.Float()),
        sa.Column("collector_emitter_breakdown_min_v", sa.Float()),
        sa.Column("operating_temperature_min_c", sa.Float()),
        sa.Column("operating_temperature_max_c", sa.Float()),
        sa.Column("creepage_distance_min_mm", sa.Float()),
        sa.Column("clearance_distance_min_mm", sa.Float()),
        sa.Column("specification_revision", sa.String(40), nullable=False),
        sa.Column("acceptance_limits", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, server_default="draft"),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("notes", sa.String(1000)),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ic_optocoupler_specifications_product_id", "ic_optocoupler_specifications", ["product_id"])
    op.create_unique_constraint("uq_ic_opto_product_spec_revision", "ic_optocoupler_specifications", ["product_id", "specification_revision"])
    op.create_index("ix_ic_optocoupler_specifications_status", "ic_optocoupler_specifications", ["status"])

    op.create_table(
        "ic_optocoupler_test_records",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id"), nullable=False),
        sa.Column("lot_id", sa.Integer(), sa.ForeignKey("ic_lots.id"), nullable=False),
        sa.Column("unit_identifier", sa.String(120), nullable=False),
        sa.Column("parameter_code", sa.String(60), nullable=False),
        sa.Column("measured_value", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(30), nullable=False),
        sa.Column("lower_limit", sa.Float()),
        sa.Column("upper_limit", sa.Float()),
        sa.Column("verdict", sa.String(20), nullable=False),
        sa.Column("test_conditions", sa.JSON(), nullable=False),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("equipment.id")),
        sa.Column("method_document_id", sa.Integer(), sa.ForeignKey("controlled_documents.id"), nullable=False),
        sa.Column("method_version", sa.String(40), nullable=False),
        sa.Column("specification_revision", sa.String(40), nullable=False),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=False),
    )
    for col in ["product_id", "lot_id", "unit_identifier", "parameter_code", "verdict"]:
        op.create_index(f"ix_ic_optocoupler_test_records_{col}", "ic_optocoupler_test_records", [col])


def downgrade() -> None:
    for col in ["verdict", "parameter_code", "unit_identifier", "lot_id", "product_id"]:
        op.drop_index(f"ix_ic_optocoupler_test_records_{col}", table_name="ic_optocoupler_test_records")
    op.drop_table("ic_optocoupler_test_records")
    op.drop_index("ix_ic_optocoupler_specifications_status", table_name="ic_optocoupler_specifications")
    op.drop_constraint("uq_ic_opto_product_spec_revision", "ic_optocoupler_specifications", type_="unique")
    op.drop_index("ix_ic_optocoupler_specifications_product_id", table_name="ic_optocoupler_specifications")
    op.drop_table("ic_optocoupler_specifications")
