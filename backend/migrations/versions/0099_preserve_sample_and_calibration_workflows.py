"""Preserve sample custody and equipment calibration impact workflow sources."""
from alembic import op
import sqlalchemy as sa

revision = "0099_preserve_sample_and_calibration_workflows"
down_revision = "0098_preserve_opto_and_package_report_sources"
branch_labels = None
depends_on = None

FOREIGN_KEYS = (
    ("sample_aliquots", "sample_id", "samples"),
    ("sample_aliquots", "preparation_method_document_id", "controlled_documents"),
    ("sample_retention_plans", "sample_id", "samples"),
    ("sample_retention_plans", "aliquot_id", "sample_aliquots"),
    ("sample_dispositions", "sample_id", "samples"),
    ("sample_dispositions", "aliquot_id", "sample_aliquots"),
    ("equipment_calibration_impact_assessments", "equipment_id", "equipment"),
    ("equipment_calibration_impact_assessments", "calibration_id", "equipment_calibrations"),
    ("equipment_calibration_impact_report_actions", "assessment_id", "equipment_calibration_impact_assessments"),
    ("equipment_calibration_impact_report_actions", "report_id", "laboratory_optocoupler_reports"),
    ("equipment_calibration_impact_report_actions", "replacement_report_id", "laboratory_optocoupler_reports"),
    ("equipment_calibration_report_restrictions", "report_action_id", "equipment_calibration_impact_report_actions"),
    ("equipment_calibration_report_restrictions", "report_id", "laboratory_optocoupler_reports"),
    ("equipment_calibration_report_restriction_notices", "restriction_id", "equipment_calibration_report_restrictions"),
    ("equipment_calibration_report_restriction_notices", "original_delivery_id", "laboratory_optocoupler_report_deliveries"),
    ("equipment_calibration_impact_nonconformities", "assessment_id", "equipment_calibration_impact_assessments"),
    ("equipment_calibration_impact_nonconformities", "nonconformity_id", "nonconformities"),
    ("equipment_calibration_retest_work_items", "report_action_id", "equipment_calibration_impact_report_actions"),
    ("equipment_calibration_retest_work_items", "assessment_id", "equipment_calibration_impact_assessments"),
    ("equipment_calibration_retest_work_items", "report_id", "laboratory_optocoupler_reports"),
    ("equipment_calibration_retest_work_items", "original_test_record_id", "laboratory_optocoupler_test_records"),
    ("equipment_calibration_retest_work_items", "retest_test_record_id", "laboratory_optocoupler_test_records"),
    ("equipment_calibration_retest_work_items", "import_batch_id", "laboratory_optocoupler_import_batches"),
    ("equipment_calibration_retest_work_items", "assigned_to", "users"),
    ("equipment_calibration_retest_work_items", "created_by", "users"),
    ("equipment_calibration_retest_work_items", "reviewed_by", "users"),
    ("equipment_calibration_retest_work_items", "completed_by", "users"),
)


def _replace_fk(table, column, parent, ondelete):
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names() or parent not in inspector.get_table_names():
        raise RuntimeError(f"Required workflow table missing: {table} -> {parent}")
    existing = [
        fk for fk in inspector.get_foreign_keys(table)
        if fk.get("constrained_columns") == [column]
        and fk.get("referred_table") == parent
    ]
    with op.batch_alter_table(
        table,
        recreate="always",
        naming_convention={"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"},
    ) as batch:
        for fk in existing:
            batch.drop_constraint(
                fk.get("name") or f"fk_{table}_{column}_{parent}",
                type_="foreignkey",
            )
        batch.create_foreign_key(
            f"fk_{table}_{column}_{parent}", parent, [column], ["id"],
            ondelete=ondelete,
        )


def upgrade():
    for table, column, parent in FOREIGN_KEYS:
        _replace_fk(table, column, parent, "RESTRICT")


def downgrade():
    for table, column, parent in reversed(FOREIGN_KEYS):
        _replace_fk(table, column, parent, None)
