"""Validate immutable Excel/CSV import evidence and versioned parser-template lifecycle."""

from alembic import op
import sqlalchemy as sa

revision = "0200_lab_opto_import_evidence_database_guard"
down_revision = "0199_ic_opto_specification_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    duplicate_active = op.get_bind().execute(sa.text("""
        SELECT EXISTS (
            SELECT 1
              FROM laboratory_optocoupler_import_templates
             WHERE status = 'active'
             GROUP BY template_code
            HAVING COUNT(*) > 1
        )
    """)).scalar()
    if duplicate_active:
        raise RuntimeError("An optocoupler import template code has multiple active versions")

    duplicate_committed_sources = op.get_bind().execute(sa.text("""
        SELECT EXISTS (
            SELECT 1
              FROM laboratory_optocoupler_import_batches
             WHERE status = 'committed'
             GROUP BY sample_id, sha256
            HAVING COUNT(*) > 1
        )
    """)).scalar()
    if duplicate_committed_sources:
        raise RuntimeError("A source file has been committed more than once for the same customer sample")

    op.create_index(
        "uq_lab_opto_import_template_single_active",
        "laboratory_optocoupler_import_templates",
        ["template_code"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "uq_lab_opto_import_committed_sample_sha",
        "laboratory_optocoupler_import_batches",
        ["sample_id", "sha256"],
        unique=True,
        postgresql_where=sa.text("status = 'committed'"),
    )

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_import_template_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF NEW.status <> 'active'
               OR NULLIF(BTRIM(NEW.template_code), '') IS NULL
               OR NEW.template_code !~ '^[a-z0-9][a-z0-9._-]{1,79}$'
               OR NULLIF(BTRIM(NEW.name), '') IS NULL
               OR NULLIF(BTRIM(NEW.source_system), '') IS NULL
               OR NEW.file_format NOT IN ('any', 'csv', 'xlsx', 'xls')
               OR NEW.version < 1
               OR jsonb_typeof(NEW.column_mapping::jsonb) <> 'object'
               OR NEW.column_mapping::jsonb = '{}'::jsonb
               OR NEW.created_by IS NULL OR NEW.created_at IS NULL
               OR NEW.activated_by IS NULL OR NEW.activated_at IS NULL THEN
                RAISE EXCEPTION 'Import template must be created as a complete, attributed active version';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_each(NEW.column_mapping::jsonb) AS mapping(field_name, header_name)
                 WHERE NULLIF(BTRIM(field_name), '') IS NULL
                    OR NULLIF(BTRIM(header_name #>> '{}'), '') IS NULL
                    OR jsonb_typeof(header_name) <> 'string'
            ) THEN
                RAISE EXCEPTION 'Import template mapping must contain non-empty text headers';
            END IF;

            IF EXISTS (
                SELECT 1 FROM laboratory_optocoupler_import_templates
                 WHERE template_code = NEW.template_code
                   AND version >= NEW.version
            ) THEN
                RAISE EXCEPTION 'Import template version must increase monotonically for its template code';
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_import_template_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_import_templates
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_import_template_insert()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_import_template_lifecycle()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Versioned import template history cannot be deleted';
            END IF;

            IF (to_jsonb(OLD) - ARRAY['status', 'activated_by', 'activated_at'])
               IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY['status', 'activated_by', 'activated_at']) THEN
                RAISE EXCEPTION 'Import template mapping and version identity are immutable; create a new version';
            END IF;

            IF OLD.status = 'active' AND NEW.status = 'inactive' THEN
                IF NEW.activated_by IS DISTINCT FROM OLD.activated_by
                   OR NEW.activated_at IS DISTINCT FROM OLD.activated_at THEN
                    RAISE EXCEPTION 'Deactivating an import template cannot rewrite its activation attribution';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'inactive' AND NEW.status = 'active' THEN
                IF NEW.activated_by IS NULL OR NEW.activated_at IS NULL
                   OR NEW.activated_at <= OLD.activated_at THEN
                    RAISE EXCEPTION 'Reactivating an import template requires fresh actor and timestamp attribution';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Import template lifecycle permits only active <-> inactive transitions';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_import_template_lifecycle_guard
        BEFORE UPDATE OR DELETE ON laboratory_optocoupler_import_templates
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_import_template_lifecycle()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_lab_opto_import_batch_insert()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            sample_row RECORD;
            product_row RECORD;
            method_row RECORD;
            method_version_row RECORD;
            equipment_row RECORD;
            specification_row RECORD;
            template_row RECORD;
            retest_row RECORD;
            parsed_count BIGINT;
        BEGIN
            IF NEW.status <> 'previewed'
               OR NEW.committed_by IS NOT NULL OR NEW.committed_at IS NOT NULL
               OR NULLIF(BTRIM(NEW.original_filename), '') IS NULL
               OR NEW.file_format NOT IN ('csv', 'xlsx', 'xls')
               OR right(lower(NEW.original_filename), length(NEW.file_format) + 1)
                    <> '.' || NEW.file_format
               OR NEW.file_size < 1
               OR octet_length(NEW.raw_file_data) <> NEW.file_size
               OR COALESCE(NEW.sha256, '') !~ '^[0-9a-f]{64}$'
               OR jsonb_typeof(NEW.column_mapping::jsonb) <> 'object'
               OR jsonb_typeof(NEW.source_headers::jsonb) <> 'array'
               OR jsonb_array_length(NEW.source_headers::jsonb) < 1
               OR jsonb_typeof(NEW.template_snapshot::jsonb) <> 'object'
               OR jsonb_typeof(NEW.parsed_rows::jsonb) <> 'array'
               OR NEW.row_count < 1
               OR NEW.imported_by IS NULL OR NEW.imported_at IS NULL
               OR NEW.valid_count < 0 OR NEW.invalid_count < 0 THEN
                RAISE EXCEPTION 'Import batch must preserve a non-empty original CSV/XLS/XLSX file and valid preview evidence';
            END IF;

            parsed_count := jsonb_array_length(NEW.parsed_rows::jsonb);
            IF parsed_count <> NEW.row_count
               OR NEW.valid_count + NEW.invalid_count <> NEW.row_count
               OR NEW.valid_count <> (
                    SELECT count(*) FROM jsonb_array_elements(NEW.parsed_rows::jsonb) AS rows(value)
                     WHERE value->>'valid' = 'true'
               )
               OR NEW.invalid_count <> (
                    SELECT count(*) FROM jsonb_array_elements(NEW.parsed_rows::jsonb) AS rows(value)
                     WHERE value->>'valid' = 'false'
               )
               OR (
                    SELECT count(DISTINCT (value->>'source_row')::integer)
                      FROM jsonb_array_elements(NEW.parsed_rows::jsonb) AS rows(value)
               ) <> NEW.row_count THEN
                RAISE EXCEPTION 'Import batch row and validation counts must match the stored parsed preview';
            END IF;

            IF EXISTS (
                SELECT 1
                  FROM jsonb_array_elements(NEW.parsed_rows::jsonb) AS rows(value)
                 WHERE jsonb_typeof(value) <> 'object'
                    OR COALESCE((value->>'source_row')::integer, 0) < 2
                    OR jsonb_typeof(value->'valid') <> 'boolean'
                    OR jsonb_typeof(value->'errors') <> 'array'
            ) THEN
                RAISE EXCEPTION 'Import preview rows must retain source row numbers, validation state and error evidence';
            END IF;

            SELECT s.id, s.customer_id, s.contract_id, s.model, s.quantity,
                   s.receipt_status, s.status, c.customer_id AS contract_customer_id,
                   c.review_status AS contract_status
              INTO sample_row
              FROM samples s
              JOIN contracts c ON c.id = s.contract_id
             WHERE s.id = NEW.sample_id
             FOR UPDATE OF s, c;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Import batch sample or its customer contract does not exist';
            END IF;

            SELECT id, product_code, product_name, device_family
              INTO product_row
              FROM ic_products
             WHERE id = NEW.product_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Import batch product does not exist';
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
                RAISE EXCEPTION 'Import batch sample, accepted customer contract and optocoupler product scope must match';
            END IF;

            SELECT id, status, current_version
              INTO method_row
              FROM controlled_documents
             WHERE id = NEW.method_document_id
             FOR UPDATE;

            IF NOT FOUND THEN
                RAISE EXCEPTION 'Import batch controlled method does not exist';
            END IF;

            IF method_row.status <> 'active' OR method_row.current_version <> NEW.method_version THEN
                RAISE EXCEPTION 'Import batch requires the exact active controlled method version';
            END IF;

            SELECT id, status, approved_by, approved_at
              INTO method_version_row
              FROM document_versions
             WHERE document_id = NEW.method_document_id
               AND version = NEW.method_version
             FOR UPDATE;

            IF NOT FOUND OR method_version_row.status <> 'approved'
               OR method_version_row.approved_by IS NULL
               OR method_version_row.approved_at IS NULL THEN
                RAISE EXCEPTION 'Import batch method version must have independent approval evidence';
            END IF;

            SELECT id, status, calibration_due_at, maintenance_due_at
              INTO equipment_row
              FROM equipment
             WHERE id = NEW.equipment_id
             FOR UPDATE;

            IF NOT FOUND OR equipment_row.status <> 'available'
               OR equipment_row.calibration_due_at IS NULL
               OR equipment_row.calibration_due_at < CURRENT_TIMESTAMP
               OR (equipment_row.maintenance_due_at IS NOT NULL
                   AND equipment_row.maintenance_due_at < CURRENT_TIMESTAMP) THEN
                RAISE EXCEPTION 'Import batch equipment must be available, calibrated and within maintenance';
            END IF;

            SELECT id, status INTO specification_row
              FROM ic_optocoupler_specifications
             WHERE product_id = NEW.product_id
               AND specification_revision = NEW.specification_revision
             FOR UPDATE;

            IF NOT FOUND OR specification_row.status <> 'approved' THEN
                RAISE EXCEPTION 'Import batch must reference an approved product specification revision';
            END IF;

            IF NEW.template_id IS NULL THEN
                IF NEW.template_snapshot::jsonb <> '{}'::jsonb THEN
                    RAISE EXCEPTION 'A batch without a template cannot contain template snapshot metadata';
                END IF;
            ELSE
                SELECT id, template_code, name, source_system, file_format, version,
                       column_mapping, status, activated_by, activated_at
                  INTO template_row
                  FROM laboratory_optocoupler_import_templates
                 WHERE id = NEW.template_id
                 FOR UPDATE;

                IF NOT FOUND OR template_row.status <> 'active'
                   OR template_row.file_format NOT IN ('any', NEW.file_format)
                   OR COALESCE(NEW.template_snapshot::jsonb->>'id', '') <> template_row.id::text
                   OR COALESCE(NEW.template_snapshot::jsonb->>'template_code', '') <> template_row.template_code
                   OR COALESCE(NEW.template_snapshot::jsonb->>'version', '') <> template_row.version::text
                   OR COALESCE(NEW.template_snapshot::jsonb->>'name', '') <> template_row.name
                   OR COALESCE(NEW.template_snapshot::jsonb->>'source_system', '') <> template_row.source_system
                   OR COALESCE(NEW.template_snapshot::jsonb->>'file_format', '') <> template_row.file_format
                   OR COALESCE(NEW.template_snapshot::jsonb->>'activated_by', '') <> template_row.activated_by::text
                   OR COALESCE(NEW.template_snapshot::jsonb->>'column_mapping_sha256', '') !~ '^[0-9a-f]{64}
                    RAISE EXCEPTION 'Import batch template snapshot must match the exact active template version';
                END IF;
            END IF;

            IF NEW.retest_of_record_id IS NULL THEN
                IF NEW.retest_reason IS NOT NULL THEN
                    RAISE EXCEPTION 'A retest reason requires a linked original failed record';
                END IF;
            ELSE
                SELECT id, sample_id, product_id, specification_revision,
                       unit_identifier, parameter_code, verdict
                  INTO retest_row
                  FROM laboratory_optocoupler_test_records
                 WHERE id = NEW.retest_of_record_id
                 FOR UPDATE;

                IF NOT FOUND OR retest_row.sample_id <> NEW.sample_id
                   OR retest_row.product_id <> NEW.product_id
                   OR retest_row.specification_revision <> NEW.specification_revision
                   OR retest_row.verdict <> 'fail'
                   OR EXISTS (
                        SELECT 1 FROM laboratory_optocoupler_retests
                         WHERE original_test_record_id = retest_row.id
                   )
                   OR NULLIF(BTRIM(NEW.retest_reason), '') IS NULL
                   OR length(btrim(NEW.retest_reason)) < 10
                   OR jsonb_array_length(NEW.parsed_rows::jsonb) <> 1
                   OR NEW.parsed_rows::jsonb->0->>'unit_identifier' <> retest_row.unit_identifier
                   OR NEW.parsed_rows::jsonb->0->>'parameter_code' <> retest_row.parameter_code THEN
                    RAISE EXCEPTION 'Retest import batch must contain exactly one matching result for an original failed measurement';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_import_batch_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_import_batches
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_import_batch_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_import_batch_insert_guard ON laboratory_optocoupler_import_batches")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_import_batch_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_import_template_lifecycle_guard ON laboratory_optocoupler_import_templates")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_import_template_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_import_template_insert_guard ON laboratory_optocoupler_import_templates")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_import_template_insert()")
    op.drop_index("uq_lab_opto_import_committed_sample_sha", table_name="laboratory_optocoupler_import_batches")
    op.drop_index("uq_lab_opto_import_template_single_active", table_name="laboratory_optocoupler_import_templates")

                   OR NEW.template_snapshot::jsonb->'column_mapping'
                        IS DISTINCT FROM template_row.column_mapping::jsonb
                   OR (NEW.template_snapshot::jsonb->>'activated_at')::timestamptz
                        IS DISTINCT FROM template_row.activated_at THEN
                    RAISE EXCEPTION 'Import batch template snapshot must match the exact active template version';
                END IF;
            END IF;

            IF NEW.retest_of_record_id IS NULL THEN
                IF NEW.retest_reason IS NOT NULL THEN
                    RAISE EXCEPTION 'A retest reason requires a linked original failed record';
                END IF;
            ELSE
                SELECT id, sample_id, product_id, specification_revision,
                       unit_identifier, parameter_code, verdict
                  INTO retest_row
                  FROM laboratory_optocoupler_test_records
                 WHERE id = NEW.retest_of_record_id
                 FOR UPDATE;

                IF NOT FOUND OR retest_row.sample_id <> NEW.sample_id
                   OR retest_row.product_id <> NEW.product_id
                   OR retest_row.specification_revision <> NEW.specification_revision
                   OR retest_row.verdict <> 'fail'
                   OR NULLIF(BTRIM(NEW.retest_reason), '') IS NULL
                   OR length(btrim(NEW.retest_reason)) < 10
                   OR jsonb_array_length(NEW.parsed_rows::jsonb) <> 1
                   OR NEW.parsed_rows::jsonb->0->>'unit_identifier' <> retest_row.unit_identifier
                   OR NEW.parsed_rows::jsonb->0->>'parameter_code' <> retest_row.parameter_code THEN
                    RAISE EXCEPTION 'Retest import batch must contain exactly one matching result for an original failed measurement';
                END IF;
            END IF;

            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_lab_opto_import_batch_insert_guard
        BEFORE INSERT ON laboratory_optocoupler_import_batches
        FOR EACH ROW
        EXECUTE FUNCTION guard_lab_opto_import_batch_insert()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_import_batch_insert_guard ON laboratory_optocoupler_import_batches")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_import_batch_insert()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_import_template_lifecycle_guard ON laboratory_optocoupler_import_templates")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_import_template_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_import_template_insert_guard ON laboratory_optocoupler_import_templates")
    op.execute("DROP FUNCTION IF EXISTS guard_lab_opto_import_template_insert()")
    op.drop_index("uq_lab_opto_import_template_single_active", table_name="laboratory_optocoupler_import_templates")
