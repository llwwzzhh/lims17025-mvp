"""Capture IC electrical and package records in calibration impact scope."""

from alembic import op

revision = "0238_ic_calibration_impact_evidence_scope"
down_revision = "0237_merge_document_retirement_quality_objective_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE equipment_calibration_impact_assessments
        ADD COLUMN IF NOT EXISTS candidate_ic_electrical_measurement_ids JSON NOT NULL DEFAULT '[]'::json,
        ADD COLUMN IF NOT EXISTS candidate_ic_package_inspection_ids JSON NOT NULL DEFAULT '[]'::json
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE equipment_calibration_impact_assessments
        DROP COLUMN IF EXISTS candidate_ic_package_inspection_ids,
        DROP COLUMN IF EXISTS candidate_ic_electrical_measurement_ids
    """)
