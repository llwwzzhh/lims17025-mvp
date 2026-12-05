"""Enforce append-only external laboratory result evidence in PostgreSQL."""

from alembic import op

revision = "0151_external_result_database_immutability"
down_revision = "0150_opto_report_single_successor"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE FUNCTION reject_external_test_result_mutation()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION '% records are append-only; submit a corrected external report as a new record', TG_TABLE_NAME;
            RETURN NULL;
        END;
        $$
    """)
    for table, trigger in (
        ("external_test_result_submissions", "trg_external_result_submissions_immutable"),
        ("external_test_result_reviews", "trg_external_result_reviews_immutable"),
        ("external_task_delivery_deadline_events", "trg_external_result_deadlines_immutable"),
        ("external_test_result_nonconformity_links", "trg_external_result_nc_links_immutable"),
        ("external_test_result_files", "trg_external_result_files_immutable"),
    ):
        op.execute(f"""
            CREATE TRIGGER {trigger}
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW
            EXECUTE FUNCTION reject_external_test_result_mutation()
        """)


def downgrade() -> None:
    for table, trigger in (
        ("external_test_result_files", "trg_external_result_files_immutable"),
        ("external_test_result_nonconformity_links", "trg_external_result_nc_links_immutable"),
        ("external_task_delivery_deadline_events", "trg_external_result_deadlines_immutable"),
        ("external_test_result_reviews", "trg_external_result_reviews_immutable"),
        ("external_test_result_submissions", "trg_external_result_submissions_immutable"),
    ):
        op.execute(f"DROP TRIGGER IF EXISTS {trigger} ON {table}")
    op.execute("DROP FUNCTION IF EXISTS reject_external_test_result_mutation()")
