"""Protect registered sample identity and receipt evidence at the database layer."""

from alembic import op

revision = "0170_sample_identity_database_guard"
down_revision = "0169_calibration_impact_database_guards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_sample_identity_update()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF ROW(
                NEW.sample_code, NEW.customer_id, NEW.contract_id,
                NEW.manufacturer, NEW.model, NEW.lot_number,
                NEW.serial_number, NEW.quantity, NEW.condition_on_receipt,
                NEW.received_at, NEW.created_by
            ) IS DISTINCT FROM ROW(
                OLD.sample_code, OLD.customer_id, OLD.contract_id,
                OLD.manufacturer, OLD.model, OLD.lot_number,
                OLD.serial_number, OLD.quantity, OLD.condition_on_receipt,
                OLD.received_at, OLD.created_by
            ) THEN
                RAISE EXCEPTION 'Sample identity and receipt evidence are immutable; record changes as controlled events';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_sample_identity_update_guard
        BEFORE UPDATE ON samples
        FOR EACH ROW
        EXECUTE FUNCTION guard_sample_identity_update()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_sample_identity_update_guard ON samples")
    op.execute("DROP FUNCTION IF EXISTS guard_sample_identity_update()")
