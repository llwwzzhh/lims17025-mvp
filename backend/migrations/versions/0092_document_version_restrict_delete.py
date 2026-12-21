"""Preserve controlled document version history when deleting a document."""
from alembic import op
import sqlalchemy as sa

revision = "0092_document_version_restrict_delete"
down_revision = "0091_audit_actor_restrict_delete"
branch_labels = None
depends_on = None

FK_NAME = "fk_document_versions_document_id_controlled_documents"
NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}


def _replace_document_fk(*, ondelete: str) -> None:
    inspector = sa.inspect(op.get_bind())
    if "document_versions" not in inspector.get_table_names():
        raise RuntimeError("document_versions table is missing; cannot protect version history")

    existing = [
        fk for fk in inspector.get_foreign_keys("document_versions")
        if fk.get("constrained_columns") == ["document_id"]
        and fk.get("referred_table") == "controlled_documents"
    ]
    if len(existing) == 1 and (existing[0].get("options") or {}).get("ondelete", "").upper() == ondelete:
        return
    for fk in existing:
        name = fk.get("name")
        if not name:
            raise RuntimeError("document_versions.document_id foreign key has no discoverable name")
        op.drop_constraint(name, "document_versions", type_="foreignkey")
    op.create_foreign_key(
        FK_NAME, "document_versions", "controlled_documents",
        ["document_id"], ["id"], ondelete=ondelete,
    )


def upgrade() -> None:
    _replace_document_fk(ondelete="RESTRICT")


def downgrade() -> None:
    _replace_document_fk(ondelete="CASCADE")
