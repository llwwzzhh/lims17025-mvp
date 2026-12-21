"""Create controlled independent-laboratory technical scope register."""
from alembic import op
import sqlalchemy as sa

revision = "0028_laboratory_technical_scope"
down_revision = "0027_sample_custody"
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table(
        "laboratory_technical_scopes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scope_code", sa.String(80), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("product_family", sa.String(120), nullable=False),
        sa.Column("test_stage", sa.String(60), nullable=False),
        sa.Column("test_item", sa.String(160), nullable=False),
        sa.Column("parameter_code", sa.String(80), nullable=False),
        sa.Column("method_document_id", sa.Integer(), sa.ForeignKey("controlled_documents.id"), nullable=False),
        sa.Column("method_version", sa.String(40), nullable=False),
        sa.Column("range_min", sa.Float(), nullable=True),
        sa.Column("range_max", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(40), nullable=False),
        sa.Column("facility", sa.String(200), nullable=False),
        sa.Column("measurement_uncertainty", sa.Text(), nullable=True),
        sa.Column("decision_rule", sa.Text(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False, server_default="draft"),
        sa.Column("change_reason", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("scope_code", "revision", name="uq_laboratory_scope_code_revision"),
    )
    for col in ("scope_code", "product_family", "test_stage", "parameter_code", "status"):
        op.create_index(f"ix_laboratory_technical_scopes_{col}", "laboratory_technical_scopes", [col])

def downgrade() -> None:
    for col in ("status", "parameter_code", "test_stage", "product_family", "scope_code"):
        op.drop_index(f"ix_laboratory_technical_scopes_{col}", table_name="laboratory_technical_scopes")
    op.drop_table("laboratory_technical_scopes")
