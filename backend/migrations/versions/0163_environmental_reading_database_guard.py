"""Enforce database-level immutability for environmental readings."""

from alembic import op

revision = "0163_environmental_reading_database_guard"
down_revision = "0162_equipment_calibration_certificate_files"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION reject_environmental_reading_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'Environmental condition readings are append-only and cannot be updated or deleted';
            RETURN NULL;
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER trg_environmental_condition_readings_immutable
        BEFORE UPDATE OR DELETE ON environmental_condition_readings
        FOR EACH ROW
        EXECUTE FUNCTION reject_environmental_reading_mutation()
    """)


def downgrade() -> None:
    op.execute(
        "DROP TRIGGER IF EXISTS trg_environmental_condition_readings_immutable "
        "ON environmental_condition_readings"
    )
    op.execute("DROP FUNCTION IF EXISTS reject_environmental_reading_mutation()")
