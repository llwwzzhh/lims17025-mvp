"""Initial LIMS schema baseline.

Only tables that existed at the initial baseline are created here. Tables
introduced by later revisions must be excluded from this metadata snapshot
and created by their own explicit revisions.
"""
from alembic import op

from app.models import Base

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

POST_BASELINE_TABLES = {
    "personnel_authorizations",
    "equipment_calibrations",
    "equipment_checks",
    "equipment_maintenance",
    "ic_products",
    "ic_lots",
    "ic_test_programs",
    "ic_test_runs",
    "ic_test_results",
    "ic_reliability_studies",
    "ic_reliability_observations",
    "ic_electrical_measurements",
    "ic_package_inspections",
    "ic_failure_analysis_cases",
    "ic_failure_analysis_events",
    "ic_optocoupler_specifications",
    "ic_optocoupler_test_records",
    "ic_optocoupler_retests",
    "nonconformities",
}


def upgrade() -> None:
    tables = [
        table for table in Base.metadata.sorted_tables
        if table.name not in POST_BASELINE_TABLES
    ]
    Base.metadata.create_all(bind=op.get_bind(), tables=tables)


def downgrade() -> None:
    tables = [
        table for table in reversed(Base.metadata.sorted_tables)
        if table.name not in POST_BASELINE_TABLES
    ]
    Base.metadata.drop_all(bind=op.get_bind(), tables=tables)
