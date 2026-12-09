"""Validate semiconductor reliability report snapshots against completed study observations."""

from alembic import op

revision = "0197_ic_reliability_report_insert_guard"
down_revision = "0196_ic_package_report_insert_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_reliability_report_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            study_row RECORD;
            actual_count BIGINT;
            distinct_count BIGINT;
            expected_count BIGINT;
            actual_pass BIGINT;
            actual_fail BIGINT;
            actual_invalid BIGINT;
        BEGIN
            IF NEW.status <> 'draft'
               OR NEW.version <> 1
               OR NEW.supersedes_report_id IS NOT NULL
               OR NEW.revision_reason IS NOT NULL
               OR NEW.technical_reviewed_by IS NOT NULL
               OR NEW.technical_reviewed_at IS NOT NULL
               OR NEW.approved_by IS NOT NULL
               OR NEW.approved_at IS NOT NULL
               OR NEW.created_by IS NULL OR NEW.created_at IS NULL
               OR NULLIF(BTRIM(NEW.report_code), '') IS NULL
               OR jsonb_typeof(NEW.content::jsonb) <> 'object'
               OR jsonb_typeof(NEW.content::jsonb->'study') <> 'object'
               OR jsonb_typeof(NEW.content::jsonb->'summary') <> 'object'
               OR jsonb_typeof(NEW.content::jsonb->'observations') <> 'array'
               OR COALESCE(NEW.content::jsonb->>'snapshot_sha256', '') !~ '^[0-9a-f]{64}
                RAISE EXCEPTION 'IC reliability report must begin as a sealed, unreviewed original draft';
            END IF;

            SELECT id, study_number, product_id, lot_id, status, sample_quantity,
                   planned_observation_hours, test_standard, test_type,
                   started_at, completed_at
              INTO study_row
              FROM ic_reliability_studies
             WHERE id = NEW.study_id
             FOR UPDATE;

            IF NOT FOUND OR study_row.status <> 'completed'
               OR study_row.started_at IS NULL OR study_row.completed_at IS NULL
               OR NEW.content::jsonb->'study'->>'id' <> study_row.id::text
               OR NEW.content::jsonb->'study'->>'study_number' <> study_row.study_number
               OR NEW.content::jsonb->'study'->>'product_id' <> study_row.product_id::text
               OR NEW.content::jsonb->'study'->>'lot_id' <> study_row.lot_id::text
               OR NEW.content::jsonb->'study'->>'test_standard' <> study_row.test_standard
               OR NEW.content::jsonb->'study'->>'test_type' <> study_row.test_type THEN
                RAISE EXCEPTION 'IC reliability report must match the exact completed study plan and product/lot scope';
            END IF;

            SELECT count(*),
                   count(DISTINCT (value->>'id')::bigint),
                   count(*) FILTER (WHERE value->>'result' = 'pass'),
                   count(*) FILTER (WHERE value->>'result' = 'fail'),
                   count(*) FILTER (WHERE value->>'result' = 'invalid')
              INTO actual_count, distinct_count, actual_pass, actual_fail, actual_invalid
              FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observations(value);

            IF actual_count < 1 OR actual_count <> distinct_count
               OR (NEW.content::jsonb->'summary'->>'observation_count')::bigint <> actual_count
               OR (NEW.content::jsonb->'summary'->>'sample_count')::bigint <> study_row.sample_quantity
               OR (NEW.content::jsonb->'summary'->>'pass_count')::bigint <> actual_pass
               OR (NEW.content::jsonb->'summary'->>'fail_count')::bigint <> actual_fail
               OR (NEW.content::jsonb->'summary'->>'invalid_count')::bigint <> actual_invalid THEN
                RAISE EXCEPTION 'IC reliability report summary does not match its observation snapshot';
            END IF;

            SELECT count(*) INTO expected_count
              FROM ic_reliability_observations
             WHERE study_id = NEW.study_id;

            IF expected_count <> actual_count
               OR expected_count <> study_row.sample_quantity
                    * jsonb_array_length(study_row.planned_observation_hours::jsonb) THEN
                RAISE EXCEPTION 'IC reliability report must include every scheduled observation for the approved sample quantity';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observations(value)
                  LEFT JOIN ic_reliability_observations source
                    ON source.id = (value->>'id')::bigint
                 WHERE source.id IS NULL
                    OR source.study_id <> NEW.study_id
                    OR source.unit_identifier <> value->>'unit_identifier'
                    OR source.observation_time_hours <> (value->>'observation_time_hours')::double precision
                    OR source.result <> value->>'result'
                    OR source.measurements::jsonb IS DISTINCT FROM value->'measurements'
                    OR source.recorded_by <> (value->>'recorded_by')::integer
                    OR source.notes IS DISTINCT FROM value->>'notes'
                    OR source.observed_at IS DISTINCT FROM (value->>'observed_at')::timestamptz
            ) THEN
                RAISE EXCEPTION 'IC reliability report observation snapshot does not match immutable source observations';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observations(value)
                 GROUP BY value->>'unit_identifier'
                HAVING count(DISTINCT (value->>'observation_time_hours')::double precision)
                       <> jsonb_array_length(study_row.planned_observation_hours::jsonb)
            ) THEN
                RAISE EXCEPTION 'IC reliability report contains incomplete scheduled checkpoint coverage for a sample unit';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_reliability_report_insert_guard
        BEFORE INSERT ON ic_reliability_reports
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_reliability_report_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_reliability_report_insert_guard ON ic_reliability_reports")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_reliability_report_insert()")
 THEN
                RAISE EXCEPTION 'IC reliability report must begin as a sealed, unreviewed original draft';
            END IF;

            SELECT id, study_number, product_id, lot_id, status, sample_quantity,
                   planned_observation_hours, test_standard, test_type,
                   started_at, completed_at
              INTO study_row
              FROM ic_reliability_studies
             WHERE id = NEW.study_id
             FOR UPDATE;

            IF NOT FOUND OR study_row.status <> 'completed'
               OR study_row.started_at IS NULL OR study_row.completed_at IS NULL
               OR NEW.content::jsonb->'study'->>'id' <> study_row.id::text
               OR NEW.content::jsonb->'study'->>'study_number' <> study_row.study_number
               OR NEW.content::jsonb->'study'->>'product_id' <> study_row.product_id::text
               OR NEW.content::jsonb->'study'->>'lot_id' <> study_row.lot_id::text
               OR NEW.content::jsonb->'study'->>'test_standard' <> study_row.test_standard
               OR NEW.content::jsonb->'study'->>'test_type' <> study_row.test_type THEN
                RAISE EXCEPTION 'IC reliability report must match the exact completed study plan and product/lot scope';
            END IF;

            SELECT count(*),
                   count(DISTINCT (value->>'id')::bigint),
                   count(*) FILTER (WHERE value->>'result' = 'pass'),
                   count(*) FILTER (WHERE value->>'result' = 'fail'),
                   count(*) FILTER (WHERE value->>'result' = 'invalid')
              INTO actual_count, distinct_count, actual_pass, actual_fail, actual_invalid
              FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observations(value);

            IF actual_count < 1 OR actual_count <> distinct_count
               OR (NEW.content::jsonb->'summary'->>'observation_count')::bigint <> actual_count
               OR (NEW.content::jsonb->'summary'->>'sample_count')::bigint <> study_row.sample_quantity
               OR (NEW.content::jsonb->'summary'->>'pass_count')::bigint <> actual_pass
               OR (NEW.content::jsonb->'summary'->>'fail_count')::bigint <> actual_fail
               OR (NEW.content::jsonb->'summary'->>'invalid_count')::bigint <> actual_invalid THEN
                RAISE EXCEPTION 'IC reliability report summary does not match its observation snapshot';
            END IF;

            SELECT count(*) INTO expected_count
              FROM ic_reliability_observations
             WHERE study_id = NEW.study_id;

            IF expected_count <> actual_count
               OR expected_count <> study_row.sample_quantity
                    * jsonb_array_length(study_row.planned_observation_hours::jsonb) THEN
                RAISE EXCEPTION 'IC reliability report must include every scheduled observation for the approved sample quantity';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observations(value)
                  LEFT JOIN ic_reliability_observations source
                    ON source.id = (value->>'id')::bigint
                 WHERE source.id IS NULL
                    OR source.study_id <> NEW.study_id
                    OR source.unit_identifier <> value->>'unit_identifier'
                    OR source.observation_time_hours <> (value->>'observation_time_hours')::double precision
                    OR source.result <> value->>'result'
                    OR source.measurements::jsonb IS DISTINCT FROM value->'measurements'
                    OR source.recorded_by <> (value->>'recorded_by')::integer
                    OR source.notes IS DISTINCT FROM value->>'notes'
                    OR source.observed_at IS DISTINCT FROM (value->>'observed_at')::timestamptz
            ) THEN
                RAISE EXCEPTION 'IC reliability report observation snapshot does not match immutable source observations';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_array_elements(NEW.content::jsonb->'observations') AS observations(value)
                 GROUP BY value->>'unit_identifier'
                HAVING count(DISTINCT (value->>'observation_time_hours')::double precision)
                       <> jsonb_array_length(study_row.planned_observation_hours::jsonb)
            ) THEN
                RAISE EXCEPTION 'IC reliability report contains incomplete scheduled checkpoint coverage for a sample unit';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_reliability_report_insert_guard
        BEFORE INSERT ON ic_reliability_reports
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_reliability_report_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_reliability_report_insert_guard ON ic_reliability_reports")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_reliability_report_insert()")
