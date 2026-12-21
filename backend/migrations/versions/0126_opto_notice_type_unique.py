"""Allow one recall and one supersession notice for each customer delivery."""
from alembic import op
import sqlalchemy as sa

revision = "0126_opto_notice_type_unique"
down_revision = "0125_opto_report_actor_restrict"
branch_labels = None
depends_on = None

_TABLE = "laboratory_optocoupler_report_notices"
_OLD_NAME = "uq_lab_opto_notice_original_delivery"
_NEW_NAME = "uq_lab_opto_notice_delivery_type"


def _replace_notice_unique(*, upgrade: bool) -> None:
    inspector = sa.inspect(op.get_bind())
    if _TABLE not in inspector.get_table_names():
        raise RuntimeError(f"{_TABLE} table is missing")

    unique_constraints = inspector.get_unique_constraints(_TABLE)
    target_columns = ["original_delivery_id", "notice_type"] if upgrade else ["original_delivery_id"]
    target_name = _NEW_NAME if upgrade else _OLD_NAME
    old_columns = ["original_delivery_id"] if upgrade else ["original_delivery_id", "notice_type"]
    old_name = _OLD_NAME if upgrade else _NEW_NAME

    if any(item.get("column_names") == target_columns for item in unique_constraints):
        return

    existing_old = next(
        (item for item in unique_constraints if item.get("column_names") == old_columns),
        None,
    )
    if existing_old is None:
        raise RuntimeError(
            f"Expected notice uniqueness constraint on {old_columns} was not found"
        )
    constraint_name = existing_old.get("name") or old_name

    with op.batch_alter_table(_TABLE) as batch_op:
        batch_op.drop_constraint(constraint_name, type_="unique")
        batch_op.create_unique_constraint(target_name, target_columns)


def upgrade() -> None:
    _replace_notice_unique(upgrade=True)


def downgrade() -> None:
    _replace_notice_unique(upgrade=False)
