"""Use wall-clock timestamps in CAPA database lifecycle guards."""

from alembic import op

revision = "0244_capa_clock_timestamp_guards"
down_revision = "0243_nc_event_clock_timestamp"
branch_labels = None
depends_on = None


def _replace_clock_function_timestamps(old: str, new: str) -> None:
    statement = """
        DO $migration$
        DECLARE
            function_name text;
            function_definition text;
            old_fragment text := 'OLD_FRAGMENT';
            new_fragment text := 'NEW_FRAGMENT';
        BEGIN
            FOREACH function_name IN ARRAY ARRAY[
                'guard_capa_action_lifecycle',
                'guard_capa_evidence_link',
                'guard_capa_extension_lifecycle'
            ] LOOP
                SELECT pg_get_functiondef((function_name || '()')::regprocedure)
                  INTO function_definition;
                IF position(old_fragment IN function_definition) = 0 THEN
                    RAISE EXCEPTION 'Expected CAPA lifecycle timestamp fragment missing from %', function_name;
                END IF;
                function_definition := replace(function_definition, old_fragment, new_fragment);
                EXECUTE function_definition;
            END LOOP;
        END
        $migration$;
    """
    op.execute(statement.replace("OLD_FRAGMENT", old).replace("NEW_FRAGMENT", new))


def upgrade() -> None:
    _replace_clock_function_timestamps("now()", "clock_timestamp()")


def downgrade() -> None:
    _replace_clock_function_timestamps("clock_timestamp()", "now()")
