"""Link reliability studies to the physical sample aliquot they consume."""
from alembic import op
import sqlalchemy as sa

revision = "0109_reliability_study_aliquot"
down_revision = "0108_risk_opportunity_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "laboratory_reliability_studies",
        sa.Column("aliquot_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_laboratory_reliability_studies_aliquot_id_sample_aliquots",
        "laboratory_reliability_studies",
        "sample_aliquots",
        ["aliquot_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_laboratory_reliability_studies_aliquot_id",
        "laboratory_reliability_studies",
        ["aliquot_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_laboratory_reliability_studies_aliquot_id",
        table_name="laboratory_reliability_studies",
    )
    op.drop_constraint(
        "fk_laboratory_reliability_studies_aliquot_id_sample_aliquots",
        "laboratory_reliability_studies",
        type_="foreignkey",
    )
    op.drop_column("laboratory_reliability_studies", "aliquot_id")
