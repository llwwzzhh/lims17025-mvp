"""Merge controlled-document retirement and quality-objective lifecycle branches."""

revision = "0237_merge_document_retirement_quality_objective_lifecycle"
down_revision = (
    "0236_controlled_document_retirement_lifecycle",
    "0236_quality_objective_pause_close",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Both parent migrations are additive and independently reversible.
    pass


def downgrade() -> None:
    # Alembic returns to both parent heads; no data or schema changes here.
    pass
