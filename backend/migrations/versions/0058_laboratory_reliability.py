"""Add customer-sample reliability studies, observations and source-file staging."""
from alembic import op
import sqlalchemy as sa

revision = "0058_laboratory_reliability"
down_revision = "0057_laboratory_opto_retests"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_reliability_studies",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("study_number", sa.String(length=100), nullable=False),
        sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=False),
        sa.Column("product_id", sa.Integer(), sa.ForeignKey("ic_products.id"), nullable=False),
        sa.Column("sample_quantity", sa.Integer(), nullable=False),
        sa.Column("test_standard", sa.String(length=120), nullable=False),
        sa.Column("test_type", sa.String(length=60), nullable=False),
        sa.Column("stress_conditions", sa.JSON(), nullable=False),
        sa.Column("planned_duration_hours", sa.Float(), nullable=False),
        sa.Column("planned_observation_hours", sa.JSON(), nullable=False),
        sa.Column("specification_revision", sa.String(length=40), nullable=False),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("equipment.id"), nullable=False),
        sa.Column("method_document_id", sa.Integer(), sa.ForeignKey("controlled_documents.id"), nullable=False),
        sa.Column("method_version", sa.String(length=40), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("study_number", name="uq_laboratory_reliability_study_number"),
    )
    op.create_index("ix_laboratory_reliability_studies_study_number", "laboratory_reliability_studies", ["study_number"])
    op.create_index("ix_laboratory_reliability_studies_sample_id", "laboratory_reliability_studies", ["sample_id"])
    op.create_index("ix_laboratory_reliability_studies_product_id", "laboratory_reliability_studies", ["product_id"])
    op.create_index("ix_laboratory_reliability_studies_test_type", "laboratory_reliability_studies", ["test_type"])
    op.create_index("ix_laboratory_reliability_studies_status", "laboratory_reliability_studies", ["status"])
    op.create_index("ix_lab_reliability_sample_status", "laboratory_reliability_studies", ["sample_id", "status"])

    op.create_table(
        "laboratory_reliability_import_batches",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("study_id", sa.Integer(), sa.ForeignKey("laboratory_reliability_studies.id"), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("file_format", sa.String(length=10), nullable=False),
        sa.Column("content_type", sa.String(length=200), nullable=True),
        sa.Column("file_size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("raw_file_data", sa.LargeBinary(), nullable=False),
        sa.Column("source_headers", sa.JSON(), nullable=False),
        sa.Column("column_mapping", sa.JSON(), nullable=False),
        sa.Column("parsed_rows", sa.JSON(), nullable=False),
        sa.Column("row_count", sa.Integer(), nullable=False),
        sa.Column("valid_count", sa.Integer(), nullable=False),
        sa.Column("invalid_count", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("imported_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("committed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("committed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_laboratory_reliability_import_batches_study_id", "laboratory_reliability_import_batches", ["study_id"])
    op.create_index("ix_laboratory_reliability_import_batches_sha256", "laboratory_reliability_import_batches", ["sha256"])
    op.create_index("ix_laboratory_reliability_import_batches_status", "laboratory_reliability_import_batches", ["status"])
    op.create_index("ix_lab_reliability_import_study_status", "laboratory_reliability_import_batches", ["study_id", "status"])

    op.create_table(
        "laboratory_reliability_observations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("study_id", sa.Integer(), sa.ForeignKey("laboratory_reliability_studies.id"), nullable=False),
        sa.Column("unit_identifier", sa.String(length=120), nullable=False),
        sa.Column("observation_time_hours", sa.Float(), nullable=False),
        sa.Column("result", sa.String(length=20), nullable=False),
        sa.Column("measurements", sa.JSON(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("measurement_time_basis", sa.String(length=30), nullable=False),
        sa.Column("import_batch_id", sa.Integer(), sa.ForeignKey("laboratory_reliability_import_batches.id"), nullable=True),
        sa.Column("source_file_row", sa.Integer(), nullable=True),
        sa.Column("recorded_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.UniqueConstraint("study_id", "unit_identifier", "observation_time_hours", name="uq_lab_reliability_unit_timepoint"),
    )
    op.create_index("ix_laboratory_reliability_observations_study_id", "laboratory_reliability_observations", ["study_id"])
    op.create_index("ix_laboratory_reliability_observations_unit_identifier", "laboratory_reliability_observations", ["unit_identifier"])
    op.create_index("ix_laboratory_reliability_observations_result", "laboratory_reliability_observations", ["result"])
    op.create_index("ix_laboratory_reliability_observations_import_batch_id", "laboratory_reliability_observations", ["import_batch_id"])
    op.create_index("ix_lab_reliability_observation_result", "laboratory_reliability_observations", ["study_id", "result"])


def downgrade() -> None:
    op.drop_index("ix_lab_reliability_observation_result", table_name="laboratory_reliability_observations")
    op.drop_index("ix_laboratory_reliability_observations_import_batch_id", table_name="laboratory_reliability_observations")
    op.drop_index("ix_laboratory_reliability_observations_result", table_name="laboratory_reliability_observations")
    op.drop_index("ix_laboratory_reliability_observations_unit_identifier", table_name="laboratory_reliability_observations")
    op.drop_index("ix_laboratory_reliability_observations_study_id", table_name="laboratory_reliability_observations")
    op.drop_table("laboratory_reliability_observations")
    op.drop_index("ix_lab_reliability_import_study_status", table_name="laboratory_reliability_import_batches")
    op.drop_index("ix_laboratory_reliability_import_batches_status", table_name="laboratory_reliability_import_batches")
    op.drop_index("ix_laboratory_reliability_import_batches_sha256", table_name="laboratory_reliability_import_batches")
    op.drop_index("ix_laboratory_reliability_import_batches_study_id", table_name="laboratory_reliability_import_batches")
    op.drop_table("laboratory_reliability_import_batches")
    op.drop_index("ix_lab_reliability_sample_status", table_name="laboratory_reliability_studies")
    op.drop_index("ix_laboratory_reliability_studies_status", table_name="laboratory_reliability_studies")
    op.drop_index("ix_laboratory_reliability_studies_test_type", table_name="laboratory_reliability_studies")
    op.drop_index("ix_laboratory_reliability_studies_product_id", table_name="laboratory_reliability_studies")
    op.drop_index("ix_laboratory_reliability_studies_sample_id", table_name="laboratory_reliability_studies")
    op.drop_index("ix_laboratory_reliability_studies_study_number", table_name="laboratory_reliability_studies")
    op.drop_table("laboratory_reliability_studies")
