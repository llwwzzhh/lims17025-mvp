"""Validate IC electrical measurement provenance and deferred nonconformity/lot-hold evidence."""

from alembic import op

revision = "0205_ic_electrical_measurement_insert_guard"
down_revision = "0204_lab_opto_failure_nc_deferred_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_electrical_measurement_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            product_row RECORD;
            lot_row RECORD;
            method_row RECORD;
            method_version_row RECORD;
            equipment_row RECORD;
            specification_row RECORD;
            limit_data JSONB;
            lower_bound DOUBLE PRECISION;
            upper_bound DOUBLE PRECISION;
            expected_verdict TEXT;
        BEGIN
            IF NULLIF(BTRIM(NEW.unit_identifier), '') IS NULL
               OR NULLIF(BTRIM(NEW.parameter_code), '') IS NULL
               OR NEW.parameter_code <> upper(btrim(NEW.parameter_code))
               OR NULLIF(BTRIM(NEW.parameter_name), '') IS NULL
               OR NULLIF(BTRIM(NEW.unit), '') IS NULL
               OR NEW.recorded_by IS NULL OR NEW.measured_at IS NULL
               OR NOT (NEW.measured_value > '-Infinity'::double precision
                       AND NEW.measured_value < 'Infinity'::double precision)
               OR jsonb_typeof(NEW.test_conditions::jsonb) <> 'object' THEN
                RAISE EXCEPTION 'IC electrical measurement requires complete identity, finite value and structured test conditions';
            END IF;

            SELECT id, status
              INTO product_row
              FROM ic_products
             WHERE id = NEW.product_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC electrical measurement product does not exist';
            END IF;

            IF NEW.lot_id IS NOT NULL THEN
                SELECT id, product_id, status
                  INTO lot_row
                  FROM ic_lots
                 WHERE id = NEW.lot_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'IC electrical measurement lot does not exist';
                END IF;

                IF lot_row.product_id <> NEW.product_id
                   OR lot_row.status IN ('hold', 'released', 'scrapped') THEN
                    RAISE EXCEPTION 'IC electrical measurement lot must match the product and remain eligible for testing';
                END IF;
            END IF;

            SELECT id, status, current_version
              INTO method_row
              FROM controlled_documents
             WHERE id = NEW.method_document_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC electrical measurement controlled method does not exist';
            END IF;

            IF method_row.status <> 'active' OR method_row.current_version <> NEW.method_version THEN
                RAISE EXCEPTION 'IC electrical measurement requires the exact active controlled method version';
            END IF;

            SELECT id, status, approved_by, approved_at, created_by
              INTO method_version_row
              FROM document_versions
             WHERE document_id = NEW.method_document_id
               AND version = NEW.method_version
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC electrical measurement controlled method version does not exist';
            END IF;

            IF method_version_row.status <> 'approved'
               OR method_version_row.approved_by IS NULL OR method_version_row.approved_at IS NULL
               OR method_version_row.approved_by = method_version_row.created_by THEN
                RAISE EXCEPTION 'IC electrical measurement method version requires independent approval';
            END IF;

            IF NEW.equipment_id IS NOT NULL THEN
                SELECT id, status, calibration_due_at, maintenance_due_at
                  INTO equipment_row
                  FROM equipment
                 WHERE id = NEW.equipment_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'IC electrical measurement equipment does not exist';
                END IF;

                IF equipment_row.status <> 'available'
                   OR equipment_row.calibration_due_at IS NULL
                   OR equipment_row.calibration_due_at < CURRENT_TIMESTAMP
                   OR (equipment_row.maintenance_due_at IS NOT NULL
                       AND equipment_row.maintenance_due_at < CURRENT_TIMESTAMP) THEN
                    RAISE EXCEPTION 'IC electrical measurement equipment must be available, calibrated and within maintenance';
                END IF;
            END IF;

            SELECT id, status, acceptance_limits
              INTO specification_row
              FROM ic_optocoupler_specifications
             WHERE product_id = NEW.product_id
               AND specification_revision = NEW.specification_revision
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC electrical measurement specification revision does not exist';
            END IF;

            IF specification_row.status <> 'approved' THEN
                RAISE EXCEPTION 'IC electrical measurement requires an approved specification revision';
            END IF;

            limit_data := specification_row.acceptance_limits::jsonb->NEW.parameter_code;
            IF jsonb_typeof(limit_data) <> 'object'
               OR limit_data->>'unit' IS DISTINCT FROM NEW.unit
               OR ((limit_data->>'lower') IS NULL AND (limit_data->>'upper') IS NULL) THEN
                RAISE EXCEPTION 'IC electrical measurement parameter and unit must match approved acceptance limits';
            END IF;

            lower_bound := (limit_data->>'lower')::double precision;
            upper_bound := (limit_data->>'upper')::double precision;

            IF (lower_bound IS NOT NULL AND NOT (
                    lower_bound > '-Infinity'::double precision
                    AND lower_bound < 'Infinity'::double precision
               ))
               OR (upper_bound IS NOT NULL AND NOT (
                    upper_bound > '-Infinity'::double precision
                    AND upper_bound < 'Infinity'::double precision
               ))
               OR (lower_bound IS NOT NULL AND upper_bound IS NOT NULL AND lower_bound > upper_bound)
               OR NEW.lower_limit IS DISTINCT FROM lower_bound
               OR NEW.upper_limit IS DISTINCT FROM upper_bound THEN
                RAISE EXCEPTION 'IC electrical measurement must retain finite ordered approved specification limits';
            END IF;

            expected_verdict := CASE
                WHEN lower_bound IS NOT NULL AND NEW.measured_value < lower_bound THEN 'fail'
                WHEN upper_bound IS NOT NULL AND NEW.measured_value > upper_bound THEN 'fail'
                ELSE 'pass'
            END;

            IF NEW.verdict <> expected_verdict THEN
                RAISE EXCEPTION 'IC electrical measurement verdict must be recalculated from the approved specification';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_electrical_measurement_insert_guard
        BEFORE INSERT ON ic_electrical_measurements
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_electrical_measurement_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION verify_ic_electrical_measurement_nonconformity()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            measurement_row RECORD;
            nc_row RECORD;
            lot_row RECORD;
        BEGIN
            SELECT id, verdict, lot_id, recorded_by
              INTO measurement_row
              FROM ic_electrical_measurements
             WHERE id = NEW.id;

            IF NOT FOUND THEN
                RETURN NULL;
            END IF;

            SELECT id, source, electrical_measurement_id, created_by
              INTO nc_row
              FROM nonconformities
             WHERE electrical_measurement_id = measurement_row.id
             FOR UPDATE;

            IF measurement_row.verdict = 'fail' THEN
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Failed IC electrical measurement must commit with its linked nonconformity';
                END IF;

                IF nc_row.source <> 'ic_electrical_measurement'
                   OR nc_row.electrical_measurement_id <> measurement_row.id
                   OR nc_row.created_by <> measurement_row.recorded_by THEN
                    RAISE EXCEPTION 'IC electrical measurement nonconformity must preserve exact source and executor provenance';
                END IF;

                IF measurement_row.lot_id IS NOT NULL THEN
                    SELECT id, status, hold_nc_id
                      INTO lot_row
                      FROM ic_lots
                     WHERE id = measurement_row.lot_id;

                    IF NOT FOUND THEN
                        RAISE EXCEPTION 'IC electrical measurement lot does not exist';
                    END IF;

                    IF lot_row.status <> 'hold'
                       OR lot_row.hold_nc_id <> nc_row.id THEN
                        RAISE EXCEPTION 'Failed IC electrical measurement for a lot must commit with the exact quality hold';
                    END IF;
                END IF;
            ELSIF FOUND THEN
                RAISE EXCEPTION 'A passing IC electrical measurement cannot be linked to a failure nonconformity';
            END IF;

            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_ic_electrical_measurement_nc_deferred_guard
        AFTER INSERT ON ic_electrical_measurements
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION verify_ic_electrical_measurement_nonconformity()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_electrical_measurement_nc_deferred_guard ON ic_electrical_measurements")
    op.execute("DROP FUNCTION IF EXISTS verify_ic_electrical_measurement_nonconformity()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_electrical_measurement_insert_guard ON ic_electrical_measurements")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_electrical_measurement_insert()")
