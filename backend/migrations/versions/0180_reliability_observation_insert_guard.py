"""Validate reliability observation inserts against the locked approved study schedule."""

from alembic import op

revision = "0180_reliability_observation_insert_guard"
down_revision = "0179_reliability_study_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_reliability_observation_insert()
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
              FROM ic_reliability_studies
             WHERE id = NEW.study_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Reliability observation study does not exist';
            END IF;

            IF study_row.status <> 'in_progress'
               OR study_row.started_at IS NULL THEN
                RAISE EXCEPTION 'Reliability observations require an existing in-progress study';
            END IF;

            IF NULLIF(BTRIM(NEW.unit_identifier), '') IS NULL
               OR NEW.result NOT IN ('pass', 'fail', 'invalid')
               OR jsonb_typeof(NEW.measurements::jsonb) <> 'object'
               OR NEW.observed_at IS NULL
               OR NEW.recorded_by IS NULL
               OR NOT (NEW.observation_time_hours > '-Infinity'::double precision
                       AND NEW.observation_time_hours < 'Infinity'::double precision) THEN
                RAISE EXCEPTION 'Reliability observation requires a valid unit, result, structured measurements and recording attribution';
            END IF;

            IF NEW.observation_time_hours < 0
               OR NEW.observation_time_hours > study_row.planned_duration_hours
               OR NOT EXISTS (
                    SELECT 1
                      FROM jsonb_array_elements_text(study_row.planned_observation_hours::jsonb) AS checkpoint(value)
                     WHERE checkpoint.value::double precision = NEW.observation_time_hours
               ) THEN
                RAISE EXCEPTION 'Reliability observation time must match an approved study checkpoint';
            END IF;

            IF NEW.observed_at < study_row.started_at
               + (NEW.observation_time_hours * INTERVAL '1 hour') THEN
                RAISE EXCEPTION 'Reliability observation cannot be recorded before its scheduled elapsed time';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM ic_reliability_observations
                 WHERE study_id = NEW.study_id
                   AND unit_identifier = NEW.unit_identifier
                   AND observation_time_hours = NEW.observation_time_hours
            ) THEN
                RAISE EXCEPTION 'A reliability observation already exists for this unit and checkpoint';
            END IF;

            SELECT COUNT(DISTINCT unit_identifier)
              INTO unit_count
              FROM ic_reliability_observations
             WHERE study_id = NEW.study_id;

            IF NOT EXISTS (
                SELECT 1 FROM ic_reliability_observations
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
        CREATE TRIGGER trg_ic_reliability_observation_insert_guard
        BEFORE INSERT ON ic_reliability_observations
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_reliability_observation_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_reliability_observation_insert_guard ON ic_reliability_observations")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_reliability_observation_insert()")
