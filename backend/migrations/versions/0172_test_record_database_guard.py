"""Protect original semiconductor measurement records at the database layer."""

from alembic import op

revision = "0172_test_record_database_guard"
down_revision = "0171_test_task_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION reject_test_record_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION '% measurement records are append-only original test evidence and cannot be updated or deleted', TG_TABLE_NAME;
        END;
        $$;
    """)
    for table, trigger in (
        ("ic_optocoupler_test_records", "trg_ic_optocoupler_test_records_immutable"),
        ("laboratory_optocoupler_test_records", "trg_laboratory_optocoupler_test_records_immutable"),
    ):
        op.execute(f"""
            CREATE TRIGGER {trigger}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION reject_test_record_mutation()
        """)


def downgrade() -> None:
    for table, trigger in (
        ("laboratory_optocoupler_test_records", "trg_laboratory_optocoupler_test_records_immutable"),
        ("ic_optocoupler_test_records", "trg_ic_optocoupler_test_records_immutable"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS reject_test_record_mutation()")
