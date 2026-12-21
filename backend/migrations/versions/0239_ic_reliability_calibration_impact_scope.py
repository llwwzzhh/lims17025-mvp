"""Capture IC reliability studies and reports in calibration impact scope."""

from alembic import op

revision = "0239_ic_reliability_calibration_impact_scope"
down_revision = "0238_ic_calibration_impact_evidence_scope"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE equipment_calibration_impact_assessments
        ADD COLUMN IF NOT EXISTS candidate_ic_reliability_study_ids JSON NOT NULL DEFAULT '[]'::json,
        ADD COLUMN IF NOT EXISTS affected_ic_reliability_report_ids JSON NOT NULL DEFAULT '[]'::json
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE equipment_calibration_impact_assessments
        DROP COLUMN IF EXISTS affected_ic_reliability_report_ids,
        DROP COLUMN IF EXISTS candidate_ic_reliability_study_ids
    """)
