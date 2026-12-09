"""Validate IC package inspection source scope and deferred fail-to-NC linkage."""

from alembic import op

revision = "0195_ic_package_inspection_insert_guard"
down_revision = "0194_ic_reliability_study_insert_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_ic_package_inspection_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            lot_row RECORD;
            profile_row RECORD;
            method_row RECORD;
            equipment_row RECORD;
            selected_profile_item JSONB;
            criteria_method RECORD;
        BEGIN
            SELECT id, product_id, status
              INTO lot_row
              FROM ic_lots
             WHERE id = NEW.lot_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Package inspection lot does not exist';
            END IF;

            IF lot_row.product_id <> NEW.product_id
               OR lot_row.status IN ('hold', 'released', 'scrapped') THEN
                RAISE EXCEPTION 'Package inspection requires a matching eligible product lot';
            END IF;

            SELECT id, package_type, status, inspection_items
              INTO profile_row
              FROM ic_package_inspection_profiles
             WHERE id = NEW.profile_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Package inspection profile does not exist';
            END IF;

            IF profile_row.status <> 'active'
               OR profile_row.package_type <> NEW.package_type
               OR jsonb_typeof(profile_row.inspection_items::jsonb) <> 'array' THEN
                RAISE EXCEPTION 'Package inspection requires an active profile for the exact package type';
            END IF;

            SELECT value INTO selected_profile_item
              FROM jsonb_array_elements(profile_row.inspection_items::jsonb) AS items(value)
             WHERE value->>'name' = NEW.inspection_item
                OR value->>'code' = NEW.inspection_item;

            IF selected_profile_item IS NULL
               OR NULLIF(BTRIM(selected_profile_item->>'criteria_document_id'), '') IS NULL
               OR NULLIF(BTRIM(selected_profile_item->>'criteria_document_version'), '') IS NULL THEN
                RAISE EXCEPTION 'Package inspection item must exist in the approved profile with controlled criteria';
            END IF;

            SELECT id, status, current_version
              INTO method_row
              FROM controlled_documents
             WHERE id = NEW.method_document_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Package inspection controlled method does not exist';
            END IF;

            IF method_row.status <> 'active'
               OR method_row.current_version <> NEW.method_version THEN
                RAISE EXCEPTION 'Package inspection requires an active method at its exact current version';
            END IF;

            SELECT id, status, current_version
              INTO criteria_method
              FROM controlled_documents
             WHERE id = (selected_profile_item->>'criteria_document_id')::integer
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Package profile acceptance criteria document does not exist';
            END IF;

            IF criteria_method.status <> 'active'
               OR criteria_method.current_version <> selected_profile_item->>'criteria_document_version' THEN
                RAISE EXCEPTION 'Package profile acceptance criteria must reference an active controlled document version';
            END IF;

            IF NEW.equipment_id IS NOT NULL THEN
                SELECT id, status, calibration_due_at, maintenance_due_at
                  INTO equipment_row
                  FROM equipment
                 WHERE id = NEW.equipment_id
                 FOR UPDATE;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Package inspection equipment does not exist';
                END IF;

                IF equipment_row.status <> 'available'
                   OR equipment_row.calibration_due_at IS NULL
                   OR equipment_row.calibration_due_at < CURRENT_TIMESTAMP
                   OR (equipment_row.maintenance_due_at IS NOT NULL
                       AND equipment_row.maintenance_due_at < CURRENT_TIMESTAMP) THEN
                    RAISE EXCEPTION 'Package inspection equipment must be available with current calibration and maintenance';
                END IF;
            END IF;

            IF NULLIF(BTRIM(NEW.unit_identifier), '') IS NULL
               OR NEW.result NOT IN ('pass', 'fail', 'conditional', 'not_applicable')
               OR NEW.disposition NOT IN ('pending', 'accept', 'reject', 'rework', 'use_as_is')
               OR (NEW.result = 'fail' AND (
                    NEW.disposition IN ('accept', 'use_as_is')
                    OR NULLIF(BTRIM(NEW.defect_code), '') IS NULL
                    OR (NULLIF(BTRIM(NEW.evidence_reference), '') IS NULL
                        AND COALESCE(NEW.inspection_data::jsonb, '{}'::jsonb) = '{}'::jsonb)
               ))
               OR NEW.nonconformity_id IS NOT NULL THEN
                RAISE EXCEPTION 'Package inspection result, disposition and initial failure evidence are invalid';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_ic_package_inspection_insert_guard
        BEFORE INSERT ON ic_package_inspections
        FOR EACH ROW
        EXECUTE FUNCTION guard_ic_package_inspection_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION verify_ic_package_inspection_failure_disposition()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            current_row RECORD;
            nc_row RECORD;
            lot_status TEXT;
        BEGIN
            SELECT id, result, nonconformity_id, lot_id, inspected_by
              INTO current_row
              FROM ic_package_inspections
             WHERE id = NEW.id;

            IF NOT FOUND THEN
                RETURN NULL;
            END IF;

            IF current_row.result = 'fail' THEN
                IF current_row.nonconformity_id IS NULL THEN
                    RAISE EXCEPTION 'Failed package inspection must commit with its matching nonconformity and lot quality hold';
                END IF;

                SELECT id, source, created_by INTO nc_row
                  FROM nonconformities
                 WHERE id = current_row.nonconformity_id;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Failed package inspection nonconformity record does not exist';
                END IF;

                SELECT status INTO lot_status
                  FROM ic_lots
                 WHERE id = current_row.lot_id;

                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Failed package inspection nonconformity record does not exist';
                END IF;

                IF nc_row.source <> 'ic_package_inspection'
                   OR nc_row.created_by <> current_row.inspected_by
                   OR lot_status <> 'hold' THEN
                    RAISE EXCEPTION 'Failed package inspection must commit with its matching nonconformity and lot quality hold';
                END IF;
            ELSIF current_row.nonconformity_id IS NOT NULL THEN
                RAISE EXCEPTION 'Only a failed package inspection may link an automatic nonconformity';
            END IF;

            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_ic_package_inspection_failure_disposition_guard
        AFTER INSERT OR UPDATE ON ic_package_inspections
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION verify_ic_package_inspection_failure_disposition()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ic_package_inspection_failure_disposition_guard ON ic_package_inspections")
    op.execute("DROP FUNCTION IF EXISTS verify_ic_package_inspection_failure_disposition()")
    op.execute("DROP TRIGGER IF EXISTS trg_ic_package_inspection_insert_guard ON ic_package_inspections")
    op.execute("DROP FUNCTION IF EXISTS guard_ic_package_inspection_insert()")
