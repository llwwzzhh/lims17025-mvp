"""Bind customer notices to the exact reports on their delivery records."""
from alembic import op
import sqlalchemy as sa

revision = "0128_opto_notice_delivery_report_match"
down_revision = "0127_opto_delivery_artifact_report_match"
branch_labels = None
depends_on = None

_TABLE = "laboratory_optocoupler_report_notices"
_PARENT = "laboratory_optocoupler_report_deliveries"
_FOREIGN_KEYS = (
    ("fk_lab_opto_notice_original_delivery_report", ["original_delivery_id", "original_report_id"]),
    ("fk_lab_opto_notice_replacement_delivery_report", ["replacement_delivery_id", "replacement_report_id"]),
)
_CHECK = "ck_lab_opto_notice_replacement_pair"
_CHECK_SQL = (
    "(notice_type = 'recalled' AND replacement_report_id IS NULL AND replacement_delivery_id IS NULL) "
    "OR (notice_type = 'superseded' AND replacement_report_id IS NOT NULL AND replacement_delivery_id IS NOT NULL)"
)


def _assert_existing_notice_links_are_consistent() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    for table in (_TABLE, _PARENT):
        if table not in tables:
            raise RuntimeError(f"{table} table is missing")

    for delivery_column, report_column, label in (
        ("original_delivery_id", "original_report_id", "original"),
        ("replacement_delivery_id", "replacement_report_id", "replacement"),
    ):
        mismatch = bind.execute(sa.text(
            f"SELECT notice.id FROM {_TABLE} AS notice "
            f"JOIN {_PARENT} AS delivery ON delivery.id = notice.{delivery_column} "
            f"WHERE notice.{report_column} IS NOT NULL "
            f"AND delivery.report_id != notice.{report_column} LIMIT 1"
        )).first()
        if mismatch:
            raise RuntimeError(
                f"Notice {mismatch[0]} has a {label} delivery/report mismatch; "
                "repair the data before applying this migration"
            )

    invalid_pair = bind.execute(sa.text(
        f"SELECT id FROM {_TABLE} WHERE NOT ({_CHECK_SQL}) LIMIT 1"
    )).first()
    if invalid_pair:
        raise RuntimeError(
            f"Notice {invalid_pair[0]} has an invalid replacement reference pair or notice type; "
            "repair the data before applying this migration"
        )


def upgrade() -> None:
    _assert_existing_notice_links_are_consistent()
    parent_unique = sa.inspect(op.get_bind()).get_unique_constraints(_PARENT)
    if not any(item.get("column_names") == ["id", "report_id"] for item in parent_unique):
        raise RuntimeError("The delivery (id, report_id) unique constraint from migration 0127 is missing")

    existing_checks = {item.get("name") for item in sa.inspect(op.get_bind()).get_check_constraints(_TABLE)}
    if _CHECK not in existing_checks:
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.create_check_constraint(_CHECK, _CHECK_SQL)

    for name, columns in _FOREIGN_KEYS:
        foreign_keys = sa.inspect(op.get_bind()).get_foreign_keys(_TABLE)
        if any(item.get("name") == name for item in foreign_keys):
            continue
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.create_foreign_key(
                name, _PARENT, columns, ["id", "report_id"], ondelete="RESTRICT"
            )


def downgrade() -> None:
    for name, _columns in reversed(_FOREIGN_KEYS):
        foreign_keys = sa.inspect(op.get_bind()).get_foreign_keys(_TABLE)
        if any(item.get("name") == name for item in foreign_keys):
            with op.batch_alter_table(_TABLE) as batch_op:
                batch_op.drop_constraint(name, type_="foreignkey")

    existing_checks = {item.get("name") for item in sa.inspect(op.get_bind()).get_check_constraints(_TABLE)}
    if _CHECK in existing_checks:
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.drop_constraint(_CHECK, type_="check")
