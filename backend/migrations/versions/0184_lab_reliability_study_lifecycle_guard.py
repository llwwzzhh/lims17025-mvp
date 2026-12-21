"""Protect independent-laboratory reliability study plan and pause/resume lifecycle."""

from alembic import op

revision = "0184_lab_reliability_study_lifecycle_guard"
down_revision = "0183_lab_reliability_report_lifecycle_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_laboratory_reliability_study_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Laboratory reliability study history cannot be deleted';
            END IF;

            IF (to_jsonb(OLD) - ARRAY['status', 'started_at', 'completed_at'])
               IS DISTINCT FROM (to_jsonb(NEW) - ARRAY['status', 'started_at', 'completed_at']) THEN
                RAISE EXCEPTION 'Laboratory reliability study approved plan and identity are immutable';
            END IF;

            IF OLD.status = 'planned' AND NEW.status = 'in_progress' THEN
                IF OLD.started_at IS NOT NULL OR OLD.completed_at IS NOT NULL
                   OR NEW.started_at IS NULL OR NEW.completed_at IS NOT NULL THEN
                    RAISE EXCEPTION 'Starting a reliability study requires one start timestamp only';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'in_progress' AND NEW.status = 'paused' THEN
                IF OLD.started_at IS NULL OR NEW.started_at IS DISTINCT FROM OLD.started_at
                   OR NEW.completed_at IS DISTINCT FROM OLD.completed_at THEN
                    RAISE EXCEPTION 'Pausing a reliability study cannot alter execution timestamps';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'paused' AND NEW.status = 'in_progress' THEN
                IF OLD.started_at IS NULL OR NEW.started_at IS DISTINCT FROM OLD.started_at
                   OR NEW.completed_at IS DISTINCT FROM OLD.completed_at THEN
                    RAISE EXCEPTION 'Resuming a reliability study cannot alter execution timestamps';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'in_progress' AND NEW.status = 'completed' THEN
                IF OLD.started_at IS NULL
                   OR NEW.started_at IS DISTINCT FROM OLD.started_at
                   OR OLD.completed_at IS NOT NULL
                   OR NEW.completed_at IS NULL THEN
                    RAISE EXCEPTION 'Completing a reliability study must preserve its start and add one completion timestamp';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Laboratory reliability study lifecycle transition is not permitted';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_laboratory_reliability_study_lifecycle_guard
        BEFORE UPDATE OR DELETE ON laboratory_reliability_studies
        FOR EACH ROW
        EXECUTE FUNCTION guard_laboratory_reliability_study_lifecycle()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_laboratory_reliability_study_lifecycle_guard ON laboratory_reliability_studies")
    op.execute("DROP FUNCTION IF EXISTS guard_laboratory_reliability_study_lifecycle()")
