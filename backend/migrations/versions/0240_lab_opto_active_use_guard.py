"""Permit laboratory measurements only on equipment reserved by the same active task."""

from alembic import op

revision = "0240_lab_opto_active_use"
down_revision = "0239_ic_reliability_calibration_impact_scope"
branch_labels = None
depends_on = None


_OLD = "equipment_row.status <> 'available'"
_NEW = """(equipment_row.status <> 'available' AND NOT (
                    equipment_row.status = 'in_use'
                    AND NEW.task_id IS NOT NULL
                    AND EXISTS (
                        SELECT 1
                          FROM equipment_usage_records usage_record
                         WHERE usage_record.equipment_id = NEW.equipment_id
                           AND usage_record.task_id = NEW.task_id
                           AND usage_record.operator_user_id = NEW.recorded_by
                           AND usage_record.ended_at IS NULL
                    )
               ))"""


def _replace_guard_fragment(function_name: str, old: str, new: str) -> None:
    statement = """
        DO $migration$
        DECLARE
            function_name text := 'guard_lab_opto_test_record_insert';
            function_definition text;
            old_fragment text := $old$OLD_FRAGMENT$old$;
            new_fragment text := $new$NEW_FRAGMENT$new$;
        BEGIN
            SELECT pg_get_functiondef((function_name || '()')::regprocedure)
              INTO function_definition;
            IF position(old_fragment IN function_definition) = 0 THEN
                RAISE EXCEPTION 'Expected laboratory optocoupler equipment guard fragment was not found';
            END IF;
            function_definition := replace(function_definition, old_fragment, new_fragment);
            EXECUTE function_definition;
        END
        $migration$;
    """
    op.execute(statement.replace("OLD_FRAGMENT", old).replace("NEW_FRAGMENT", new).replace("guard_lab_opto_test_record_insert", function_name))


def upgrade() -> None:
    _replace_guard_fragment("guard_lab_opto_test_record_insert", _OLD, _NEW)
    _replace_guard_fragment("guard_task_measurement_link", _OLD, _NEW)


def downgrade() -> None:
    _replace_guard_fragment("guard_task_measurement_link", _NEW, _OLD)\n    _replace_guard_fragment("guard_lab_opto_test_record_insert", _NEW, _OLD)
