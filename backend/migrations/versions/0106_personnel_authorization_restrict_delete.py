"""Preserve personnel authorization and issuer references."""
from alembic import op
import sqlalchemy as sa

revision = "0106_personnel_authorization_restrict_delete"
down_revision = "0105_complaint_link_restrict_delete"
branch_labels = None
depends_on = None

NAMING_CONVENTION = {"fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s"}


def _replace_user_foreign_keys(*, ondelete: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if "personnel_authorizations" not in inspector.get_table_names():
        raise RuntimeError("personnel_authorizations table is missing")
    existing = [
        fk for fk in inspector.get_foreign_keys("personnel_authorizations")
        if fk.get("referred_table") == "users"
        and fk.get("constrained_columns") in (["user_id"], ["authorized_by"])
    ]
    with op.batch_alter_table(
        "personnel_authorizations",
        recreate="always",
        naming_convention=NAMING_CONVENTION,
    ) as batch:
        for fk in existing:
            if fk.get("name"):
                batch.drop_constraint(fk["name"], type_="foreignkey")
        batch.create_foreign_key(
            "fk_personnel_authorizations_user_id_users",
            "users", ["user_id"], ["id"], ondelete=ondelete,
        )
        batch.create_foreign_key(
            "fk_personnel_authorizations_authorized_by_users",
            "users", ["authorized_by"], ["id"], ondelete=ondelete,
        )


def upgrade() -> None:
    _replace_user_foreign_keys(ondelete="RESTRICT")


def downgrade() -> None:
    _replace_user_foreign_keys(ondelete=None)
