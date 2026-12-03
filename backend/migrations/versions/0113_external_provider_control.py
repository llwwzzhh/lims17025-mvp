"""Add controlled external-provider register and evaluation history."""
from alembic import op
import sqlalchemy as sa

revision = "0113_external_provider_control"
down_revision = "0112_sample_disposition_rejection"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "laboratory_external_providers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider_code", sa.String(length=80), nullable=False),
        sa.Column("provider_name", sa.String(length=200), nullable=False),
        sa.Column("service_category", sa.String(length=80), nullable=False),
        sa.Column("supplied_scope", sa.Text(), nullable=False),
        sa.Column("risk_level", sa.String(length=20), nullable=False, server_default="medium"),
        sa.Column("evaluation_criteria", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="pending"),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("approved_at", sa.DateTime(timezone=True)),
        sa.Column("suspended_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("suspended_at", sa.DateTime(timezone=True)),
        sa.Column("suspension_reason", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_laboratory_external_providers_provider_code", "laboratory_external_providers", ["provider_code"], unique=True)
    op.create_index("ix_laboratory_external_providers_provider_name", "laboratory_external_providers", ["provider_name"])
    op.create_index("ix_laboratory_external_providers_service_category", "laboratory_external_providers", ["service_category"])
    op.create_index("ix_laboratory_external_providers_status", "laboratory_external_providers", ["status"])
    op.create_table(
        "laboratory_external_provider_evaluations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("provider_id", sa.Integer(), sa.ForeignKey("laboratory_external_providers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("result", sa.String(length=30), nullable=False),
        sa.Column("evaluation_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_review_date", sa.Date()),
        sa.Column("criteria_summary", sa.Text(), nullable=False),
        sa.Column("evidence_reference", sa.String(length=500)),
        sa.Column("evaluated_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_laboratory_external_provider_evaluations_provider_id", "laboratory_external_provider_evaluations", ["provider_id"])
    op.create_index("ix_laboratory_external_provider_evaluations_result", "laboratory_external_provider_evaluations", ["result"])


def downgrade() -> None:
    op.drop_index("ix_laboratory_external_provider_evaluations_result", table_name="laboratory_external_provider_evaluations")
    op.drop_index("ix_laboratory_external_provider_evaluations_provider_id", table_name="laboratory_external_provider_evaluations")
    op.drop_table("laboratory_external_provider_evaluations")
    op.drop_index("ix_laboratory_external_providers_status", table_name="laboratory_external_providers")
    op.drop_index("ix_laboratory_external_providers_service_category", table_name="laboratory_external_providers")
    op.drop_index("ix_laboratory_external_providers_provider_name", table_name="laboratory_external_providers")
    op.drop_index("ix_laboratory_external_providers_provider_code", table_name="laboratory_external_providers")
    op.drop_table("laboratory_external_providers")
