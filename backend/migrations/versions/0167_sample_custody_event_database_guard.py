"""Enforce append-only sample receipt and custody event evidence in PostgreSQL."""

from alembic import op

revision = "0167_sample_custody_event_database_guard"
down_revision = "0166_equipment_custody_database_guards"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION reject_sample_custody_event_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only sample receipt/custody evidence and cannot be updated or deleted', TG_TABLE_NAME;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_sample_events_append_only
        BEFORE UPDATE OR DELETE ON sample_events
        FOR EACH ROW
        EXECUTE FUNCTION reject_sample_custody_event_mutation()
    """)
    op.execute("""
        CREATE TRIGGER trg_sample_receipt_inspections_append_only
        BEFORE UPDATE OR DELETE ON sample_receipt_inspections
        FOR EACH ROW
        EXECUTE FUNCTION reject_sample_custody_event_mutation()
    """)


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_sample_receipt_inspections_append_only "
        "ON sample_receipt_inspections"
    )
    op.execute(
        "DROP TRIGGER IF EXISTS trg_sample_events_append_only ON sample_events"
    )
    op.execute("DROP FUNCTION IF EXISTS reject_sample_custody_event_mutation()")
