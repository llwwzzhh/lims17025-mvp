"""Require reliability observation source rows to match committed study imports."""

from alembic import op

revision = "0227_lab_reliability_observation_source_guard"
down_revision = "0226_opto_retest_original_unique"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_laboratory_reliability_observation_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            study_row RECORD;
            batch_row RECORD;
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

            IF NEW.measurement_time_basis NOT IN (
                'manual_entry', 'source_export', 'import_time_fallback', 'recorded_at_import'
            ) THEN
                RAISE EXCEPTION 'Reliability observation has an unsupported measurement time basis';
            END IF;

            IF NEW.import_batch_id IS NULL THEN
                IF NEW.source_file_row IS NOT NULL
                   OR NEW.measurement_time_basis NOT IN ('manual_entry', 'recorded_at_import') THEN
                    RAISE EXCEPTION 'Reliability observation source row and time basis require a committed import batch';
                END IF;
            ELSE
                IF NEW.source_file_row IS NULL OR NEW.source_file_row < 2
                   OR NEW.measurement_time_basis NOT IN ('source_export', 'import_time_fallback') THEN
                    RAISE EXCEPTION 'Imported reliability observations require a valid source row and import time basis';
                END IF;

                SELECT id, study_id, status, parsed_rows
                  INTO batch_row
                  FROM laboratory_reliability_import_batches
                 WHERE id = NEW.import_batch_id
                 FOR UPDATE;

                IF NOT FOUND OR batch_row.study_id <> NEW.study_id
                   OR batch_row.status <> 'committed'
                   OR NOT EXISTS (
                        SELECT 1
                          FROM jsonb_array_elements(batch_row.parsed_rows::jsonb) AS parsed(item)
                         WHERE parsed.item->>'source_row' = NEW.source_file_row::text
                   ) THEN
                    RAISE EXCEPTION 'Reliability observation source row must belong to a committed import batch for the same study';
                END IF;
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


def downgrade() -> None:
    # Restore the original insert guard from migration 0185.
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
