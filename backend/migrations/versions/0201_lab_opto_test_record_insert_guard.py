"""Validate independent-laboratory measurement inserts and one-to-one retest provenance."""

from alembic import op
import sqlalchemy as sa

revision = "0201_lab_opto_test_record_insert_guard"
down_revision = "0200_lab_opto_import_evidence_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    duplicate_retests = op.get_bind().execute(sa.text("""
        SELECT EXISTS (
            SELECT 1
              FROM laboratory_optocoupler_retests
             GROUP BY original_test_record_id
            HAVING COUNT(*) > 1
        )
    """)).scalar()
    if duplicate_retests:
        raise RuntimeError("A laboratory failed measurement has multiple retest branches")

    op.create_unique_constraint(
        "uq_lab_opto_retest_single_followup",
        "laboratory_optocoupler_retests",
        ["original_test_record_id"],
    )

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_test_record_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            sample_row RECORD;
            product_row RECORD;
            equipment_row RECORD;
            method_row RECORD;
            method_version_row RECORD;
            specification_row RECORD;
            import_batch_row RECORD;
            original_row RECORD;
            source_row JSONB;
            limit_data JSONB;
            expected_verdict TEXT;
            lower_bound DOUBLE PRECISION;
            upper_bound DOUBLE PRECISION;
            existing_unit_count BIGINT;
            is_retest BOOLEAN := FALSE;
        BEGIN
            IF NULLIF(BTRIM(NEW.unit_identifier), '') IS NULL
               OR NULLIF(BTRIM(NEW.parameter_code), '') IS NULL
               OR NEW.parameter_code <> upper(btrim(NEW.parameter_code))
               OR NULLIF(BTRIM(NEW.unit), '') IS NULL
               OR NEW.recorded_by IS NULL OR NEW.measured_at IS NULL
               OR NOT (NEW.measured_value > '-Infinity'::double precision
                       AND NEW.measured_value < 'Infinity'::double precision)
               OR NEW.measurement_time_basis NOT IN ('manual_entry', 'source_export', 'import_time_fallback')
               OR (NEW.source_verdict IS NOT NULL AND NEW.source_verdict NOT IN ('pass', 'fail'))
               OR jsonb_typeof(NEW.raw_readings::jsonb) <> 'array'
               OR jsonb_typeof(NEW.test_conditions::jsonb) <> 'object'
               OR EXISTS (
                    SELECT 1
                      FROM jsonb_array_elements(NEW.raw_readings::jsonb) AS readings(value)
                     WHERE jsonb_typeof(value) <> 'number'
                        OR NOT ((value::text)::double precision > '-Infinity'::double precision
                                AND (value::text)::double precision < 'Infinity'::double precision)
               ) THEN
                RAISE EXCEPTION 'Laboratory measurement requires complete identity, finite value and structured source evidence';
            END IF;

            SELECT s.id, s.customer_id, s.model, s.quantity, s.receipt_status, s.status,
                   c.customer_id AS contract_customer_id, c.review_status AS contract_status
              INTO sample_row
              FROM samples s
              JOIN contracts c ON c.id = s.contract_id
             WHERE s.id = NEW.sample_id
             FOR UPDATE OF s, c;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Laboratory measurement sample or customer contract does not exist';
            END IF;

            SELECT id, product_code, product_name, device_family
              INTO product_row
              FROM ic_products
             WHERE id = NEW.product_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Laboratory measurement product does not exist';
            END IF;

            IF sample_row.receipt_status <> 'accepted'
               OR sample_row.status NOT IN ('accepted_for_testing', 'in_testing')
               OR sample_row.contract_status <> 'accepted'
               OR sample_row.customer_id <> sample_row.contract_customer_id
               OR position('opto' IN lower(product_row.device_family)) = 0
               OR lower(btrim(sample_row.model)) NOT IN (
                    lower(btrim(product_row.product_code)),
                    lower(btrim(product_row.product_name))
               ) THEN
                RAISE EXCEPTION 'Laboratory measurement must match an accepted customer sample, contract and optocoupler product';
            END IF;

            SELECT id, status, calibration_due_at, maintenance_due_at
              INTO equipment_row
              FROM equipment
             WHERE id = NEW.equipment_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Laboratory measurement equipment does not exist';
            END IF;

            IF equipment_row.status <> 'available'
               OR equipment_row.calibration_due_at IS NULL
               OR equipment_row.calibration_due_at < CURRENT_TIMESTAMP
               OR (equipment_row.maintenance_due_at IS NOT NULL
                   AND equipment_row.maintenance_due_at < CURRENT_TIMESTAMP) THEN
                RAISE EXCEPTION 'Laboratory measurement equipment must be available, calibrated and within maintenance';
            END IF;

            SELECT id, status, current_version
              INTO method_row
              FROM controlled_documents
             WHERE id = NEW.method_document_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Laboratory measurement controlled method does not exist';
            END IF;

            IF method_row.status <> 'active' OR method_row.current_version <> NEW.method_version THEN
                RAISE EXCEPTION 'Laboratory measurement must reference the exact active controlled method version';
            END IF;

            SELECT id, status, approved_by, approved_at
              INTO method_version_row
              FROM document_versions
             WHERE document_id = NEW.method_document_id
               AND version = NEW.method_version
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Laboratory measurement controlled method version does not exist';
            END IF;

            IF method_version_row.status <> 'approved'
               OR method_version_row.approved_by IS NULL
               OR method_version_row.approved_at IS NULL THEN
                RAISE EXCEPTION 'Laboratory measurement method version must have independent approval evidence';
            END IF;

            SELECT id, status, acceptance_limits, required_test_parameters
              INTO specification_row
              FROM ic_optocoupler_specifications
             WHERE product_id = NEW.product_id
               AND specification_revision = NEW.specification_revision
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Laboratory measurement specification revision does not exist';
            END IF;

            IF specification_row.status <> 'approved'
               OR NOT (specification_row.required_test_parameters::jsonb ? NEW.parameter_code) THEN
                RAISE EXCEPTION 'Laboratory measurement parameter must belong to an approved specification revision';
            END IF;

            limit_data := specification_row.acceptance_limits::jsonb->NEW.parameter_code;
            IF jsonb_typeof(limit_data) <> 'object'
               OR limit_data->>'unit' IS DISTINCT FROM NEW.unit
               OR ((limit_data->>'lower') IS NULL AND (limit_data->>'upper') IS NULL) THEN
                RAISE EXCEPTION 'Laboratory measurement unit and limits must match the approved specification';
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
                RAISE EXCEPTION 'Laboratory measurement must retain finite, ordered approved acceptance limits';
            END IF;

            expected_verdict := CASE
                WHEN lower_bound IS NOT NULL AND NEW.measured_value < lower_bound THEN 'fail'
                WHEN upper_bound IS NOT NULL AND NEW.measured_value > upper_bound THEN 'fail'
                ELSE 'pass'
            END;

            IF NEW.verdict <> expected_verdict
               OR (NEW.source_verdict IS NOT NULL AND NEW.source_verdict <> expected_verdict) THEN
                RAISE EXCEPTION 'Laboratory measurement verdict must be recalculated from approved limits and agree with any source-system verdict';
            END IF;

            IF NEW.import_batch_id IS NULL THEN
                IF NEW.source_file_row IS NOT NULL
                   OR NEW.measurement_time_basis <> 'manual_entry'
                   OR NEW.source_verdict IS NOT NULL THEN
                    RAISE EXCEPTION 'Manual laboratory measurements cannot claim original import-file row provenance';
                END IF;
            ELSE
                IF NEW.source_file_row IS NULL OR NEW.measurement_time_basis NOT IN ('source_export', 'import_time_fallback') THEN
                    RAISE EXCEPTION 'Imported measurement requires its exact source-file row and time basis';
                END IF;

                SELECT id, status, sample_id, product_id, equipment_id,
                       method_document_id, method_version, specification_revision,
                       parsed_rows, retest_of_record_id
                  INTO import_batch_row
                  FROM laboratory_optocoupler_import_batches
                 WHERE id = NEW.import_batch_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Laboratory measurement import batch does not exist';
                END IF;
                is_retest := import_batch_row.retest_of_record_id IS NOT NULL;

                IF import_batch_row.status <> 'previewed'
                   OR import_batch_row.sample_id <> NEW.sample_id
                   OR import_batch_row.product_id <> NEW.product_id
                   OR import_batch_row.equipment_id <> NEW.equipment_id
                   OR import_batch_row.method_document_id <> NEW.method_document_id
                   OR import_batch_row.method_version <> NEW.method_version
                   OR import_batch_row.specification_revision <> NEW.specification_revision THEN
                    RAISE EXCEPTION 'Imported measurement must match its exact uncommitted source batch and testing context';
                END IF;

                SELECT value INTO source_row
                  FROM jsonb_array_elements(import_batch_row.parsed_rows::jsonb) AS rows(value)
                 WHERE (value->>'source_row')::integer = NEW.source_file_row;

                IF source_row IS NULL OR source_row->>'valid' <> 'true'
                   OR source_row->>'unit_identifier' <> NEW.unit_identifier
                   OR source_row->>'parameter_code' <> NEW.parameter_code
                   OR (source_row->>'measured_value')::double precision <> NEW.measured_value
                   OR source_row->>'unit' <> NEW.unit
                   OR source_row->>'verdict' <> NEW.verdict
                   OR (source_row->>'lower_limit')::double precision IS DISTINCT FROM NEW.lower_limit
                   OR (source_row->>'upper_limit')::double precision IS DISTINCT FROM NEW.upper_limit
                   OR source_row->>'failure_category' <> NEW.failure_category
                   OR source_row->'raw_readings' IS DISTINCT FROM NEW.raw_readings::jsonb
                   OR source_row->'test_conditions' IS DISTINCT FROM NEW.test_conditions::jsonb
                   OR source_row->>'measurement_time_basis' <> NEW.measurement_time_basis
                   OR source_row->>'source_verdict' IS DISTINCT FROM NEW.source_verdict THEN
                    RAISE EXCEPTION 'Imported measurement must exactly match its validated source-file preview row';
                END IF;

                IF NEW.measurement_time_basis = 'source_export'
                   AND NEW.measured_at IS DISTINCT FROM (source_row->>'measured_at')::timestamptz THEN
                    RAISE EXCEPTION 'Imported measurement timestamp must match the timezone-aware source export';
                END IF;

                IF NEW.measurement_time_basis = 'import_time_fallback'
                   AND source_row->>'measured_at' IS NOT NULL THEN
                    RAISE EXCEPTION 'Import-time fallback cannot replace an available source export timestamp';
                END IF;
            END IF;

            IF NOT is_retest THEN
                IF EXISTS (
                    SELECT 1 FROM laboratory_optocoupler_test_records
                     WHERE sample_id = NEW.sample_id
                       AND unit_identifier = NEW.unit_identifier
                       AND parameter_code = NEW.parameter_code
                ) THEN
                    RAISE EXCEPTION 'An original laboratory sample-unit parameter result already exists; use the controlled retest workflow';
                END IF;
            ELSE
                SELECT id, sample_id, product_id, specification_revision,
                       unit_identifier, parameter_code, verdict, measured_at
                  INTO original_row
                  FROM laboratory_optocoupler_test_records
                 WHERE id = import_batch_row.retest_of_record_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Retest original failure record does not exist';
                END IF;

                IF original_row.sample_id <> NEW.sample_id
                   OR original_row.product_id <> NEW.product_id
                   OR original_row.specification_revision <> NEW.specification_revision
                   OR original_row.unit_identifier <> NEW.unit_identifier
                   OR original_row.parameter_code <> NEW.parameter_code
                   OR original_row.verdict <> 'fail'
                   OR NEW.measured_at < original_row.measured_at
                   OR EXISTS (
                        SELECT 1 FROM laboratory_optocoupler_retests
                         WHERE original_test_record_id = original_row.id
                   ) THEN
                    RAISE EXCEPTION 'Retest measurement must be a later result for the exact latest failed source record';
                END IF;
            END IF;

            SELECT count(DISTINCT unit_identifier) INTO existing_unit_count
              FROM laboratory_optocoupler_test_records
             WHERE sample_id = NEW.sample_id;

            IF NOT EXISTS (
                SELECT 1 FROM laboratory_optocoupler_test_records
                 WHERE sample_id = NEW.sample_id
                   AND unit_identifier = NEW.unit_identifier
            ) AND existing_unit_count >= sample_row.quantity THEN
                RAISE EXCEPTION 'Laboratory measurement unit count cannot exceed the received sample quantity';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_test_record_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_test_records
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_test_record_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_retest_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            original_row RECORD;
            retest_row RECORD;
            batch_row RECORD;
        BEGIN
            SELECT id, sample_id, product_id, specification_revision,
                   unit_identifier, parameter_code, verdict, measured_at
              INTO original_row
              FROM laboratory_optocoupler_test_records
             WHERE id = NEW.original_test_record_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Retest original measurement does not exist';
            END IF;

            SELECT id, sample_id, product_id, specification_revision,
                   unit_identifier, parameter_code, measured_at, import_batch_id
              INTO retest_row
              FROM laboratory_optocoupler_test_records
             WHERE id = NEW.retest_test_record_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Retest measurement does not exist';
            END IF;

            SELECT id, retest_of_record_id, retest_reason, status
              INTO batch_row
              FROM laboratory_optocoupler_import_batches
             WHERE id = retest_row.import_batch_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Retest measurement must retain its original import batch';
            END IF;

            IF NEW.retest_test_record_id = NEW.original_test_record_id
               OR original_row.verdict <> 'fail'
               OR batch_row.retest_of_record_id <> original_row.id
               OR retest_row.sample_id <> original_row.sample_id
               OR retest_row.product_id <> original_row.product_id
               OR retest_row.specification_revision <> original_row.specification_revision
               OR retest_row.unit_identifier <> original_row.unit_identifier
               OR retest_row.parameter_code <> original_row.parameter_code
               OR retest_row.measured_at < original_row.measured_at
               OR batch_row.status <> 'previewed'
               OR NULLIF(BTRIM(NEW.reason), '') IS NULL
               OR length(btrim(NEW.reason)) < 10
               OR NEW.reason IS DISTINCT FROM batch_row.retest_reason
               OR NEW.initiated_by IS NULL OR NEW.created_at IS NULL THEN
                RAISE EXCEPTION 'Retest link must preserve one controlled later result and its documented original failure reason';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_retest_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_retests
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_retest_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION reject_lab_opto_retest_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'Laboratory retest provenance history is append-only';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_retest_immutable
        BEFORE UPDATE OR DELETE ON laboratory_optocoupler_retests
        FOR EACH ROW
        EXECUTE FUNCTION reject_lab_opto_retest_mutation()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_retest_immutable ON laboratory_optocoupler_retests")
    op.execute("DROP FUNCTION IF EXISTS reject_lab_opto_retest_mutation()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_retest_insert_guard ON laboratory_optocoupler_retests")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_retest_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_test_record_insert_guard ON laboratory_optocoupler_test_records")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_test_record_insert()")
    op.drop_constraint("uq_lab_opto_retest_single_followup", "laboratory_optocoupler_retests", type_="unique")
