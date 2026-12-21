"""Protect laboratory reliability observation evidence and approved checkpoint insertion."""

from alembic import op

revision = "0185_lab_reliability_observation_database_guard"
down_revision = "0184_lab_reliability_study_lifecycle_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION reject_laboratory_reliability_observation_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'Laboratory reliability observations are append-only original evidence';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_observations_immutable
        BEFORE UPDATE OR DELETE ON laboratory_reliability_observations
        FOR EACH ROW
        EXECUTE FUNCTION reject_laboratory_reliability_observation_mutation()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_laboratory_reliability_observation_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            study_row RECORD;
            unit_count INTEGER;
        BEGIN
            SELECT id, status, started_at, planned_duration_hours,
                   planned_observation_hours, sample_quantity
              INTO study_row
              FROM laboratory_reliability_studies
             WHERE id = NEW.study_id
             FOR UPDATE;

            IF NOT FOUND OR study_row.status <> 'in_progress'
               OR study_row.started_at IS NULL THEN
                RAISE EXCEPTION 'Reliability observations require an existing in-progress study';
            END IF;

            IF NULLIF(BTRIM(NEW.unit_identifier), '') IS NULL
               OR NEW.result NOT IN ('pass', 'fail')
               OR NEW.observation_time_hours < 0
               OR NEW.observation_time_hours > study_row.planned_duration_hours
               OR NOT EXISTS (
                    SELECT 1
                      FROM jsonb_array_elements_text(study_row.planned_observation_hours::jsonb) AS checkpoint(value)
                     WHERE checkpoint.value::double precision = NEW.observation_time_hours
               ) THEN
                RAISE EXCEPTION 'Reliability observation must use a valid unit, result and approved checkpoint';
            END IF;

            IF NEW.observed_at < study_row.started_at
               + (NEW.observation_time_hours * INTERVAL '1 hour') THEN
                RAISE EXCEPTION 'Reliability observation cannot be recorded before its scheduled elapsed time';
            END IF;

            SELECT COUNT(DISTINCT unit_identifier)
              INTO unit_count
              FROM laboratory_reliability_observations
             WHERE study_id = NEW.study_id;

            IF NOT EXISTS (
                SELECT 1 FROM laboratory_reliability_observations
                 WHERE study_id = NEW.study_id
                   AND unit_identifier = NEW.unit_identifier
            ) AND unit_count >= study_row.sample_quantity THEN
                RAISE EXCEPTION 'Reliability observation unit count cannot exceed the approved sample quantity';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_reliability_observation_insert_guard
        BEFORE INSERT ON laboratory_reliability_observations
        FOR EACH ROW
        EXECUTE FUNCTION guard_laboratory_reliability_observation_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_observation_insert_guard ON laboratory_reliability_observations")
    op.execute("DROP FUNCTION IF EXISTS guard_laboratory_reliability_observation_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_reliability_observations_immutable ON laboratory_reliability_observations")
    op.execute("DROP FUNCTION IF EXISTS reject_laboratory_reliability_observation_mutation()")
