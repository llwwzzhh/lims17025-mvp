"""Prevent a laboratory retest from reusing its original result record."""
from alembic import op
import sqlalchemy as sa

revision = "0131_opto_retest_not_self"
down_revision = "0130_opto_report_delivery_no_self_links"
branch_labels = None
depends_on = None

_TABLE = "laboratory_optocoupler_retests"
_NAME = "ck_lab_opto_retest_not_self"
_EXPRESSION = "original_test_record_id != retest_test_record_id"


def upgrade() -> None:
    bind = op.get_bind()
    if _TABLE not in set(sa.inspect(bind).get_table_names()):
        raise RuntimeError(f"{_TABLE} table is missing")
    mismatch = bind.execute(sa.text(
        f"SELECT id FROM {_TABLE} "
        "WHERE original_test_record_id = retest_test_record_id LIMIT 1"
    )).first()
    if mismatch:
        raise RuntimeError(
            f"Retest row {mismatch[0]} uses the same source and retest record; "
            "repair the historical relationship before applying this migration"
        )
    existing = {
        item.get("name") for item in sa.inspect(bind).get_check_constraints(_TABLE)
    }
    if _NAME not in existing:
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.create_check_constraint(_NAME, _EXPRESSION)


def downgrade() -> None:
    existing = {
        item.get("name")
        for item in sa.inspect(op.get_bind()).get_check_constraints(_TABLE)
    }
    if _NAME in existing:
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.drop_constraint(_NAME, type_="check")
