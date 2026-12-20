"""Make report snapshot immutability trigger compare JSON snapshots safely."""

from alembic import op

revision = "0242_opto_report_json_guard"
down_revision = "0241_lab_opto_stage_backfill"
branch_labels = None
depends_on = None


def _replace_json_row_comparison(old_cast: bool) -> None:
    old_new = "NEW.content::text," if old_cast else "NEW.content,"
    old_old = "OLD.content::text," if old_cast else "OLD.content,"
    new_new = "NEW.content," if old_cast else "NEW.content::text,"
    new_old = "OLD.content," if old_cast else "OLD.content::text,"
    op.execute("""
        DO $migration$
        DECLARE
            function_definition text;
            expected_new text := 'EXPECTED_NEW';
            expected_old text := 'EXPECTED_OLD';
            replacement_new text := 'REPLACEMENT_NEW';
            replacement_old text := 'REPLACEMENT_OLD';
        BEGIN
            SELECT pg_get_functiondef(
                'guard_laboratory_optocoupler_report_snapshot()'::regprocedure
            ) INTO function_definition;
            IF length(function_definition) - length(replace(function_definition, expected_new, ''))
                   <> 2 * length(expected_new)
               OR length(function_definition) - length(replace(function_definition, expected_old, ''))
                   <> 2 * length(expected_old) THEN
                RAISE EXCEPTION 'Unexpected report snapshot guard definition; refusing unsafe JSON comparison rewrite';
            END IF;
            function_definition := replace(function_definition, expected_new, replacement_new);
            function_definition := replace(function_definition, expected_old, replacement_old);
            EXECUTE function_definition;
        END
        $migration$;
    """.replace("EXPECTED_NEW", old_new)
       .replace("EXPECTED_OLD", old_old)
       .replace("REPLACEMENT_NEW", new_new)
       .replace("REPLACEMENT_OLD", new_old))


def upgrade() -> None:
    _replace_json_row_comparison(old_cast=False)


def downgrade() -> None:
    _replace_json_row_comparison(old_cast=True)
