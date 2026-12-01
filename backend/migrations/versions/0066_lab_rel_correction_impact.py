"""Link reliability observations to nonconformities and track correction impact review."""
from alembic import op
import sqlalchemy as sa

revision = "0066_lab_rel_correction_impact"
down_revision = "0065_lab_rel_notice_redelivery"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "nonconformities",
        sa.Column("laboratory_reliability_observation_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_nonconformities_lab_rel_observation",
        "nonconformities",
        "laboratory_reliability_observations",
        ["laboratory_reliability_observation_id"], ["id"],
    )
    op.create_index(
        "ix_nonconformities_lab_rel_observation_id",
        "nonconformities",
        ["laboratory_reliability_observation_id"],
        unique=True,
    )

    op.add_column(
        "laboratory_reliability_observation_corrections",
        sa.Column("nonconformity_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_lab_rel_correction_nonconformity",
        "laboratory_reliability_observation_corrections",
        "nonconformities",
        ["nonconformity_id"], ["id"],
    )
    op.create_index(
        "ix_laboratory_reliability_observation_corrections_nonconformity_id",
        "laboratory_reliability_observation_corrections",
        ["nonconformity_id"],
    )
    op.add_column(
        "laboratory_reliability_observation_corrections",
        sa.Column("impact_assessment_status", sa.String(40), nullable=False, server_default="awaiting_approval"),
    )
    op.add_column(
        "laboratory_reliability_observation_corrections",
        sa.Column("impact_assessment_decision", sa.String(40), nullable=True),
    )
    op.add_column(
        "laboratory_reliability_observation_corrections",
        sa.Column("impact_assessment_notes", sa.Text(), nullable=True),
    )
    op.add_column(
        "laboratory_reliability_observation_corrections",
        sa.Column("impact_assessment_evidence_reference", sa.String(1000), nullable=True),
    )
    op.add_column(
        "laboratory_reliability_observation_corrections",
        sa.Column("impact_assessed_by", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_lab_rel_correction_impact_assessor",
        "laboratory_reliability_observation_corrections",
        "users",
        ["impact_assessed_by"], ["id"],
    )
    op.add_column(
        "laboratory_reliability_observation_corrections",
        sa.Column("impact_assessed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_laboratory_reliability_observation_corrections_impact_assessment_status",
        "laboratory_reliability_observation_corrections",
        ["impact_assessment_status"],
    )
    # Existing approved corrections predate this impact-review workflow.
    op.execute(sa.text(
        "UPDATE laboratory_reliability_observation_corrections "
        "SET impact_assessment_status = 'not_required' "
        "WHERE status = 'approved' AND field_name = 'notes'"
    ))
    op.execute(sa.text(
        "UPDATE laboratory_reliability_observation_corrections "
        "SET impact_assessment_status = 'pending_assessment' "
        "WHERE status = 'approved' AND field_name <> 'notes'"
    ))


def downgrade() -> None:
    op.drop_index(
        "ix_laboratory_reliability_observation_corrections_impact_assessment_status",
        table_name="laboratory_reliability_observation_corrections",
    )
    op.drop_constraint(
        "fk_lab_rel_correction_impact_assessor",
        "laboratory_reliability_observation_corrections",
        type_="foreignkey",
    )
    op.drop_column("laboratory_reliability_observation_corrections", "impact_assessed_at")
    op.drop_column("laboratory_reliability_observation_corrections", "impact_assessed_by")
    op.drop_column("laboratory_reliability_observation_corrections", "impact_assessment_evidence_reference")
    op.drop_column("laboratory_reliability_observation_corrections", "impact_assessment_notes")
    op.drop_column("laboratory_reliability_observation_corrections", "impact_assessment_decision")
    op.drop_column("laboratory_reliability_observation_corrections", "impact_assessment_status")
    op.drop_index(
        "ix_laboratory_reliability_observation_corrections_nonconformity_id",
        table_name="laboratory_reliability_observation_corrections",
    )
    op.drop_constraint(
        "fk_lab_rel_correction_nonconformity",
        "laboratory_reliability_observation_corrections",
        type_="foreignkey",
    )
    op.drop_column("laboratory_reliability_observation_corrections", "nonconformity_id")
    op.drop_index("ix_nonconformities_lab_rel_observation_id", table_name="nonconformities")
    op.drop_constraint("fk_nonconformities_lab_rel_observation", "nonconformities", type_="foreignkey")
    op.drop_column("nonconformities", "laboratory_reliability_observation_id")
