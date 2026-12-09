"""Protect IC test-run execution lifecycle and append-only unit-level results."""

from alembic import op
import sqlalchemy as sa

revision = "0203_ic_test_run_result_integrity_guard"
down_revision = "0202_ic_test_program_lifecycle_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    duplicate_units = op.get_bind().execute(sa.text("""
        SELECT EXISTS (
            SELECT 1
              FROM ic_test_results
             GROUP BY test_run_id, unit_identifier
            HAVING COUNT(*) > 1
        )
    """)).scalar()
    if duplicate_units:
        raise RuntimeError("IC test run already contains duplicate unit results; resolve duplicates before enforcing uniqueness")

    invalid_run_metrics = op.get_bind().execute(sa.text("""
        SELECT EXISTS (
            SELECT 1
              FROM ic_test_runs
             WHERE tested_quantity < 0
                OR pass_quantity < 0
                OR fail_quantity < 0
                OR pass_quantity + fail_quantity > tested_quantity
                OR (yield_percent IS NOT NULL AND (yield_percent < 0 OR yield_percent > 100))
        )
    """)).scalar()
    if invalid_run_metrics:
        raise RuntimeError("IC test run contains invalid historical counters or yield; reconcile the run before enforcing constraints")

    op.create_unique_constraint(
        "uq_ic_test_result_run_unit",
        "ic_test_results",
        ["test_run_id", "unit_identifier"],
    )
    op.create_check_constraint(
        "ck_ic_test_run_counts_nonnegative",
        "ic_test_runs",
        "tested_quantity >= 0 AND pass_quantity >= 0 AND fail_quantity >= 0 AND pass_quantity + fail_quantity <= tested_quantity",
    )
    op.create_check_constraint(
        "ck_ic_test_run_yield_finite_range",
        "ic_test_runs",
        "yield_percent IS NULL OR (yield_percent >= 0 AND yield_percent <= 100 AND yield_percent < 'Infinity'::double precision)",
    )

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_test_run_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            lot_row RECORD;
            program_row RECORD;
            method_row RECORD;
            version_row RECORD;
        BEGIN
            IF NEW.status <> 'planned'
               OR NEW.started_at IS NOT NULL OR NEW.completed_at IS NOT NULL
               OR NEW.tested_quantity <> 0 OR NEW.pass_quantity <> 0 OR NEW.fail_quantity <> 0
               OR NEW.yield_percent IS NOT NULL
               OR NEW.operator_user_id IS NULL OR NEW.created_at IS NULL
               OR NULLIF(BTRIM(NEW.run_number), '') IS NULL THEN
                RAISE EXCEPTION 'IC test run must be created as a planned run without execution or result evidence';
            END IF;

            SELECT id, product_id, status, quantity
              INTO lot_row
              FROM ic_lots
             WHERE id = NEW.lot_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC test run lot does not exist';
            END IF;

            IF lot_row.status NOT IN ('received', 'in_testing', 'tested') THEN
                RAISE EXCEPTION 'IC test run lot is on hold or quality-released';
            END IF;

            SELECT id, product_id, status, method_document_id, method_version
              INTO program_row
              FROM ic_test_programs
             WHERE id = NEW.program_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC test run program does not exist';
            END IF;

            IF program_row.status <> 'active' OR program_row.product_id <> lot_row.product_id THEN
                RAISE EXCEPTION 'IC test run requires an active program for the same product as the lot';
            END IF;

            SELECT id, status, current_version
              INTO method_row
              FROM controlled_documents
             WHERE id = program_row.method_document_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC test run controlled method does not exist';
            END IF;

            IF method_row.status <> 'active' OR method_row.current_version <> program_row.method_version THEN
                RAISE EXCEPTION 'IC test run requires the exact current active controlled method version';
            END IF;

            SELECT id, status, approved_by, approved_at, created_by
              INTO version_row
              FROM document_versions
             WHERE document_id = program_row.method_document_id
               AND version = program_row.method_version
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC test run controlled method version does not exist';
            END IF;

            IF version_row.status <> 'approved'
               OR version_row.approved_by IS NULL OR version_row.approved_at IS NULL
               OR version_row.approved_by = version_row.created_by THEN
                RAISE EXCEPTION 'IC test run controlled method version lacks independent approval';
            END IF;

            IF NEW.tester_equipment_id IS NOT NULL OR NEW.handler_or_prober_id IS NOT NULL OR NEW.loadboard_or_probecard_id IS NOT NULL THEN
                IF EXISTS (
                    SELECT 1
                      FROM equipment e
                     WHERE e.id IN (NEW.tester_equipment_id, NEW.handler_or_prober_id, NEW.loadboard_or_probecard_id)
                       AND (
                           e.status <> 'available'
                           OR e.calibration_due_at IS NULL
                           OR e.calibration_due_at < CURRENT_TIMESTAMP
                           OR (e.maintenance_due_at IS NOT NULL AND e.maintenance_due_at < CURRENT_TIMESTAMP)
                       )
                ) OR (
                    SELECT count(DISTINCT e.id)
                      FROM equipment e
                     WHERE e.id IN (NEW.tester_equipment_id, NEW.handler_or_prober_id, NEW.loadboard_or_probecard_id)
                ) <> (
                    SELECT count(DISTINCT equipment_id)
                      FROM unnest(ARRAY[NEW.tester_equipment_id, NEW.handler_or_prober_id, NEW.loadboard_or_probecard_id]) AS supplied(equipment_id)
                     WHERE equipment_id IS NOT NULL
                ) THEN
                    RAISE EXCEPTION 'IC test run equipment must exist, be available, calibrated and within maintenance';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_test_run_insert_guard
        BEFORE INSERT ON ic_test_runs
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_test_run_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_test_run_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            actual_total BIGINT;
            actual_pass BIGINT;
            actual_fail BIGINT;
            lot_quantity BIGINT;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'IC test run execution history cannot be deleted';
            END IF;

            IF (to_jsonb(OLD) - ARRAY[
                    'operator_user_id', 'started_at', 'completed_at',
                    'tested_quantity', 'pass_quantity', 'fail_quantity', 'yield_percent', 'status'
                ])
               IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY[
                    'operator_user_id', 'started_at', 'completed_at',
                    'tested_quantity', 'pass_quantity', 'fail_quantity', 'yield_percent', 'status'
                ]) THEN
                RAISE EXCEPTION 'IC test run identity, lot, program, equipment, conditions and raw source reference are immutable';
            END IF;

            IF OLD.status = 'planned' AND NEW.status = 'in_progress' THEN
                IF OLD.started_at IS NOT NULL OR OLD.completed_at IS NOT NULL
                   OR NEW.started_at IS NULL OR NEW.completed_at IS NOT NULL
                   OR NEW.tested_quantity <> 0 OR NEW.pass_quantity <> 0 OR NEW.fail_quantity <> 0
                   OR NEW.yield_percent IS NOT NULL THEN
                    RAISE EXCEPTION 'IC test run start requires a single start timestamp and empty result counters';
                END IF;

                RETURN NEW;
            END IF;

            IF OLD.status = 'in_progress' AND NEW.status = 'in_progress' THEN
                IF NEW.started_at IS DISTINCT FROM OLD.started_at
                   OR NEW.completed_at IS NOT NULL
                   OR NEW.operator_user_id IS DISTINCT FROM OLD.operator_user_id
                   OR NEW.tested_quantity < OLD.tested_quantity
                   OR NEW.pass_quantity < OLD.pass_quantity
                   OR NEW.fail_quantity < OLD.fail_quantity
                   OR NEW.yield_percent IS NOT NULL THEN
                    RAISE EXCEPTION 'IC test run counters may only increase while execution remains in progress';
                END IF;

                SELECT quantity INTO lot_quantity FROM ic_lots WHERE id = NEW.lot_id FOR UPDATE;
                IF NEW.tested_quantity > lot_quantity THEN
                    RAISE EXCEPTION 'IC test run tested quantity cannot exceed lot quantity';
                END IF;

                RETURN NEW;
            END IF;

            IF OLD.status = 'in_progress' AND NEW.status = 'completed' THEN
                IF OLD.started_at IS NULL OR NEW.started_at IS DISTINCT FROM OLD.started_at
                   OR OLD.completed_at IS NOT NULL OR NEW.completed_at IS NULL
                   OR NEW.operator_user_id IS DISTINCT FROM OLD.operator_user_id
                   OR NEW.tested_quantity < 1
                   OR NEW.pass_quantity + NEW.fail_quantity > NEW.tested_quantity
                   OR NEW.yield_percent IS NULL
                   OR abs(NEW.yield_percent - round(NEW.pass_quantity::numeric * 100 / NEW.tested_quantity, 4)::double precision) > 0.0001 THEN
                    RAISE EXCEPTION 'IC test run completion requires consistent counts, yield and completion timestamp';
                END IF;

                SELECT count(*),
                       count(*) FILTER (WHERE overall_result = 'pass'),
                       count(*) FILTER (WHERE overall_result = 'fail')
                  INTO actual_total, actual_pass, actual_fail
                  FROM ic_test_results
                 WHERE test_run_id = NEW.id;

                IF actual_total <> NEW.tested_quantity
                   OR actual_pass <> NEW.pass_quantity
                   OR actual_fail <> NEW.fail_quantity THEN
                    RAISE EXCEPTION 'IC test run completion counters must exactly match immutable unit-level result rows';
                END IF;

                SELECT quantity INTO lot_quantity FROM ic_lots WHERE id = NEW.lot_id FOR UPDATE;
                IF NEW.tested_quantity > lot_quantity THEN
                    RAISE EXCEPTION 'IC test run tested quantity cannot exceed lot quantity';
                END IF;

                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'IC test run lifecycle permits only planned -> in_progress -> completed';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_test_run_lifecycle_guard
        BEFORE UPDATE OR DELETE ON ic_test_runs
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_test_run_lifecycle()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_test_result_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            run_row RECORD;
            lot_row RECORD;
        BEGIN
            IF NULLIF(BTRIM(NEW.unit_identifier), '') IS NULL
               OR NEW.overall_result NOT IN ('pass', 'fail', 'invalid', 'retest')
               OR jsonb_typeof(NEW.measurements::jsonb) <> 'object'
               OR NEW.recorded_at IS NULL THEN
                RAISE EXCEPTION 'IC test result requires a unit identifier, supported verdict and structured measurement data';
            END IF;

            SELECT id, lot_id, status, program_id
              INTO run_row
              FROM ic_test_runs
             WHERE id = NEW.test_run_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC test result run does not exist';
            END IF;

            IF run_row.status <> 'in_progress' THEN
                RAISE EXCEPTION 'IC test results may only be appended to an in-progress run';
            END IF;

            SELECT id, status INTO lot_row
              FROM ic_lots
             WHERE id = run_row.lot_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'IC test result lot does not exist';
            END IF;

            IF lot_row.status = 'hold' OR lot_row.status = 'released' THEN
                RAISE EXCEPTION 'IC test result cannot be recorded for a held or released lot';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_test_result_insert_guard
        BEFORE INSERT ON ic_test_results
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_test_result_insert()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_ic_test_result_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'IC unit-level test result evidence is append-only and cannot be updated or deleted';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_test_result_append_only
        BEFORE UPDATE OR DELETE ON ic_test_results
        FOR EACH ROW
        EXECUTE FUNCTION prevent_ic_test_result_mutation()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_test_result_append_only ON ic_test_results")
    op.execute("DROP FUNCTION IF EXISTS prevent_ic_test_result_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_test_result_insert_guard ON ic_test_results")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_test_result_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_test_run_lifecycle_guard ON ic_test_runs")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_test_run_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_test_run_insert_guard ON ic_test_runs")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_test_run_insert()")
    op.drop_constraint("ck_ic_test_run_yield_finite_range", "ic_test_runs", type_="check")
    op.drop_constraint("ck_ic_test_run_counts_nonnegative", "ic_test_runs", type_="check")
    op.drop_constraint("uq_ic_test_result_run_unit", "ic_test_results", type_="unique")
