"""Use wall-clock time for append-only NC event timestamp validation."""

from alembic import op

revision = "0243_nc_event_clock_timestamp"
down_revision = "0242_opto_report_json_guard"
branch_labels = None
depends_on = None


def _replace_timestamp_check(old: str, new: str) -> None:
    op.execute("""
        DO $migration$
        DECLARE
            function_definition text;
            old_fragment text := 'OLD_FRAGMENT';
            new_fragment text := 'NEW_FRAGMENT';
        BEGIN
            SELECT pg_get_functiondef(
                'guard_nonconformity_event_append_only()'::regprocedure
            ) INTO function_definition;
            IF position(old_fragment IN function_definition) = 0 THEN
                RAISE EXCEPTION 'Expected NC event timestamp guard fragment was not found';
            END IF;
            function_definition := replace(function_definition, old_fragment, new_fragment);
            EXECUTE function_definition;
        END
        $migration$;
    """.replace("OLD_FRAGMENT", old).replace("NEW_FRAGMENT", new))


def upgrade() -> None:
    _replace_timestamp_check("NEW.created_at > now()", "NEW.created_at > clock_timestamp()")


def downgrade() -> None:
    _replace_timestamp_check("NEW.created_at > clock_timestamp()", "NEW.created_at > now()")
