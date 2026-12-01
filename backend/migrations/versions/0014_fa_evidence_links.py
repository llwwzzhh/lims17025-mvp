"""Create structured immutable FA evidence links."""
from alembic import op
import sqlalchemy as sa

revision = "0014_fa_evidence_links"
down_revision = "0013_reliability_nc_link"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ic_failure_analysis_evidence",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("case_id", sa.Integer(), sa.ForeignKey("ic_failure_analysis_cases.id", ondelete="CASCADE"), nullable=False),
        sa.Column("document_version_id", sa.Integer(), sa.ForeignKey("document_versions.id"), nullable=True),
        sa.Column("raw_data_record_id", sa.Integer(), sa.ForeignKey("raw_data_records.id"), nullable=True),
        sa.Column("reliability_observation_id", sa.Integer(), sa.ForeignKey("ic_reliability_observations.id"), nullable=True),
        sa.Column("electrical_measurement_id", sa.Integer(), sa.ForeignKey("ic_electrical_measurements.id"), nullable=True),
        sa.Column("package_inspection_id", sa.Integer(), sa.ForeignKey("ic_package_inspections.id"), nullable=True),
        sa.Column("description", sa.String(length=500), nullable=False),
        sa.Column("linked_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "((document_version_id IS NOT NULL)::int + (raw_data_record_id IS NOT NULL)::int + "
            "(reliability_observation_id IS NOT NULL)::int + (electrical_measurement_id IS NOT NULL)::int + "
            "(package_inspection_id IS NOT NULL)::int) = 1",
            name="ck_ic_fa_evidence_exactly_one_source",
        ),
    )
    op.create_index("ix_ic_failure_analysis_evidence_case_id", "ic_failure_analysis_evidence", ["case_id"])
    op.create_index("ix_ic_failure_analysis_evidence_document_version_id", "ic_failure_analysis_evidence", ["document_version_id"])
    op.create_index("ix_ic_failure_analysis_evidence_raw_data_record_id", "ic_failure_analysis_evidence", ["raw_data_record_id"])
    op.create_index("ix_ic_failure_analysis_evidence_reliability_observation_id", "ic_failure_analysis_evidence", ["reliability_observation_id"])
    op.create_index("ix_ic_failure_analysis_evidence_electrical_measurement_id", "ic_failure_analysis_evidence", ["electrical_measurement_id"])
    op.create_index("ix_ic_failure_analysis_evidence_package_inspection_id", "ic_failure_analysis_evidence", ["package_inspection_id"])


def downgrade() -> None:
    op.drop_index("ix_ic_failure_analysis_evidence_package_inspection_id", table_name="ic_failure_analysis_evidence")
    op.drop_index("ix_ic_failure_analysis_evidence_electrical_measurement_id", table_name="ic_failure_analysis_evidence")
    op.drop_index("ix_ic_failure_analysis_evidence_reliability_observation_id", table_name="ic_failure_analysis_evidence")
    op.drop_index("ix_ic_failure_analysis_evidence_raw_data_record_id", table_name="ic_failure_analysis_evidence")
    op.drop_index("ix_ic_failure_analysis_evidence_document_version_id", table_name="ic_failure_analysis_evidence")
    op.drop_index("ix_ic_failure_analysis_evidence_case_id", table_name="ic_failure_analysis_evidence")
    op.drop_table("ic_failure_analysis_evidence")
