"""Enforce risk/opportunity register and immutable event history in PostgreSQL."""

from alembic import op
import sqlalchemy as sa

revision = "0231_laboratory_risk_opportunity_database_guard"
down_revision = "0230_quality_management_lifecycle_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_laboratory_risk_opportunity()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE owner_active boolean;
        DECLARE creator_active boolean;
        DECLARE reviewer_active boolean;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'Risk/opportunity records cannot be deleted; preserve controlled reassessment history';
            END IF;

            IF TG_OP = 'INSERT' THEN
                IF NEW.record_type NOT IN ('risk', 'opportunity')
                   OR NEW.status <> 'identified'
                   OR NEW.record_code IS NULL OR NULLIF(BTRIM(NEW.record_code), '') IS NULL
                   OR NULLIF(BTRIM(NEW.process_area), '') IS NULL
                   OR NULLIF(BTRIM(NEW.source), '') IS NULL
                   OR NULLIF(BTRIM(NEW.description), '') IS NULL
                   OR NULLIF(BTRIM(NEW.potential_effect), '') IS NULL
                   OR NULLIF(BTRIM(NEW.existing_controls), '') IS NULL
                   OR NULLIF(BTRIM(NEW.planned_action), '') IS NULL
                   OR NEW.likelihood NOT BETWEEN 1 AND 5
                   OR NEW.impact NOT BETWEEN 1 AND 5
                   OR NEW.owner_id IS NULL OR NEW.owner_id <= 0
                   OR NEW.created_by IS NULL OR NEW.created_by <= 0
                   OR NEW.created_at IS NULL
                   OR NEW.created_at > now()
                   OR NEW.due_at IS NOT NULL AND NEW.due_at <= now()
                   OR NEW.residual_likelihood IS NOT NULL
                   OR NEW.residual_impact IS NOT NULL
                   OR NEW.effectiveness_evidence IS NOT NULL
                   OR NEW.reviewed_by IS NOT NULL
                   OR NEW.reviewed_at IS NOT NULL THEN
                    RAISE EXCEPTION 'New risk/opportunity must be a complete identified record without review results';
                END IF;

                SELECT is_active INTO owner_active FROM users WHERE id = NEW.owner_id FOR KEY SHARE;
                SELECT is_active INTO creator_active FROM users WHERE id = NEW.created_by FOR KEY SHARE;
                IF COALESCE(owner_active, false) = false OR COALESCE(creator_active, false) = false THEN
                    RAISE EXCEPTION 'Risk/opportunity owner and creator must be active users';
                END IF;
                RETURN NEW;
            END IF;

            IF (to_jsonb(OLD) - ARRAY['owner_id', 'status', 'residual_likelihood',
                    'residual_impact', 'effectiveness_evidence', 'reviewed_by', 'reviewed_at'])
               IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY['owner_id', 'status', 'residual_likelihood',
                    'residual_impact', 'effectiveness_evidence', 'reviewed_by', 'reviewed_at']) THEN
                RAISE EXCEPTION 'Risk/opportunity identity, initial assessment and action plan are immutable';
            END IF;

            IF OLD.status IN ('effective', 'accepted') THEN
                RAISE EXCEPTION 'Closed risk/opportunity records cannot be changed';
            END IF;

            IF NEW.owner_id IS DISTINCT FROM OLD.owner_id THEN
                IF NEW.status IS DISTINCT FROM OLD.status
                   OR NEW.residual_likelihood IS DISTINCT FROM OLD.residual_likelihood
                   OR NEW.residual_impact IS DISTINCT FROM OLD.residual_impact
                   OR NEW.effectiveness_evidence IS DISTINCT FROM OLD.effectiveness_evidence
                   OR NEW.reviewed_by IS DISTINCT FROM OLD.reviewed_by
                   OR NEW.reviewed_at IS DISTINCT FROM OLD.reviewed_at
                   OR NEW.owner_id IS NULL OR NEW.owner_id <= 0 THEN
                    RAISE EXCEPTION 'Owner reassignment must be an isolated, traceable change';
                END IF;
                SELECT is_active INTO owner_active FROM users WHERE id = NEW.owner_id FOR KEY SHARE;
                IF COALESCE(owner_active, false) = false THEN
                    RAISE EXCEPTION 'Risk/opportunity new owner must be active';
                END IF;
                RETURN NEW;
            END IF;

            IF NEW.status IS DISTINCT FROM OLD.status
               OR NEW.residual_likelihood IS DISTINCT FROM OLD.residual_likelihood
               OR NEW.residual_impact IS DISTINCT FROM OLD.residual_impact
               OR NEW.effectiveness_evidence IS DISTINCT FROM OLD.effectiveness_evidence
               OR NEW.reviewed_by IS DISTINCT FROM OLD.reviewed_by
               OR NEW.reviewed_at IS DISTINCT FROM OLD.reviewed_at THEN
                IF NOT (
                    (OLD.status = 'identified' AND NEW.status = 'in_progress')
                    OR (OLD.status = 'in_progress' AND NEW.status IN ('in_progress', 'effective', 'ineffective', 'accepted'))
                    OR (OLD.status = 'ineffective' AND NEW.status = 'in_progress')
                ) THEN
                    RAISE EXCEPTION 'Invalid risk/opportunity lifecycle transition';
                END IF;
                IF NEW.status = 'accepted' AND NEW.record_type <> 'opportunity' THEN
                    RAISE EXCEPTION 'Only opportunities may be accepted';
                END IF;
                IF NEW.residual_likelihood NOT BETWEEN 1 AND 5
                   OR NEW.residual_impact NOT BETWEEN 1 AND 5
                   OR NULLIF(BTRIM(NEW.effectiveness_evidence), '') IS NULL
                   OR length(BTRIM(NEW.effectiveness_evidence)) < 10
                   OR NEW.reviewed_by IS NULL OR NEW.reviewed_by <= 0
                   OR NEW.reviewed_by IN (NEW.created_by, NEW.owner_id)
                   OR NEW.reviewed_at IS NULL OR NEW.reviewed_at > now() THEN
                    RAISE EXCEPTION 'Risk/opportunity review requires bounded residual scores, evidence and independent review provenance';
                END IF;
                SELECT is_active INTO reviewer_active FROM users WHERE id = NEW.reviewed_by FOR KEY SHARE;
                IF COALESCE(reviewer_active, false) = false THEN
                    RAISE EXCEPTION 'Risk/opportunity reviewer must be active';
                END IF;
                IF NEW.status = 'effective'
                   AND NEW.residual_likelihood * NEW.residual_impact > NEW.likelihood * NEW.impact THEN
                    RAISE EXCEPTION 'Effective action cannot increase residual risk';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'Risk/opportunity update must be an isolated owner reassignment or documented review';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_laboratory_risk_opportunity_guard
        BEFORE INSERT OR UPDATE OR DELETE ON laboratory_risk_opportunities
        FOR EACH ROW EXECUTE FUNCTION guard_laboratory_risk_opportunity()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_laboratory_risk_opportunity_event()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        DECLARE parent_row record;
        DECLARE actor_active boolean;
        DECLARE from_owner bigint;
        DECLARE to_owner bigint;
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                RAISE EXCEPTION 'Risk/opportunity event history is append-only';
            END IF;

            IF NEW.risk_opportunity_id IS NULL OR NEW.risk_opportunity_id <= 0
               OR NEW.actor_id IS NULL OR NEW.actor_id <= 0
               OR NEW.created_at IS NULL OR NEW.created_at > now()
               OR NEW.details IS NULL OR jsonb_typeof(NEW.details::jsonb) <> 'object'
               OR NEW.event_type NOT IN ('created', 'reviewed', 'owner_reassigned') THEN
                RAISE EXCEPTION 'Risk/opportunity event requires valid identity, type, details and timestamp';
            END IF;

            SELECT * INTO parent_row
              FROM laboratory_risk_opportunities
             WHERE id = NEW.risk_opportunity_id
             FOR KEY SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Risk/opportunity event must reference an existing record';
            END IF;

            SELECT is_active INTO actor_active FROM users WHERE id = NEW.actor_id FOR KEY SHARE;
            IF COALESCE(actor_active, false) = false THEN
                RAISE EXCEPTION 'Risk/opportunity event actor must be active';
            END IF;

            IF NEW.event_type = 'created' THEN
                IF NEW.actor_id <> parent_row.created_by
                   OR NEW.details->>'record_code' IS DISTINCT FROM parent_row.record_code
                   OR NEW.details->>'record_type' IS DISTINCT FROM parent_row.record_type
                   OR (NEW.details->>'initial_score')::numeric IS DISTINCT FROM (parent_row.likelihood * parent_row.impact)::numeric
                   OR parent_row.status <> 'identified' THEN
                    RAISE EXCEPTION 'Risk/opportunity creation event must exactly match its original record';
                END IF;
            ELSIF NEW.event_type = 'owner_reassigned' THEN
                IF jsonb_typeof(NEW.details::jsonb->'from_owner_id') <> 'number'
                   OR jsonb_typeof(NEW.details::jsonb->'to_owner_id') <> 'number' THEN
                    RAISE EXCEPTION 'Risk/opportunity reassignment event requires numeric owner identifiers';
                END IF;
                from_owner := (NEW.details->>'from_owner_id')::bigint;
                to_owner := (NEW.details->>'to_owner_id')::bigint;
                IF from_owner <= 0 OR to_owner <= 0 OR from_owner = to_owner
                   OR to_owner <> parent_row.owner_id THEN
                    RAISE EXCEPTION 'Risk/opportunity reassignment event must match the current owner';
                END IF;
            ELSE
                IF NEW.actor_id <> parent_row.reviewed_by
                   OR NEW.details->>'to_status' IS DISTINCT FROM parent_row.status
                   OR (NEW.details->>'residual_likelihood')::integer IS DISTINCT FROM parent_row.residual_likelihood
                   OR (NEW.details->>'residual_impact')::integer IS DISTINCT FROM parent_row.residual_impact
                   OR NEW.details->>'effectiveness_evidence' IS DISTINCT FROM parent_row.effectiveness_evidence
                   OR NEW.details->>'from_status' NOT IN ('identified', 'in_progress', 'ineffective') THEN
                    RAISE EXCEPTION 'Risk/opportunity review event must exactly match the reviewed record';
                END IF;
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_laboratory_risk_opportunity_event_guard
        BEFORE INSERT OR UPDATE OR DELETE ON laboratory_risk_opportunity_events
        FOR EACH ROW EXECUTE FUNCTION guard_laboratory_risk_opportunity_event()
    """)
    has_duplicate_created_events = op.get_bind().execute(sa.text("""
        SELECT EXISTS (
            SELECT 1
              FROM laboratory_risk_opportunity_events
             WHERE event_type = 'created'
             GROUP BY risk_opportunity_id
            HAVING count(*) > 1
        )
    """)).scalar()
    if has_duplicate_created_events:
        raise RuntimeError(
            "Duplicate historical risk/opportunity creation events must be reconciled before adding the unique guard"
        )
    op.execute("""
        CREATE UNIQUE INDEX uq_laboratory_risk_opportunity_created_event
        ON laboratory_risk_opportunity_events (risk_opportunity_id)
        WHERE event_type = 'created'
    """)

    # Deferred verification closes the gap between a parent update and the
    # corresponding append-only event inserted later in the same transaction.
    op.execute("""
        CREATE OR REPLACE FUNCTION require_laboratory_risk_opportunity_event()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NOT EXISTS (
                    SELECT 1 FROM laboratory_risk_opportunity_events e
                     WHERE e.risk_opportunity_id = NEW.id
                       AND e.event_type = 'created'
                       AND e.actor_id = NEW.created_by
                       AND e.details->>'record_code' = NEW.record_code
                       AND e.details->>'record_type' = NEW.record_type
                       AND (e.details->>'initial_score')::numeric = (NEW.likelihood * NEW.impact)::numeric
                ) THEN
                    RAISE EXCEPTION 'Risk/opportunity creation requires its immutable creation event';
                END IF;
            ELSIF NEW.owner_id IS DISTINCT FROM OLD.owner_id THEN
                IF NOT EXISTS (
                    SELECT 1 FROM laboratory_risk_opportunity_events e
                     WHERE e.risk_opportunity_id = NEW.id
                       AND e.event_type = 'owner_reassigned'
                       AND (e.details->>'from_owner_id')::bigint = OLD.owner_id
                       AND (e.details->>'to_owner_id')::bigint = NEW.owner_id
                ) THEN
                    RAISE EXCEPTION 'Risk/opportunity owner reassignment requires its immutable event';
                END IF;
            ELSE
                IF NOT EXISTS (
                    SELECT 1 FROM laboratory_risk_opportunity_events e
                     WHERE e.risk_opportunity_id = NEW.id
                       AND e.event_type = 'reviewed'
                       AND e.details->>'from_status' = OLD.status
                       AND e.details->>'to_status' = NEW.status
                       AND (e.details->>'residual_likelihood')::integer = NEW.residual_likelihood
                       AND (e.details->>'residual_impact')::integer = NEW.residual_impact
                       AND e.details->>'effectiveness_evidence' = NEW.effectiveness_evidence
                       AND e.actor_id = NEW.reviewed_by
                ) THEN
                    RAISE EXCEPTION 'Risk/opportunity review requires its immutable event';
                END IF;
            END IF;
            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_laboratory_risk_opportunity_event_required
        AFTER INSERT OR UPDATE ON laboratory_risk_opportunities
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION require_laboratory_risk_opportunity_event()
    """)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_laboratory_risk_opportunity_event_required ON laboratory_risk_opportunities")
    op.execute("DROP FUNCTION IF EXISTS require_laboratory_risk_opportunity_event()")
    op.execute("DROP INDEX IF EXISTS uq_laboratory_risk_opportunity_created_event")
    op.execute("DROP TRIGGER IF EXISTS trg_laboratory_risk_opportunity_event_guard ON laboratory_risk_opportunity_events")
    op.execute("DROP FUNCTION IF EXISTS guard_laboratory_risk_opportunity_event()")
    op.execute("DROP TRIGGER IF EXISTS trg_laboratory_risk_opportunity_guard ON laboratory_risk_opportunities")
    op.execute("DROP FUNCTION IF EXISTS guard_laboratory_risk_opportunity()")
