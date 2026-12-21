"""Validate semiconductor reliability study plans against product, lot, method and equipment."""

from alembic import op

revision = "0194_ic_reliability_study_insert_guard"
down_revision = "0193_ic_failure_analysis_source_link_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_reliability_study_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            lot_row RECORD;
            method_row RECORD;
            equipment_row RECORD;
            schedule_count BIGINT;
            schedule_distinct_count BIGINT;
        BEGIN
            IF NEW.status <> 'planned'
               OR NEW.started_at IS NOT NULL OR NEW.completed_at IS NOT NULL
               OR NEW.created_by IS NULL OR NEW.created_at IS NULL
               OR NEW.sample_quantity < 1
               OR NOT (NEW.planned_duration_hours > 0
                       AND NEW.planned_duration_hours < 'Infinity'::double precision)
               OR NULLIF(BTRIM(NEW.study_number), '') IS NULL
               OR NULLIF(BTRIM(NEW.test_standard), '') IS NULL
               OR NULLIF(BTRIM(NEW.test_type), '') IS NULL
               OR jsonb_typeof(NEW.stress_conditions::jsonb) <> 'object'
               OR NEW.stress_conditions::jsonb = '{}'::jsonb
               OR jsonb_typeof(NEW.planned_observation_hours::jsonb) <> 'array'
               OR jsonb_array_length(NEW.planned_observation_hours::jsonb) < 1 THEN
                RAISE EXCEPTION 'Reliability study must begin with a complete planned test protocol';
            END IF;

            SELECT id, product_id, quantity
              INTO lot_row
              FROM ic_lots
             WHERE id = NEW.lot_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Reliability study lot does not exist';
            END IF;

            IF lot_row.product_id <> NEW.product_id
               OR NEW.sample_quantity > lot_row.quantity THEN
                RAISE EXCEPTION 'Reliability study product, lot and sample quantity must be consistent';
            END IF;

            SELECT id, status, current_version
              INTO method_row
              FROM controlled_documents
             WHERE id = NEW.method_document_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Reliability study controlled method does not exist';
            END IF;

            IF method_row.status <> 'active'
               OR method_row.current_version <> NEW.method_version THEN
                RAISE EXCEPTION 'Reliability study requires an active controlled method at its exact current version';
            END IF;

            SELECT id, status, calibration_due_at, maintenance_due_at
              INTO equipment_row
              FROM equipment
             WHERE id = NEW.equipment_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Reliability study equipment does not exist';
            END IF;

            IF equipment_row.status <> 'available'
               OR equipment_row.calibration_due_at IS NULL
               OR equipment_row.calibration_due_at < CURRENT_TIMESTAMP
               OR (equipment_row.maintenance_due_at IS NOT NULL
                   AND equipment_row.maintenance_due_at < CURRENT_TIMESTAMP) THEN
                RAISE EXCEPTION 'Reliability study requires available equipment with current calibration and maintenance';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_array_elements(NEW.planned_observation_hours::jsonb) AS schedule(value)
                 WHERE jsonb_typeof(value) <> 'number'
                    OR NOT ((value::text)::double precision >= 0
                            AND (value::text)::double precision <= NEW.planned_duration_hours
                            AND (value::text)::double precision < 'Infinity'::double precision)
            ) THEN
                RAISE EXCEPTION 'Reliability observation checkpoints must be finite numbers within the planned duration';
            END IF;

            SELECT count(*), count(DISTINCT (value::text)::double precision)
              INTO schedule_count, schedule_distinct_count
              FROM jsonb_array_elements(NEW.planned_observation_hours::jsonb) AS schedule(value);

            IF schedule_count <> schedule_distinct_count
               OR (SELECT array_agg((value::text)::double precision ORDER BY ordinal)
                     FROM jsonb_array_elements(NEW.planned_observation_hours::jsonb)
                          WITH ORDINALITY AS schedule(value, ordinal))
                  IS DISTINCT FROM
                  (SELECT array_agg((value::text)::double precision ORDER BY (value::text)::double precision)
                     FROM jsonb_array_elements(NEW.planned_observation_hours::jsonb) AS schedule(value)) THEN
                RAISE EXCEPTION 'Reliability observation checkpoints must be unique and in ascending order';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_reliability_study_insert_guard
        BEFORE INSERT ON ic_reliability_studies
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_reliability_study_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_reliability_study_insert_guard ON ic_reliability_studies")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_reliability_study_insert()")
