"""Enforce test task identity and terminal lifecycle at the database layer."""

from alembic import op

revision = "0171_test_task_database_guard"
down_revision = "0170_sample_identity_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_test_task_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF ROW(
                NEW.task_code, NEW.sample_id, NEW.template_id, NEW.equipment_id,
                NEW.external_provider_id, NEW.external_due_at, NEW.method_version,
                NEW.created_by, NEW.created_at
            ) IS DISTINCT FROM ROW(
                OLD.task_code, OLD.sample_id, OLD.template_id, OLD.equipment_id,
                OLD.external_provider_id, OLD.external_due_at, OLD.method_version,
                OLD.created_by, OLD.created_at
            ) THEN
                RAISE EXCEPTION 'Test task identity and approved execution scope are immutable';
            END IF;

            IF NEW.started_at IS DISTINCT FROM OLD.started_at THEN
                IF OLD.status <> 'planned' OR NEW.status <> 'in_progress'
                   OR OLD.started_at IS NOT NULL OR NEW.started_at IS NULL THEN
                    RAISE EXCEPTION 'Test task start time can only be recorded once when starting a planned task';
                END IF;
            END IF;

            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF NOT (
                    (OLD.status = 'planned' AND NEW.status IN ('in_progress', 'cancelled'))
                    OR (OLD.status = 'in_progress' AND NEW.status IN ('completed', 'cancelled'))
                ) THEN
                    RAISE EXCEPTION 'Test task status transition is not permitted';
                END IF;
                IF NEW.status = 'completed' AND (
                    NEW.started_at IS NULL OR NEW.completed_at IS NULL
                    OR NEW.completion_evidence IS NULL OR btrim(NEW.completion_evidence) = ''
                    OR NEW.cancelled_at IS NOT NULL OR NEW.cancellation_reason IS NOT NULL
                ) THEN
                    RAISE EXCEPTION 'Completed test task requires start time, completion time and evidence only';
                END IF;
                IF NEW.status = 'cancelled' AND (
                    NEW.cancelled_at IS NULL OR NEW.cancellation_reason IS NULL
                    OR length(btrim(NEW.cancellation_reason)) < 10
                    OR NEW.completed_at IS NOT NULL OR NEW.completion_evidence IS NOT NULL
                ) THEN
                    RAISE EXCEPTION 'Cancelled test task requires cancellation time and reason only';
                END IF;
            ELSE
                IF ROW(
                    NEW.completed_at, NEW.completion_evidence,
                    NEW.cancelled_at, NEW.cancellation_reason
                ) IS DISTINCT FROM ROW(
                    OLD.completed_at, OLD.completion_evidence,
                    OLD.cancelled_at, OLD.cancellation_reason
                ) THEN
                    RAISE EXCEPTION 'Test task completion and cancellation evidence can only be recorded during the terminal transition';
                END IF;
                IF OLD.status IN ('completed', 'cancelled') THEN
                    RAISE EXCEPTION 'Terminal test task records cannot be modified';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_test_task_lifecycle_guard
        BEFORE UPDATE ON test_tasks
        FOR EACH ROW
        EXECUTE FUNCTION guard_test_task_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_test_task_lifecycle_guard ON test_tasks")
    op.execute("DROP FUNCTION IF EXISTS guard_test_task_lifecycle()")
