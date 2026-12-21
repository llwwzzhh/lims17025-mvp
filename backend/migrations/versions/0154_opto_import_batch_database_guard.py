"""Protect original optocoupler import files and parsed evidence in PostgreSQL."""
from alembic import op

revision = "0154_opto_import_batch_database_guard"
down_revision = "0153_opto_source_and_snapshot_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_laboratory_optocoupler_import_batch()
        RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Optocoupler import batch source evidence cannot be deleted';
            END IF;

            IF ROW(
                NEW.original_filename, NEW.file_format, NEW.content_type,
                NEW.file_size, NEW.sha256, NEW.raw_file_data,
                NEW.template_id, NEW.retest_of_record_id, NEW.retest_reason,
                NEW.sample_id, NEW.product_id, NEW.equipment_id,
                NEW.method_document_id, NEW.method_version,
                NEW.specification_revision, NEW.row_count, NEW.valid_count, NEW.invalid_count,
                NEW.imported_by, NEW.imported_at
            ) IS DISTINCT FROM ROW(
                OLD.original_filename, OLD.file_format, OLD.content_type,
                OLD.file_size, OLD.sha256, OLD.raw_file_data,
                OLD.template_id, OLD.retest_of_record_id, OLD.retest_reason,
                OLD.sample_id, OLD.product_id, OLD.equipment_id,
                OLD.method_document_id, OLD.method_version,
                OLD.specification_revision, OLD.row_count, OLD.valid_count, OLD.invalid_count,
                OLD.imported_by, OLD.imported_at
            ) THEN
                RAISE EXCEPTION 'Optocoupler import batch source evidence is immutable';
            END IF;

            IF NEW.column_mapping::jsonb IS DISTINCT FROM OLD.column_mapping::jsonb
                OR NEW.source_headers::jsonb IS DISTINCT FROM OLD.source_headers::jsonb
                OR NEW.template_snapshot::jsonb IS DISTINCT FROM OLD.template_snapshot::jsonb
                OR NEW.parsed_rows::jsonb IS DISTINCT FROM OLD.parsed_rows::jsonb THEN
                RAISE EXCEPTION 'Optocoupler import batch JSON evidence is immutable';
            END IF;

            IF NEW.status IS DISTINCT FROM OLD.status THEN
                IF OLD.status <> 'previewed' OR NEW.status <> 'committed' THEN
                    RAISE EXCEPTION 'Invalid optocoupler import batch status transition: % -> %', OLD.status, NEW.status;
                END IF;
                IF NEW.committed_by IS NULL OR NEW.committed_at IS NULL THEN
                    RAISE EXCEPTION 'Committing an optocoupler import batch requires actor and timestamp';
                END IF;
            ELSIF ROW(NEW.committed_by, NEW.committed_at)
                IS DISTINCT FROM ROW(OLD.committed_by, OLD.committed_at) THEN
                RAISE EXCEPTION 'Import batch commit attribution can change only during previewed -> committed';
            END IF;

            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trg_laboratory_optocoupler_import_batch_guard
        BEFORE UPDATE OR DELETE ON laboratory_optocoupler_import_batches
        FOR EACH ROW EXECUTE FUNCTION guard_laboratory_optocoupler_import_batch();
    """)


def downgrade() -> None:
    op.execute("""
        DROP TRIGGER IF EXISTS trg_laboratory_optocoupler_import_batch_guard
        ON laboratory_optocoupler_import_batches;
    """)
    op.execute("DROP FUNCTION IF EXISTS guard_laboratory_optocoupler_import_batch();")
