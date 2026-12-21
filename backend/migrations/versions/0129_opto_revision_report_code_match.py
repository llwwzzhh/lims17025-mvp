"""Require a report revision to reference a predecessor with the same report code."""
from alembic import op
import sqlalchemy as sa

revision = "0129_opto_revision_report_code_match"
down_revision = "0128_opto_notice_delivery_report_match"
branch_labels = None
depends_on = None

_TABLE = "laboratory_optocoupler_reports"
_UNIQUE = "uq_lab_opto_report_id_code"
_FOREIGN_KEY = "fk_lab_opto_report_predecessor_code"


def _assert_existing_revision_links_match() -> None:
    bind = op.get_bind()
    if _TABLE not in sa.inspect(bind).get_table_names():
        raise RuntimeError(f"{_TABLE} table is missing")
    mismatch = bind.execute(sa.text(
        f"SELECT revision.id FROM {_TABLE} AS revision "
        f"JOIN {_TABLE} AS predecessor ON predecessor.id = revision.supersedes_report_id "
        "WHERE revision.report_code != predecessor.report_code LIMIT 1"
    )).first()
    if mismatch:
        raise RuntimeError(
            f"Report revision {mismatch[0]} references a predecessor with a different report code; "
            "repair the lineage before applying this migration"
        )


def upgrade() -> None:
    _assert_existing_revision_links_match()
    inspector = sa.inspect(op.get_bind())
    uniques = inspector.get_unique_constraints(_TABLE)
    if not any(item.get("column_names") == ["id", "report_code"] for item in uniques):
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.create_unique_constraint(_UNIQUE, ["id", "report_code"])

    foreign_keys = sa.inspect(op.get_bind()).get_foreign_keys(_TABLE)
    if not any(item.get("name") == _FOREIGN_KEY for item in foreign_keys):
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.create_foreign_key(
                _FOREIGN_KEY, _TABLE, ["supersedes_report_id", "report_code"],
                ["id", "report_code"], ondelete="RESTRICT",
            )


def downgrade() -> None:
    foreign_keys = sa.inspect(op.get_bind()).get_foreign_keys(_TABLE)
    if any(item.get("name") == _FOREIGN_KEY for item in foreign_keys):
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.drop_constraint(_FOREIGN_KEY, type_="foreignkey")

    uniques = sa.inspect(op.get_bind()).get_unique_constraints(_TABLE)
    if any(item.get("name") == _UNIQUE for item in uniques):
        with op.batch_alter_table(_TABLE) as batch_op:
            batch_op.drop_constraint(_UNIQUE, type_="unique")
