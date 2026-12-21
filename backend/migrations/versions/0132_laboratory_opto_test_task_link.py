"""Link independent laboratory optocoupler observations to controlled test tasks."""
from alembic import op
import sqlalchemy as sa

revision = "0132_laboratory_opto_test_task_link"
down_revision = "0131_opto_retest_not_self"
branch_labels = None
depends_on = None

_TABLE = "laboratory_optocoupler_test_records"
_COLUMN = "task_id"
_FK = "fk_lab_opto_test_record_task"
_INDEX = "ix_laboratory_optocoupler_test_records_task_id"


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if _TABLE not in tables or "test_tasks" not in tables:
        raise RuntimeError("Laboratory test records and test tasks must exist before linking them")
    columns = {item["name"] for item in sa.inspect(bind).get_columns(_TABLE)}
    if _COLUMN not in columns:
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.add_column(sa.Column(_COLUMN, sa.Integer(), nullable=True))
            batch_op.create_foreign_key(_FK, "test_tasks", ["task_id"], ["id"], ondelete="RESTRICT")
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes(_TABLE)}
    if _INDEX not in indexes:
        op.create_index(_INDEX, _TABLE, [_COLUMN], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    if _TABLE not in set(sa.inspect(bind).get_table_names()):
        return
    indexes = {item["name"] for item in sa.inspect(bind).get_indexes(_TABLE)}
    if _INDEX in indexes:
        op.drop_index(_INDEX, table_name=_TABLE)
    columns = {item["name"] for item in sa.inspect(bind).get_columns(_TABLE)}
    if _COLUMN in columns:
        foreign_keys = {item.get("name") for item in sa.inspect(bind).get_foreign_keys(_TABLE)}
        with op.batch_alter_table(_TABLE) as batch_op:
            if _FK in foreign_keys:
                batch_op.drop_constraint(_FK, type_="foreignkey")
            batch_op.drop_column(_COLUMN)
