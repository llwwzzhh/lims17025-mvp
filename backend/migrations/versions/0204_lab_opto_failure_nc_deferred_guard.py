"""Require every failed independent-laboratory optocoupler result to retain its linked NC."""

from alembic import op

revision = "0204_lab_opto_failure_nc_deferred_guard"
down_revision = "0204_ic_product_lifecycle_history_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION verify_lab_opto_test_record_nonconformity()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE
            record_row RECORD;
            nc_row RECORD;
        BEGIN
            SELECT id, verdict, sample_id, recorded_by
              INTO record_row
              FROM laboratory_optocoupler_test_records
             WHERE id = NEW.id;

            IF NOT FOUND THEN
                RETURN NULL;
            END IF;

            SELECT id, source, sample_id, laboratory_optocoupler_test_record_id, created_by
              INTO nc_row
              FROM nonconformities
             WHERE laboratory_optocoupler_test_record_id = record_row.id
             FOR UPDATE;

            IF record_row.verdict = 'fail' THEN
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Failed laboratory optocoupler result must commit with its linked nonconformity';
                END IF;

                IF nc_row.source <> 'laboratory_optocoupler_test'
                   OR nc_row.sample_id <> record_row.sample_id
                   OR nc_row.laboratory_optocoupler_test_record_id <> record_row.id
                   OR nc_row.created_by <> record_row.recorded_by THEN
                    RAISE EXCEPTION 'Failed laboratory result nonconformity must preserve exact source, sample and executor provenance';
                END IF;
            ELSIF FOUND THEN
                RAISE EXCEPTION 'A passing laboratory result cannot be linked as the source of a failure nonconformity';
            END IF;

            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_lab_opto_failure_nc_deferred_guard
        AFTER INSERT ON laboratory_optocoupler_test_records
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW
        EXECUTE FUNCTION verify_lab_opto_test_record_nonconformity()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_lab_opto_failure_nc_deferred_guard ON laboratory_optocoupler_test_records")
    op.execute("DROP FUNCTION IF EXISTS verify_lab_opto_test_record_nonconformity()")
