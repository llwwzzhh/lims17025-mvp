"""Validate semiconductor failure-analysis case and source-evidence links in PostgreSQL."""

from alembic import op

revision = "0193_ic_failure_analysis_source_link_guard"
down_revision = "0192_lab_opto_correction_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_failure_analysis_case_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            lot_product_id INTEGER;
            run_lot_id INTEGER;
            run_product_id INTEGER;
        BEGIN
            IF NEW.status <> 'open'
               OR NEW.closed_at IS NOT NULL
               OR NEW.created_by IS NULL
               OR NEW.created_at IS NULL
               OR NULLIF(BTRIM(NEW.case_number), '') IS NULL
               OR NULLIF(BTRIM(NEW.unit_identifier), '') IS NULL
               OR length(btrim(NEW.failure_symptom)) < 5 THEN
                RAISE EXCEPTION 'FA case must begin as an open case with complete identity and symptom evidence';
            END IF;

            IF NEW.lot_id IS NOT NULL THEN
                SELECT product_id INTO lot_product_id
                  FROM ic_lots
                 WHERE id = NEW.lot_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'FA case lot does not exist';
                END IF;

                IF lot_product_id <> NEW.product_id THEN
                    RAISE EXCEPTION 'FA case lot must belong to the selected IC product';
                END IF;
            END IF;

            IF NEW.source_test_run_id IS NOT NULL THEN
                SELECT run.lot_id, lot.product_id
                  INTO run_lot_id, run_product_id
                  FROM ic_test_runs run
                  JOIN ic_lots lot ON lot.id = run.lot_id
                 WHERE run.id = NEW.source_test_run_id
                 FOR UPDATE OF run, lot;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'FA source test run does not exist';
                END IF;

                IF run_product_id <> NEW.product_id
                   OR (NEW.lot_id IS NOT NULL AND run_lot_id <> NEW.lot_id) THEN
                    RAISE EXCEPTION 'FA source test run must match the case product and, when specified, exact lot';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_failure_analysis_case_insert_guard
        BEFORE INSERT ON ic_failure_analysis_cases
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_failure_analysis_case_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_failure_analysis_evidence_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            case_row RECORD;
            source_product_id INTEGER;
            source_lot_id INTEGER;
            source_unit_identifier TEXT;
            source_sample_id INTEGER;
            sample_model TEXT;
            product_name TEXT;
            source_status TEXT;
        BEGIN
            SELECT id, product_id, lot_id, unit_identifier, status
              INTO case_row
              FROM ic_failure_analysis_cases
             WHERE id = NEW.case_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'FA evidence must reference an existing failure-analysis case';
            END IF;

            IF case_row.status <> 'open'
               OR NULLIF(BTRIM(NEW.description), '') IS NULL
               OR NEW.linked_by IS NULL OR NEW.linked_at IS NULL
               OR num_nonnulls(
                    NEW.document_version_id, NEW.raw_data_record_id,
                    NEW.reliability_observation_id, NEW.electrical_measurement_id,
                    NEW.package_inspection_id
               ) <> 1 THEN
                RAISE EXCEPTION 'FA evidence must be linked to an open case with exactly one controlled source';
            END IF;

            IF NEW.document_version_id IS NOT NULL THEN
                SELECT status INTO source_status
                  FROM document_versions
                 WHERE id = NEW.document_version_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'FA controlled document version does not exist';
                END IF;

                IF source_status <> 'approved' THEN
                    RAISE EXCEPTION 'FA document evidence must reference an approved controlled document version';
                END IF;
            ELSIF NEW.raw_data_record_id IS NOT NULL THEN
                SELECT sample_id INTO source_sample_id
                  FROM raw_data_records
                 WHERE id = NEW.raw_data_record_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'FA raw-data evidence source does not exist';
                END IF;

                SELECT sample.model, product.product_name
                  INTO sample_model, product_name
                  FROM samples sample
                  CROSS JOIN ic_products product
                 WHERE sample.id = source_sample_id
                   AND product.id = case_row.product_id;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'FA raw-data sample or IC product does not exist';
                END IF;

                IF sample_model IS DISTINCT FROM product_name THEN
                    RAISE EXCEPTION 'FA raw-data sample must match the failure-analysis product';
                END IF;
            ELSIF NEW.reliability_observation_id IS NOT NULL THEN
                SELECT study.product_id, study.lot_id, observation.unit_identifier
                  INTO source_product_id, source_lot_id, source_unit_identifier
                  FROM ic_reliability_observations observation
                  JOIN ic_reliability_studies study ON study.id = observation.study_id
                 WHERE observation.id = NEW.reliability_observation_id
                 FOR UPDATE OF observation, study;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'FA source reliability observation does not exist';
                END IF;

                IF source_product_id <> case_row.product_id
                   OR (case_row.lot_id IS NOT NULL AND source_lot_id <> case_row.lot_id)
                   OR source_unit_identifier <> case_row.unit_identifier THEN
                    RAISE EXCEPTION 'FA reliability observation must match the case product, lot and unit';
                END IF;
            ELSIF NEW.electrical_measurement_id IS NOT NULL THEN
                SELECT product_id, lot_id, unit_identifier
                  INTO source_product_id, source_lot_id, source_unit_identifier
                  FROM ic_electrical_measurements
                 WHERE id = NEW.electrical_measurement_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'FA source electrical measurement does not exist';
                END IF;

                IF source_product_id <> case_row.product_id
                   OR (case_row.lot_id IS NOT NULL AND source_lot_id IS DISTINCT FROM case_row.lot_id)
                   OR source_unit_identifier <> case_row.unit_identifier THEN
                    RAISE EXCEPTION 'FA electrical measurement must match the case product, lot and unit';
                END IF;
            ELSE
                SELECT product_id, lot_id, unit_identifier
                  INTO source_product_id, source_lot_id, source_unit_identifier
                  FROM ic_package_inspections
                 WHERE id = NEW.package_inspection_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'FA source package inspection does not exist';
                END IF;

                IF source_product_id <> case_row.product_id
                   OR (case_row.lot_id IS NOT NULL AND source_lot_id <> case_row.lot_id)
                   OR source_unit_identifier <> case_row.unit_identifier THEN
                    RAISE EXCEPTION 'FA package inspection must match the case product, lot and unit';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_failure_analysis_evidence_insert_guard
        BEFORE INSERT ON ic_failure_analysis_evidence
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_failure_analysis_evidence_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_failure_analysis_evidence_insert_guard ON ic_failure_analysis_evidence")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_failure_analysis_evidence_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_failure_analysis_case_insert_guard ON ic_failure_analysis_cases")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_failure_analysis_case_insert()")
