"""Uniquely bind each imported observation to one physical source-file row."""
from alembic import op
import sqlalchemy as sa

revision = "0155_opto_import_source_row_unique"
down_revision = "0154_opto_import_batch_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    duplicates = bind.execute(sa.text("""
        SELECT import_batch_id, source_file_row, COUNT(*) AS duplicate_count
        FROM laboratory_optocoupler_test_records
        WHERE import_batch_id IS NOT NULL AND source_file_row IS NOT NULL
        GROUP BY import_batch_id, source_file_row
        HAVING COUNT(*) > 1
        LIMIT 1
    """)).first()
    if duplicates is not None:
        raise RuntimeError(
            "Cannot enforce unique optocoupler import source rows: "
            f"batch {duplicates.import_batch_id}, row {duplicates.source_file_row} "
            f"has {duplicates.duplicate_count} records"
        )

    op.create_index(
        "uq_lab_opto_import_batch_source_row",
        "laboratory_optocoupler_test_records",
        ["import_batch_id", "source_file_row"],
        unique=True,
        postgresql_where=sa.text(
            "import_batch_id IS NOT NULL AND source_file_row IS NOT NULL"
        ),
    )


def downgrade() -> None:
    op.drop_index(
        "uq_lab_opto_import_batch_source_row",
        table_name="laboratory_optocoupler_test_records",
    )
