"""Add versioned laboratory test-system export mapping templates."""
from alembic import op
import sqlalchemy as sa

revision = "0055_opto_import_templates"
down_revision = "0054_opto_import_headers"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_optocoupler_import_templates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("template_code", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("source_system", sa.String(length=120), nullable=False),
        sa.Column("file_format", sa.String(length=10), nullable=False, server_default="any"),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("column_mapping", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("activated_by", sa.Integer(), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("activated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("template_code", "version", name="uq_laboratory_opto_import_template_version"),
    )
    op.create_index("ix_laboratory_optocoupler_import_templates_template_code", "laboratory_optocoupler_import_templates", ["template_code"])
    op.create_index("ix_laboratory_optocoupler_import_templates_status", "laboratory_optocoupler_import_templates", ["status"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_optocoupler_import_templates_status", table_name="laboratory_optocoupler_import_templates")
    op.drop_index("ix_laboratory_optocoupler_import_templates_template_code", table_name="laboratory_optocoupler_import_templates")
    op.drop_table("laboratory_optocoupler_import_templates")
