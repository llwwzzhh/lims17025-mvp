"""Add laboratory-wide risk and opportunity register."""
from alembic import op
import sqlalchemy as sa

revision = "0075_laboratory_risk_opportunities"
down_revision = "0074_quality_objectives"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "laboratory_risk_opportunities",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("record_code", sa.String(80), nullable=False, unique=True),
        sa.Column("record_type", sa.String(20), nullable=False),
        sa.Column("process_area", sa.String(100), nullable=False),
        sa.Column("source", sa.String(240), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("potential_effect", sa.Text(), nullable=False),
        sa.Column("likelihood", sa.Integer(), nullable=False),
        sa.Column("impact", sa.Integer(), nullable=False),
        sa.Column("existing_controls", sa.Text(), nullable=False),
        sa.Column("planned_action", sa.Text(), nullable=False),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True)),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("residual_likelihood", sa.Integer()),
        sa.Column("residual_impact", sa.Integer()),
        sa.Column("effectiveness_evidence", sa.Text()),
        sa.Column("created_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="RESTRICT")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_laboratory_risk_opportunities_record_code", "laboratory_risk_opportunities", ["record_code"])
    op.create_index("ix_laboratory_risk_opportunities_record_type", "laboratory_risk_opportunities", ["record_type"])
    op.create_index("ix_laboratory_risk_opportunities_process_area", "laboratory_risk_opportunities", ["process_area"])
    op.create_index("ix_laboratory_risk_opportunities_status", "laboratory_risk_opportunities", ["status"])

def downgrade():
    op.drop_index("ix_laboratory_risk_opportunities_status", table_name="laboratory_risk_opportunities")
    op.drop_index("ix_laboratory_risk_opportunities_process_area", table_name="laboratory_risk_opportunities")
    op.drop_index("ix_laboratory_risk_opportunities_record_type", table_name="laboratory_risk_opportunities")
    op.drop_index("ix_laboratory_risk_opportunities_record_code", table_name="laboratory_risk_opportunities")
    op.drop_table("laboratory_risk_opportunities")
