"""Initial LIMS schema baseline.

Only tables that existed at the initial baseline are created here. Tables
introduced by later revisions must be excluded from this metadata snapshot
and created by their own explicit revisions.
"""
from alembic import op
import sqlalchemy as sa

from app.models import Base

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

POST_BASELINE_TABLES = {
    "ic_product_lifecycle_events",
    "audit_finding_nonconformity_links",
    "document_read_assignments",
    "document_read_assignment_events",
    "environmental_condition_limits",
    "environmental_condition_readings",
    "internal_audits",
    "management_reviews",
    "management_review_actions",
    "management_review_action_events",
    "measurement_uncertainty_assessments",
    "method_validations",
    "method_change_impact_assessments",
    "method_change_impact_events",
    "quality_objectives",
    "quality_objective_measurements",
    "quality_objective_nonconformity_links",
    "laboratory_risk_opportunities",
    "laboratory_risk_opportunity_events",
    "equipment_calibration_report_restrictions",
    "equipment_calibration_report_restriction_notices",
    "nonconformity_events",
    "nonconformity_evidence",
    "capa_due_date_extensions",
    "capa_reminders",
    "capa_evidence_links",
    "laboratory_optocoupler_legacy_snapshot_verifications",
    "laboratory_optocoupler_legacy_delivery_artifacts",
    "equipment_calibration_retest_work_items",
    "equipment_calibration_certificate_files",
    "capa_actions",
    "external_task_delivery_deadline_events",
    "external_test_result_nonconformity_links",
    "external_test_result_files",
    "laboratory_impartiality_risks",
    "laboratory_confidentiality_records",
    "laboratory_technical_scopes",
    "laboratory_external_providers",
    "laboratory_external_provider_evaluations",
    "laboratory_external_assessments",
    "laboratory_external_assessment_events",
    "laboratory_external_assessment_finding_links",
    "external_test_result_submissions",
    "external_test_result_reviews",
    "document_version_files",
    "equipment_usage_records",
    "test_tasks",
    "proficiency_testing_programs",
    "proficiency_testing_submissions",
    "proficiency_testing_evaluations",
    "proficiency_testing_reviews",
    "proficiency_testing_events",
    "proficiency_testing_nc_links",
    "proficiency_testing_evidence_files",
    "proficiency_testing_items",
    "proficiency_testing_samples",
    "laboratory_complaint_events",
    "laboratory_complaint_nonconformities",
    "laboratory_complaints",
    "laboratory_optocoupler_test_records",
    "laboratory_optocoupler_reports",
    "laboratory_optocoupler_report_deliveries",
    "laboratory_optocoupler_report_artifacts",
    "laboratory_optocoupler_data_corrections",
    "laboratory_optocoupler_report_notices",
    "laboratory_optocoupler_report_notice_follow_up_events",
    "laboratory_optocoupler_report_dispute_quality_links",
    "laboratory_optocoupler_import_batches",
    "laboratory_optocoupler_import_templates",
    "laboratory_optocoupler_retests",
    "laboratory_reliability_studies",
    "laboratory_reliability_observations",
    "laboratory_reliability_import_batches",
    "laboratory_reliability_events",
    "laboratory_reliability_reports",
    "laboratory_reliability_report_deliveries",
    "laboratory_reliability_report_artifacts",
    "laboratory_reliability_observation_corrections",
    "laboratory_reliability_report_notices",
    "sample_receipt_inspections",
    "sample_custody_transfers",
    "sample_aliquots",
    "sample_retention_plans",
    "sample_dispositions",
    "personnel_authorizations",
    "personnel_competence_assessments",
    "equipment_calibration_impact_assessments",
    "equipment_calibration_impact_nonconformities",
    "equipment_calibration_impact_report_actions",
    "equipment_calibrations",
    "equipment_checks",
    "equipment_maintenance",
    "ic_products",
    "ic_product_lifecycle_events",
    "ic_lots",
    "ic_test_programs",
    "ic_test_runs",
    "ic_test_results",
    "ic_reliability_studies",
    "ic_reliability_observations",
    "ic_reliability_reports",
    "ic_electrical_measurements",
    "ic_package_inspections",
    "ic_package_inspection_profiles",
    "ic_package_inspection_reports",
    "ic_failure_analysis_cases",
    "ic_failure_analysis_events",
    "ic_failure_analysis_evidence",
    "ic_failure_analysis_attachments",
    "ic_optocoupler_specifications",
    "ic_optocoupler_test_records",
    "ic_optocoupler_retests",
    "ic_optocoupler_reports",
    "nonconformities",
}


def upgrade() -> None:
    # TestTask acquired external-provider and external-deadline foreign keys in
    # later revisions. Freeze its original table here without those later fields
    # so the bootstrap does not depend on tables that do not exist yet.
    tables = [
        table for table in Base.metadata.sorted_tables
        if table.name not in POST_BASELINE_TABLES and table.name != "test_tasks"
    ]
    # Defer the full transitive dependency closure (for example,
    # data_corrections -> raw_data_records -> test_tasks), not only direct
    # test_tasks foreign keys.
    deferred_names = {"test_tasks"}
    changed = True
    while changed:
        changed = False
        for table in tables:
            if table.name in deferred_names:
                continue
            if any(foreign_key.column.table.name in deferred_names for foreign_key in table.foreign_keys):
                deferred_names.add(table.name)
                changed = True
    task_dependents = [table for table in tables if table.name in deferred_names]
    task_independent = [table for table in tables if table.name not in deferred_names]
    Base.metadata.create_all(bind=op.get_bind(), tables=task_independent)
    op.create_table(
        "test_tasks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_code", sa.String(length=60), nullable=False),
        sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=False),
        sa.Column("template_id", sa.Integer(), sa.ForeignKey("test_templates.id"), nullable=False),
        sa.Column("equipment_id", sa.Integer(), sa.ForeignKey("equipment.id")),
        sa.Column("method_version", sa.String(length=40)),
        sa.Column("status", sa.String(length=30), server_default="planned", nullable=False),
        sa.Column("assigned_to", sa.Integer(), sa.ForeignKey("users.id")),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("notes", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_test_tasks_task_code", "test_tasks", ["task_code"], unique=True)
    op.create_index("ix_test_tasks_sample_id", "test_tasks", ["sample_id"])
    op.create_index("ix_test_tasks_status", "test_tasks", ["status"])
    Base.metadata.create_all(bind=op.get_bind(), tables=task_dependents)
    # Freeze the original nonconformity schema here. Later optocoupler links
    # belong in revision 0008, not in this baseline snapshot.
    op.create_table(
        "nonconformities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("nc_code", sa.String(length=80), nullable=False),
        sa.Column("title", sa.String(length=240), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("source", sa.String(length=100), nullable=False),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("test_tasks.id"), nullable=True),
        sa.Column("sample_id", sa.Integer(), sa.ForeignKey("samples.id"), nullable=True),
        sa.Column("report_id", sa.Integer(), sa.ForeignKey("reports.id"), nullable=True),
        sa.Column("immediate_action", sa.Text(), nullable=True),
        sa.Column("root_cause", sa.Text(), nullable=True),
        sa.Column("corrective_action", sa.Text(), nullable=True),
        sa.Column("effectiveness_check", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=30), server_default="open", nullable=False),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("closed_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_nonconformities_nc_code", "nonconformities", ["nc_code"], unique=True)
    op.create_index("ix_nonconformities_task_id", "nonconformities", ["task_id"])
    op.create_index("ix_nonconformities_sample_id", "nonconformities", ["sample_id"])
    op.create_index("ix_nonconformities_report_id", "nonconformities", ["report_id"])
    op.create_index("ix_nonconformities_status", "nonconformities", ["status"])


def downgrade() -> None:
    op.drop_table("nonconformities")
    tables = [
        table for table in Base.metadata.sorted_tables
        if table.name not in POST_BASELINE_TABLES and table.name != "test_tasks"
    ]
    deferred_names = {"test_tasks"}
    changed = True
    while changed:
        changed = False
        for table in tables:
            if table.name in deferred_names:
                continue
            if any(foreign_key.column.table.name in deferred_names for foreign_key in table.foreign_keys):
                deferred_names.add(table.name)
                changed = True
    task_dependents = [table for table in tables if table.name in deferred_names]
    task_independent = [table for table in tables if table.name not in deferred_names]
    # Remove the full transitive dependency closure before dropping test_tasks;
    # then remove its parent tables after the task foreign keys are gone.
    Base.metadata.drop_all(bind=op.get_bind(), tables=task_dependents)
    op.drop_table("test_tasks")
    Base.metadata.drop_all(bind=op.get_bind(), tables=task_independent)
