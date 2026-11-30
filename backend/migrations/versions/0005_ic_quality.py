"""Add IC reliability, electrical, package inspection and FA tables."""
from alembic import op
import sqlalchemy as sa

revision = "0005_ic_quality"
down_revision = "0004_semiconductor_ic"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table("ic_reliability_studies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("study_number", sa.String(100), nullable=False, unique=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id"), nullable=False),
        sa.Column("lot_id", sa.Integer(), sa.ForeignKey("ic_lots.id"), nullable=False),
        sa.Column("test_standard", sa.String(120), nullable=False),
        sa.Column("test_type", sa.String(60), nullable=False),
        sa.Column("sample_quantity", sa.Integer(), nullable=False),
        sa.Column("stress_conditions", sa.JSON(), nullable=False),
        sa.Column("planned_duration_hours", sa.Float(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("equipment.id")),
        sa.Column("method_document_id", sa.Integer(), sa.ForeignKey("controlled_documents.id"), nullable=False),
        sa.Column("method_version", sa.String(40), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_ic_reliability_studies_study_number", "ic_reliability_studies", ["study_number"])
    op.create_index("ix_ic_reliability_studies_product_id", "ic_reliability_studies", ["product_id"])
    op.create_index("ix_ic_reliability_studies_lot_id", "ic_reliability_studies", ["lot_id"])
    op.create_index("ix_ic_reliability_studies_test_type", "ic_reliability_studies", ["test_type"])
    op.create_index("ix_ic_reliability_studies_status", "ic_reliability_studies", ["status"])

    op.create_table("ic_reliability_observations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("study_id", sa.Integer(), sa.ForeignKey("ic_reliability_studies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("observation_time_hours", sa.Float(), nullable=False),
        sa.Column("unit_identifier", sa.String(120), nullable=False),
        sa.Column("result", sa.String(20), nullable=False),
        sa.Column("measurements", sa.JSON(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("notes", sa.Text()))
    op.create_index("ix_ic_reliability_observations_study_id", "ic_reliability_observations", ["study_id"])
    op.create_index("ix_ic_reliability_observations_unit_identifier", "ic_reliability_observations", ["unit_identifier"])
    op.create_index("ix_ic_reliability_observations_result", "ic_reliability_observations", ["result"])

    op.create_table("ic_electrical_measurements",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id"), nullable=False),
        sa.Column("lot_id", sa.Integer(), sa.ForeignKey("ic_lots.id")),
        sa.Column("unit_identifier", sa.String(120), nullable=False),
        sa.Column("parameter_code", sa.String(100), nullable=False),
        sa.Column("parameter_name", sa.String(200), nullable=False),
        sa.Column("measured_value", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(40), nullable=False),
        sa.Column("lower_limit", sa.Float()),
        sa.Column("upper_limit", sa.Float()),
        sa.Column("specification_revision", sa.String(40), nullable=False, server_default="legacy-uncontrolled"),
        sa.Column("verdict", sa.String(20), nullable=False),
        sa.Column("test_conditions", sa.JSON(), nullable=False),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("equipment.id")),
        sa.Column("method_document_id", sa.Integer(), sa.ForeignKey("controlled_documents.id")),
        sa.Column("method_version", sa.String(40)),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=False))
    for col in ["product_id", "lot_id", "unit_identifier", "parameter_code", "verdict"]:
        op.create_index(f"ix_ic_electrical_measurements_{col}", "ic_electrical_measurements", [col])

    op.create_table("ic_package_inspections",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id"), nullable=False),
        sa.Column("lot_id", sa.Integer(), sa.ForeignKey("ic_lots.id"), nullable=False),
        sa.Column("unit_identifier", sa.String(120), nullable=False),
        sa.Column("package_type", sa.String(100), nullable=False),
        sa.Column("inspection_item", sa.String(160), nullable=False),
        sa.Column("result", sa.String(20), nullable=False),
        sa.Column("defect_code", sa.String(60)),
        sa.Column("evidence_reference", sa.String(500)),
        sa.Column("inspection_data", sa.JSON(), nullable=False),
        sa.Column("inspected_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("inspected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("disposition", sa.String(30), nullable=False))
    op.create_index("ix_ic_package_inspections_product_id", "ic_package_inspections", ["product_id"])
    op.create_index("ix_ic_package_inspections_lot_id", "ic_package_inspections", ["lot_id"])
    op.create_index("ix_ic_package_inspections_unit_identifier", "ic_package_inspections", ["unit_identifier"])
    op.create_index("ix_ic_package_inspections_result", "ic_package_inspections", ["result"])

    op.create_table("ic_failure_analysis_cases",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("case_number", sa.String(100), nullable=False, unique=True),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id"), nullable=False),
        sa.Column("lot_id", sa.Integer(), sa.ForeignKey("ic_lots.id")),
        sa.Column("unit_identifier", sa.String(120), nullable=False),
        sa.Column("source_test_run_id", sa.Integer(), sa.ForeignKey("ic_test_runs.id")),
        sa.Column("failure_symptom", sa.Text(), nullable=False),
        sa.Column("failure_mode", sa.String(160)),
        sa.Column("analysis_method", sa.String(160)),
        sa.Column("root_cause", sa.Text()),
        sa.Column("corrective_action", sa.Text()),
        sa.Column("evidence_references", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("owner_user_id", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)))
    op.create_index("ix_ic_failure_analysis_cases_case_number", "ic_failure_analysis_cases", ["case_number"])
    op.create_index("ix_ic_failure_analysis_cases_product_id", "ic_failure_analysis_cases", ["product_id"])
    op.create_index("ix_ic_failure_analysis_cases_lot_id", "ic_failure_analysis_cases", ["lot_id"])
    op.create_index("ix_ic_failure_analysis_cases_unit_identifier", "ic_failure_analysis_cases", ["unit_identifier"])
    op.create_index("ix_ic_failure_analysis_cases_failure_mode", "ic_failure_analysis_cases", ["failure_mode"])
    op.create_index("ix_ic_failure_analysis_cases_status", "ic_failure_analysis_cases", ["status"])

    op.create_table("ic_failure_analysis_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("case_id", sa.Integer(), sa.ForeignKey("ic_failure_analysis_cases.id"), nullable=False),
        sa.Column("event_type", sa.String(40), nullable=False),
        sa.Column("event_data", sa.JSON(), nullable=False),
        sa.Column("actor_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False))
    op.create_index("ix_ic_failure_analysis_events_case_id", "ic_failure_analysis_events", ["case_id"])
    op.create_index("ix_ic_failure_analysis_events_event_type", "ic_failure_analysis_events", ["event_type"])


def downgrade() -> None:
    op.drop_index("ix_ic_failure_analysis_events_event_type", table_name="ic_failure_analysis_events")
    op.drop_index("ix_ic_failure_analysis_events_case_id", table_name="ic_failure_analysis_events")
    op.drop_table("ic_failure_analysis_events")
    for table, cols in [
        ("ic_failure_analysis_cases", ["status", "failure_mode", "unit_identifier", "lot_id", "product_id", "case_number"]),
        ("ic_package_inspections", ["result", "unit_identifier", "lot_id", "product_id"]),
        ("ic_electrical_measurements", ["verdict", "parameter_code", "unit_identifier", "lot_id", "product_id"]),
        ("ic_reliability_observations", ["result", "unit_identifier", "study_id"]),
        ("ic_reliability_studies", ["status", "test_type", "lot_id", "product_id", "study_number"]),
    ]:
        for col in cols:
            op.drop_index(f"ix_{table}_{col}", table_name=table)
        op.drop_table(table)
