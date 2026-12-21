"""Enforce IC lot identity and quality hold/release lifecycle at the database boundary."""

from alembic import op

revision = "0201_ic_lot_quality_lifecycle_database_guard"
down_revision = "0201_lab_opto_test_record_insert_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE ic_lots
        ADD CONSTRAINT ck_ic_lot_quantity_positive CHECK (quantity > 0),
        ADD CONSTRAINT ck_ic_lot_status_valid
            CHECK (status IN ('received', 'in_testing', 'tested', 'released', 'hold'))
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_lot_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NEW.status <> 'received'
               OR NEW.created_by IS NULL
               OR NEW.received_at IS NULL
               OR NEW.quantity < 1
               OR jsonb_typeof(NEW.traceability_data::jsonb) <> 'object'
               OR NEW.hold_previous_status IS NOT NULL
               OR NEW.hold_reason IS NOT NULL
               OR NEW.hold_nc_id IS NOT NULL
               OR NEW.held_by IS NOT NULL OR NEW.held_at IS NOT NULL
               OR NEW.release_reason IS NOT NULL
               OR NEW.released_by IS NOT NULL OR NEW.released_at IS NOT NULL
               OR NEW.quality_release_reason IS NOT NULL
               OR NEW.quality_released_by IS NOT NULL OR NEW.quality_released_at IS NOT NULL THEN
                RAISE EXCEPTION 'IC lot must be created in received state without pre-populated quality disposition evidence';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_lot_insert_guard
        BEFORE INSERT ON ic_lots
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_lot_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_lot_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            linked_nc RECORD;
            spec_row RECORD;
            complete_unit_count BIGINT;
            has_open_nc BOOLEAN;
        BEGIN
            IF (to_jsonb(OLD) - ARRAY[
                    'status', 'hold_previous_status', 'hold_reason', 'hold_nc_id',
                    'held_by', 'held_at', 'release_reason', 'released_by', 'released_at',
                    'quality_release_reason', 'quality_released_by', 'quality_released_at'
                ])
               IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY[
                    'status', 'hold_previous_status', 'hold_reason', 'hold_nc_id',
                    'held_by', 'held_at', 'release_reason', 'released_by', 'released_at',
                    'quality_release_reason', 'quality_released_by', 'quality_released_at'
                ]) THEN
                RAISE EXCEPTION 'IC lot identity, quantity, receipt and traceability snapshot are immutable';
            END IF;

            IF NEW.status = OLD.status THEN
                IF (to_jsonb(OLD) - ARRAY['status'])
                   IS DISTINCT FROM (to_jsonb(NEW) - ARRAY['status']) THEN
                    RAISE EXCEPTION 'IC lot quality disposition evidence may change only during a controlled status transition';
                END IF;
                RETURN NEW;
            END IF;

            IF NEW.status = 'hold' AND OLD.status IN ('received', 'in_testing', 'tested', 'released') THEN
                IF NEW.hold_previous_status IS DISTINCT FROM OLD.status
                   OR NULLIF(BTRIM(NEW.hold_reason), '') IS NULL
                   OR length(btrim(NEW.hold_reason)) < 5
                   OR NEW.hold_nc_id IS NULL
                   OR NEW.held_by IS NULL OR NEW.held_at IS NULL
                   OR NEW.release_reason IS DISTINCT FROM OLD.release_reason
                   OR NEW.released_by IS DISTINCT FROM OLD.released_by
                   OR NEW.released_at IS DISTINCT FROM OLD.released_at
                   OR NEW.quality_release_reason IS DISTINCT FROM OLD.quality_release_reason
                   OR NEW.quality_released_by IS DISTINCT FROM OLD.quality_released_by
                   OR NEW.quality_released_at IS DISTINCT FROM OLD.quality_released_at THEN
                    RAISE EXCEPTION 'IC lot hold requires a linked nonconformity, prior state, reason, actor and timestamp';
                END IF;

                SELECT id, status, created_by
                  INTO linked_nc
                  FROM nonconformities
                 WHERE id = NEW.hold_nc_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'IC lot hold nonconformity does not exist';
                END IF;

                IF linked_nc.status = 'closed' THEN
                    RAISE EXCEPTION 'IC lot hold requires an open nonconformity';
                END IF;

                IF NOT (
                    EXISTS (
                        SELECT 1 FROM ic_optocoupler_test_records
                         WHERE lot_id = NEW.id
                           AND id IN (
                               SELECT optocoupler_test_record_id
                                 FROM nonconformities
                                WHERE id = NEW.hold_nc_id
                           )
                    )
                    OR EXISTS (
                        SELECT 1
                          FROM ic_reliability_studies study
                          JOIN ic_reliability_observations observation ON observation.study_id = study.id
                          JOIN nonconformities nc ON nc.reliability_observation_id = observation.id
                         WHERE study.lot_id = NEW.id AND nc.id = NEW.hold_nc_id
                    )
                    OR EXISTS (
                        SELECT 1
                          FROM ic_electrical_measurements measurement
                          JOIN nonconformities nc ON nc.electrical_measurement_id = measurement.id
                         WHERE measurement.lot_id = NEW.id AND nc.id = NEW.hold_nc_id
                    )
                    OR EXISTS (
                        SELECT 1
                          FROM ic_package_inspections inspection
                          JOIN nonconformities nc ON nc.package_inspection_id = inspection.id
                         WHERE inspection.lot_id = NEW.id AND nc.id = NEW.hold_nc_id
                    )
                ) THEN
                    RAISE EXCEPTION 'IC lot hold nonconformity must be traceable to evidence from the same lot';
                END IF;

                RETURN NEW;
            END IF;

            IF OLD.status = 'hold' AND NEW.status = OLD.hold_previous_status THEN
                IF OLD.hold_nc_id IS NULL
                   OR NEW.hold_previous_status IS NULL
                   OR NEW.hold_previous_status NOT IN ('received', 'in_testing', 'tested', 'released')
                   OR NULLIF(BTRIM(NEW.release_reason), '') IS NULL
                   OR length(btrim(NEW.release_reason)) < 5
                   OR NEW.released_by IS NULL OR NEW.released_at IS NULL
                   OR NEW.hold_previous_status IS DISTINCT FROM OLD.hold_previous_status
                   OR NEW.hold_reason IS DISTINCT FROM OLD.hold_reason
                   OR NEW.hold_nc_id IS DISTINCT FROM OLD.hold_nc_id
                   OR NEW.held_by IS DISTINCT FROM OLD.held_by
                   OR NEW.held_at IS DISTINCT FROM OLD.held_at
                   OR NEW.quality_release_reason IS DISTINCT FROM OLD.quality_release_reason
                   OR NEW.quality_released_by IS DISTINCT FROM OLD.quality_released_by
                   OR NEW.quality_released_at IS DISTINCT FROM OLD.quality_released_at THEN
                    RAISE EXCEPTION 'IC lot hold release requires complete evidence and cannot rewrite the original hold';
                END IF;

                SELECT id, status, created_by, closed_by
                  INTO linked_nc
                  FROM nonconformities
                 WHERE id = OLD.hold_nc_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'IC lot hold nonconformity does not exist';
                END IF;

                IF linked_nc.status <> 'closed'
                   OR linked_nc.closed_by IS NULL
                   OR linked_nc.created_by = NEW.released_by
                   OR linked_nc.closed_by = NEW.released_by THEN
                    RAISE EXCEPTION 'IC lot hold release requires a closed nonconformity and an independent release actor';
                END IF;

                SELECT EXISTS (
                    SELECT 1
                      FROM nonconformities nc
                     WHERE nc.status <> 'closed'
                       AND (
                           nc.optocoupler_test_record_id IN (
                               SELECT id FROM ic_optocoupler_test_records WHERE lot_id = NEW.id
                           )
                           OR nc.reliability_observation_id IN (
                               SELECT observation.id
                                 FROM ic_reliability_observations observation
                                 JOIN ic_reliability_studies study ON study.id = observation.study_id
                                WHERE study.lot_id = NEW.id
                           )
                           OR nc.electrical_measurement_id IN (
                               SELECT id FROM ic_electrical_measurements WHERE lot_id = NEW.id
                           )
                           OR nc.package_inspection_id IN (
                               SELECT id FROM ic_package_inspections WHERE lot_id = NEW.id
                           )
                       )
                ) INTO has_open_nc;

                IF has_open_nc THEN
                    RAISE EXCEPTION 'Other open nonconformities prevent IC lot hold release';
                END IF;

                RETURN NEW;
            END IF;

            IF OLD.status = 'tested' AND NEW.status = 'released' THEN
                IF NULLIF(BTRIM(NEW.quality_release_reason), '') IS NULL
                   OR length(btrim(NEW.quality_release_reason)) < 5
                   OR NEW.quality_released_by IS NULL OR NEW.quality_released_at IS NULL
                   OR NEW.hold_previous_status IS DISTINCT FROM OLD.hold_previous_status
                   OR NEW.hold_reason IS DISTINCT FROM OLD.hold_reason
                   OR NEW.hold_nc_id IS DISTINCT FROM OLD.hold_nc_id
                   OR NEW.held_by IS DISTINCT FROM OLD.held_by
                   OR NEW.held_at IS DISTINCT FROM OLD.held_at
                   OR NEW.release_reason IS DISTINCT FROM OLD.release_reason
                   OR NEW.released_by IS DISTINCT FROM OLD.released_by
                   OR NEW.released_at IS DISTINCT FROM OLD.released_at THEN
                    RAISE EXCEPTION 'IC lot final quality release requires attributed approval evidence';
                END IF;

                IF NOT EXISTS (SELECT 1 FROM ic_optocoupler_test_records WHERE lot_id = NEW.id) THEN
                    RAISE EXCEPTION 'IC lot cannot be quality released without test records';
                END IF;

                SELECT id, specification_revision, required_sample_quantity, required_test_parameters
                  INTO spec_row
                  FROM ic_optocoupler_specifications
                 WHERE product_id = NEW.product_id
                   AND status = 'approved'
                 ORDER BY approved_at DESC, id DESC
                 LIMIT 1
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'IC lot final release requires a current approved optocoupler specification';
                END IF;

                IF spec_row.required_sample_quantity < 1
                   OR spec_row.required_sample_quantity > NEW.quantity
                   OR jsonb_typeof(spec_row.required_test_parameters::jsonb) <> 'array'
                   OR jsonb_array_length(spec_row.required_test_parameters::jsonb) < 1 THEN
                    RAISE EXCEPTION 'Approved IC optocoupler sampling plan is incomplete or exceeds the lot quantity';
                END IF;

                SELECT count(*) INTO complete_unit_count
                  FROM (
                        SELECT record.unit_identifier
                          FROM ic_optocoupler_test_records record
                         WHERE record.lot_id = NEW.id
                           AND record.specification_revision = spec_row.specification_revision
                         GROUP BY record.unit_identifier
                        HAVING NOT EXISTS (
                            SELECT 1
                              FROM jsonb_array_elements_text(spec_row.required_test_parameters::jsonb) AS required(parameter_code)
                             WHERE NOT EXISTS (
                                SELECT 1
                                  FROM ic_optocoupler_test_records unit_record
                                 WHERE unit_record.lot_id = NEW.id
                                   AND unit_record.specification_revision = spec_row.specification_revision
                                   AND unit_record.unit_identifier = record.unit_identifier
                                   AND upper(btrim(unit_record.parameter_code)) = upper(btrim(required.parameter_code))
                             )
                        )
                  ) complete_units;

                IF complete_unit_count < spec_row.required_sample_quantity THEN
                    RAISE EXCEPTION 'IC lot final release does not meet the approved unit and parameter sampling coverage';
                END IF;

                IF EXISTS (
                    SELECT 1
                      FROM ic_optocoupler_test_records record
                      LEFT JOIN nonconformities nc ON nc.optocoupler_test_record_id = record.id
                     WHERE record.lot_id = NEW.id
                       AND record.verdict = 'fail'
                       AND nc.id IS NULL
                ) OR EXISTS (
                    SELECT 1
                      FROM ic_reliability_studies study
                      JOIN ic_reliability_observations observation ON observation.study_id = study.id
                      LEFT JOIN nonconformities nc ON nc.reliability_observation_id = observation.id
                     WHERE study.lot_id = NEW.id
                       AND observation.result = 'fail'
                       AND nc.id IS NULL
                ) OR EXISTS (
                    SELECT 1
                      FROM ic_electrical_measurements measurement
                      LEFT JOIN nonconformities nc ON nc.electrical_measurement_id = measurement.id
                     WHERE measurement.lot_id = NEW.id
                       AND measurement.verdict = 'fail'
                       AND nc.id IS NULL
                ) OR EXISTS (
                    SELECT 1
                      FROM ic_package_inspections inspection
                      LEFT JOIN nonconformities nc ON nc.package_inspection_id = inspection.id
                     WHERE inspection.lot_id = NEW.id
                       AND inspection.result = 'fail'
                       AND nc.id IS NULL
                ) OR EXISTS (
                    SELECT 1
                      FROM nonconformities nc
                     WHERE nc.status <> 'closed'
                       AND (
                           nc.optocoupler_test_record_id IN (
                               SELECT id FROM ic_optocoupler_test_records WHERE lot_id = NEW.id
                           )
                           OR nc.reliability_observation_id IN (
                               SELECT observation.id
                                 FROM ic_reliability_observations observation
                                 JOIN ic_reliability_studies study ON study.id = observation.study_id
                                WHERE study.lot_id = NEW.id
                           )
                           OR nc.electrical_measurement_id IN (
                               SELECT id FROM ic_electrical_measurements WHERE lot_id = NEW.id
                           )
                           OR nc.package_inspection_id IN (
                               SELECT id FROM ic_package_inspections WHERE lot_id = NEW.id
                           )
                       )
                ) OR EXISTS (
                    SELECT 1
                      FROM nonconformities nc
                     WHERE (
                           nc.optocoupler_test_record_id IN (
                               SELECT id FROM ic_optocoupler_test_records WHERE lot_id = NEW.id
                           )
                           OR nc.reliability_observation_id IN (
                               SELECT observation.id
                                 FROM ic_reliability_observations observation
                                 JOIN ic_reliability_studies study ON study.id = observation.study_id
                                WHERE study.lot_id = NEW.id
                           )
                           OR nc.electrical_measurement_id IN (
                               SELECT id FROM ic_electrical_measurements WHERE lot_id = NEW.id
                           )
                           OR nc.package_inspection_id IN (
                               SELECT id FROM ic_package_inspections WHERE lot_id = NEW.id
                           )
                       )
                       AND (
                           nc.created_by = NEW.quality_released_by
                           OR nc.closed_by = NEW.quality_released_by
                       )
                ) THEN
                    RAISE EXCEPTION 'Untracked failures or open nonconformities prevent IC lot quality release';
                END IF;

                RETURN NEW;
            END IF;

            IF OLD.status = 'received' AND NEW.status = 'in_testing' THEN
                IF NEW.hold_previous_status IS DISTINCT FROM OLD.hold_previous_status
                   OR NEW.hold_reason IS DISTINCT FROM OLD.hold_reason
                   OR NEW.hold_nc_id IS DISTINCT FROM OLD.hold_nc_id
                   OR NEW.held_by IS DISTINCT FROM OLD.held_by
                   OR NEW.held_at IS DISTINCT FROM OLD.held_at
                   OR NEW.release_reason IS DISTINCT FROM OLD.release_reason
                   OR NEW.released_by IS DISTINCT FROM OLD.released_by
                   OR NEW.released_at IS DISTINCT FROM OLD.released_at
                   OR NEW.quality_release_reason IS DISTINCT FROM OLD.quality_release_reason
                   OR NEW.quality_released_by IS DISTINCT FROM OLD.quality_released_by
                   OR NEW.quality_released_at IS DISTINCT FROM OLD.quality_released_at THEN
                    RAISE EXCEPTION 'Starting IC lot testing cannot change quality disposition evidence';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'in_testing' AND NEW.status = 'tested' THEN
                IF NEW.hold_previous_status IS DISTINCT FROM OLD.hold_previous_status
                   OR NEW.hold_reason IS DISTINCT FROM OLD.hold_reason
                   OR NEW.hold_nc_id IS DISTINCT FROM OLD.hold_nc_id
                   OR NEW.held_by IS DISTINCT FROM OLD.held_by
                   OR NEW.held_at IS DISTINCT FROM OLD.held_at
                   OR NEW.release_reason IS DISTINCT FROM OLD.release_reason
                   OR NEW.released_by IS DISTINCT FROM OLD.released_by
                   OR NEW.released_at IS DISTINCT FROM OLD.released_at
                   OR NEW.quality_release_reason IS DISTINCT FROM OLD.quality_release_reason
                   OR NEW.quality_released_by IS DISTINCT FROM OLD.quality_released_by
                   OR NEW.quality_released_at IS DISTINCT FROM OLD.quality_released_at THEN
                    RAISE EXCEPTION 'Completing IC lot testing cannot change quality disposition evidence';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'IC lot status transition is not permitted by the controlled quality lifecycle';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_lot_lifecycle_guard
        BEFORE UPDATE ON ic_lots
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_lot_lifecycle()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION prevent_ic_lot_delete()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'IC lot traceability records cannot be deleted';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_lot_no_delete
        BEFORE DELETE ON ic_lots
        FOR EACH ROW
        EXECUTE FUNCTION prevent_ic_lot_delete()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_lot_no_delete ON ic_lots")
    op.execute("DROP FUNCTION IF EXISTS prevent_ic_lot_delete()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_lot_lifecycle_guard ON ic_lots")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_lot_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_lot_insert_guard ON ic_lots")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_lot_insert()")
    op.execute("ALTER TABLE ic_lots DROP CONSTRAINT IF EXISTS ck_ic_lot_status_valid")
    op.execute("ALTER TABLE ic_lots DROP CONSTRAINT IF EXISTS ck_ic_lot_quantity_positive")
