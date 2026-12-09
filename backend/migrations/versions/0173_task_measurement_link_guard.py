"""Enforce task-to-measurement scope integrity when original results are inserted."""

from alembic import op

revision = "0173_task_measurement_link_guard"
down_revision = "0172_test_record_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_task_measurement_link()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            task_row RECORD;
            template_row RECORD;
            equipment_row RECORD;
        BEGIN
            IF NEW.task_id IS NULL THEN
                RETURN NEW;
            END IF;

            SELECT id, sample_id, template_id, equipment_id, external_provider_id,
                   method_version, status, assigned_to, started_at
              INTO task_row
              FROM test_tasks
             WHERE id = NEW.task_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Linked test task does not exist';
            END IF;
            IF task_row.status <> 'in_progress' OR task_row.started_at IS NULL
               OR NEW.measured_at < task_row.started_at THEN
                RAISE EXCEPTION 'A measurement must be recorded during an in-progress task and not before its start time';
            END IF;
            IF task_row.sample_id <> NEW.sample_id
               OR task_row.equipment_id IS DISTINCT FROM NEW.equipment_id
               OR task_row.method_version IS DISTINCT FROM NEW.method_version THEN
                RAISE EXCEPTION 'Measurement sample, equipment or method revision does not match its task';
            END IF;
            IF task_row.external_provider_id IS NOT NULL THEN
                RAISE EXCEPTION 'An outsourced task cannot receive an internal laboratory measurement';
            END IF;
            IF task_row.assigned_to IS NOT NULL AND task_row.assigned_to <> NEW.recorded_by THEN
                RAISE EXCEPTION 'Only the assigned task executor may record its measurement';
            END IF;

            SELECT id, is_active, method_document_id, method_version
              INTO template_row
              FROM test_templates
             WHERE id = task_row.template_id
             FOR SHARE;

            IF NOT FOUND OR NOT template_row.is_active
               OR template_row.method_document_id IS DISTINCT FROM NEW.method_document_id
               OR (template_row.method_version IS NOT NULL
                   AND template_row.method_version IS DISTINCT FROM NEW.method_version) THEN
                RAISE EXCEPTION 'Measurement method revision must match the active task template';
            END IF;

            SELECT id, status, calibration_due_at, maintenance_due_at
              INTO equipment_row
              FROM equipment
             WHERE id = NEW.equipment_id
             FOR SHARE;
            IF NOT FOUND OR equipment_row.status <> 'available'
               OR equipment_row.calibration_due_at IS NULL
               OR equipment_row.calibration_due_at <= NEW.measured_at
               OR (equipment_row.maintenance_due_at IS NOT NULL
                   AND equipment_row.maintenance_due_at <= NEW.measured_at) THEN
                RAISE EXCEPTION 'Measurement equipment must be available, calibrated and maintained at the measurement time';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_task_measurement_link_guard
        BEFORE INSERT ON laboratory_optocoupler_test_records
        FOR EACH ROW
        EXECUTE FUNCTION guard_task_measurement_link()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_task_measurement_link_guard ON laboratory_optocoupler_test_records")
    op.execute("DROP FUNCTION IF EXISTS guard_task_measurement_link()")
