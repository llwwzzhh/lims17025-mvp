"""Add configurable laboratory report templates and numbering."""
from alembic import op
import sqlalchemy as sa

revision = "0246_laboratory_report_settings"
down_revision = "0245_opto_report_scope_reassessment_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_report_settings",
        sa.Column("id", sa.SmallInteger(), primary_key=True),
        sa.Column("laboratory_name", sa.String(length=240), nullable=False, server_default=""),
        sa.Column("laboratory_address", sa.Text(), nullable=False, server_default=""),
        sa.Column("contact_phone", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("contact_email", sa.String(length=254), nullable=False, server_default=""),
        sa.Column("report_code_prefix", sa.String(length=24), nullable=False, server_default="LIMS"),
        sa.Column("report_code_pattern", sa.String(length=120), nullable=False, server_default="{prefix}-{YYYY}-{sequence:04d}"),
        sa.Column("header_text", sa.String(length=500), nullable=False, server_default=""),
        sa.Column("footer_text", sa.String(length=1000), nullable=False, server_default=""),
        sa.Column("signer_name", sa.String(length=160), nullable=False, server_default=""),
        sa.Column("signer_title", sa.String(length=160), nullable=False, server_default=""),
        sa.Column("signer_contact", sa.String(length=254), nullable=False, server_default=""),
        sa.Column("accreditation_mark_placeholder_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("id = 1", name="ck_laboratory_report_settings_singleton"),
    )
    op.create_table(
        "laboratory_report_code_counters",
        sa.Column("id", sa.SmallInteger(), primary_key=True),
        sa.Column("next_sequence", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("id = 1", name="ck_laboratory_report_code_counter_singleton"),
        sa.CheckConstraint("next_sequence > 0", name="ck_laboratory_report_code_counter_positive"),
    )
    op.execute("INSERT INTO laboratory_report_settings (id) VALUES (1)")
    op.execute("INSERT INTO laboratory_report_code_counters (id, next_sequence) VALUES (1, 1)")


def downgrade() -> None:
    op.drop_table("laboratory_report_code_counters")
    op.drop_table("laboratory_report_settings")
