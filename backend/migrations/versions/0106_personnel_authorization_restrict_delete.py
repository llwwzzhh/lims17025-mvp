"""Preserve personnel authorization and issuer references."""
from alembic import op
import sqlalchemy as sa

revision = "0106_personnel_authorization_restrict_delete"
down_revision = "0105_complaint_link_restrict_delete"
branch_labels = None
depends_on = None


def _replace_user_foreign_keys(*, ondelete: str | None) -> None:
    table = "personnel_authorizations"
    inspector = sa.inspect(op.get_bind())
    if table not in inspector.get_table_names():
        raise RuntimeError("personnel_authorizations table is missing")
    existing = [
        fk for fk in inspector.get_foreign_keys(table)
        if fk.get("referred_table") == "users"
        and fk.get("constrained_columns") in (["user_id"], ["authorized_by"])
    ]
    expected_columns = {"user_id", "authorized_by"}
    existing_columns = {fk["constrained_columns"][0] for fk in existing}
    if existing_columns == expected_columns and all(
        (fk.get("options") or {}).get("ondelete") == ondelete for fk in existing
    ):
        return
    for fk in existing:
        if not fk.get("name"):
            raise RuntimeError("personnel authorization foreign key has no discoverable name")
        op.drop_constraint(fk["name"], table, type_="foreignkey")
    op.create_foreign_key(None, table, "users", ["user_id"], ["id"], ondelete=ondelete)
    op.create_foreign_key(None, table, "users", ["authorized_by"], ["id"], ondelete=ondelete)


def upgrade() -> None:
    _replace_user_foreign_keys(ondelete="RESTRICT")


def downgrade() -> None:
    _replace_user_foreign_keys(ondelete=None)
