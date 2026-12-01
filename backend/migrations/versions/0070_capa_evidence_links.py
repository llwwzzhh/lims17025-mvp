"""Link CAPA actions to immutable nonconformity evidence."""
from alembic import op
import sqlalchemy as sa

revision = "0070_capa_evidence_links"
down_revision = "0069_capa_due_date_extensions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "capa_evidence_links",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("action_id", sa.Integer(), sa.ForeignKey("capa_actions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("evidence_id", sa.Integer(), sa.ForeignKey("nonconformity_evidence.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("link_type", sa.String(length=30), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("linked_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("linked_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("action_id", "evidence_id", name="uq_capa_evidence_action_evidence"),
    )
    op.create_index("ix_capa_evidence_links_action", "capa_evidence_links", ["action_id"])
    op.create_index("ix_capa_evidence_links_evidence", "capa_evidence_links", ["evidence_id"])


def downgrade() -> None:
    op.drop_index("ix_capa_evidence_links_evidence", table_name="capa_evidence_links")
    op.drop_index("ix_capa_evidence_links_action", table_name="capa_evidence_links")
    op.drop_table("capa_evidence_links")
