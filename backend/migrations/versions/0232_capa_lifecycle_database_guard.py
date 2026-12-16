"""Enforce CAPA lifecycle, evidence links and extension history in PostgreSQL."""

from alembic import op
import sqlalchemy as sa

revision = "0232_capa_lifecycle_database_guard"
down_revision = "0231_laboratory_risk_opportunity_database_guard"
branch_labels = None
depends_on = None


def upgrade() -> None:
    has_duplicate_pending = op.get_bind().execute(sa.text("""
        SELECT EXISTS (
            SELECT 1 FROM capa_due_date_extensions
             WHERE status = 'pending'
             GROUP BY action_id
            HAVING count(*) > 1
        )
    """)).scalar()
    if has_duplicate_pending:
        raise RuntimeError(
            "Duplicate pending CAPA due-date extension requests must be reconciled before adding the unique guard"
        )
    op.execute("""
        CREATE UNIQUE INDEX uq_capa_due_date_extension_one_pending
        ON capa_due_date_extensions (action_id)
        WHERE status = 'pending'
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION guard_capa_action_lifecycle()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE nc_status text;
        DECLARE owner_active boolean;
        DECLARE proposer_active boolean;
        DECLARE reviewer_active boolean;
        DECLARE extension_row record;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'CAPA actions are controlled quality records and cannot be deleted';
            END IF;

            IF TG_OP = 'INSERT' THEN
                IF NEW.status <> 'proposed'
                   OR NEW.nonconformity_id IS NULL OR NEW.nonconformity_id <= 0
                   OR NEW.owner_id IS NULL OR NEW.owner_id <= 0
                   OR NEW.proposed_by IS NULL OR NEW.proposed_by <= 0
                   OR NEW.owner_id = NEW.proposed_by
                   OR NEW.action_type NOT IN ('correction', 'corrective', 'preventive')
                   OR length(BTRIM(NEW.description)) < 10
                   OR NEW.due_at IS NULL OR NEW.due_at <= now()
                   OR NEW.proposed_at IS NULL OR NEW.proposed_at > now()
                   OR NEW.approved_by IS NOT NULL OR NEW.approved_at IS NOT NULL
                   OR NEW.approval_notes IS NOT NULL
                   OR NEW.implementation_summary IS NOT NULL
                   OR NEW.implementation_evidence IS NOT NULL
                   OR NEW.implemented_by IS NOT NULL OR NEW.implemented_at IS NOT NULL
                   OR NEW.verification_outcome IS NOT NULL
                   OR NEW.verification_evidence IS NOT NULL
                   OR NEW.verification_notes IS NOT NULL
                   OR NEW.verified_by IS NOT NULL OR NEW.verified_at IS NOT NULL THEN
                    RAISE EXCEPTION 'New CAPA action must be a complete proposed action without approval, implementation or verification results';
                END IF;
                SELECT status INTO nc_status FROM nonconformities WHERE id = NEW.nonconformity_id FOR UPDATE;
                IF nc_status IS NULL OR nc_status = 'closed' THEN
                    RAISE EXCEPTION 'CAPA action must belong to an existing open nonconformity';
                END IF;
                IF NEW.supersedes_action_id IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM capa_actions previous
                     WHERE previous.id = NEW.supersedes_action_id
                       AND previous.nonconformity_id = NEW.nonconformity_id
                       AND previous.status = 'ineffective'
                ) THEN
                    RAISE EXCEPTION 'Replacement CAPA must supersede an ineffective action from the same nonconformity';
                END IF;
                SELECT is_active INTO owner_active FROM users WHERE id = NEW.owner_id FOR KEY SHARE;
                SELECT is_active INTO proposer_active FROM users WHERE id = NEW.proposed_by FOR KEY SHARE;
                IF COALESCE(owner_active, false) = false OR COALESCE(proposer_active, false) = false THEN
                    RAISE EXCEPTION 'CAPA owner and proposer must be active users';
                END IF;
                RETURN NEW;
            END IF;

            IF (to_jsonb(OLD) - ARRAY['due_at', 'status', 'approved_by', 'approved_at',
                    'approval_notes', 'implementation_summary', 'implementation_evidence',
                    'implemented_by', 'implemented_at', 'verification_outcome',
                    'verification_evidence', 'verification_notes', 'verified_by', 'verified_at'])
               IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY['due_at', 'status', 'approved_by', 'approved_at',
                    'approval_notes', 'implementation_summary', 'implementation_evidence',
                    'implemented_by', 'implemented_at', 'verification_outcome',
                    'verification_evidence', 'verification_notes', 'verified_by', 'verified_at']) THEN
                RAISE EXCEPTION 'CAPA identity, assignment and proposal are immutable';
            END IF;

            IF NEW.due_at IS DISTINCT FROM OLD.due_at THEN
                IF NEW.status IS DISTINCT FROM OLD.status
                   OR (to_jsonb(OLD) - ARRAY['due_at']) IS DISTINCT FROM (to_jsonb(NEW) - ARRAY['due_at'])
                   OR OLD.status NOT IN ('approved', 'implemented') THEN
                    RAISE EXCEPTION 'CAPA due date may only change through a separately approved extension';
                END IF;
                SELECT * INTO extension_row FROM capa_due_date_extensions
                 WHERE action_id = NEW.id AND status = 'approved'
                   AND previous_due_at = OLD.due_at
                   AND requested_due_at = NEW.due_at
                 ORDER BY id DESC LIMIT 1;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'CAPA due date change requires its approved extension record';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status IN ('rejected', 'verified', 'ineffective') THEN
                RAISE EXCEPTION 'Rejected or verified CAPA actions are immutable';
            END IF;

            IF OLD.status = 'proposed' AND NEW.status IN ('approved', 'rejected') THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'approved_by', 'approved_at', 'approval_notes'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'approved_by', 'approved_at', 'approval_notes'])
                   OR NEW.approved_by IS NULL OR NEW.approved_by <= 0
                   OR NEW.approved_by IN (NEW.proposed_by, NEW.owner_id)
                   OR NEW.approved_at IS NULL OR NEW.approved_at > now()
                   OR NEW.approved_at < NEW.proposed_at
                   OR NULLIF(BTRIM(NEW.approval_notes), '') IS NULL THEN
                    RAISE EXCEPTION 'CAPA approval or rejection requires an independent reviewer, notes and timestamp';
                END IF;
                SELECT is_active INTO reviewer_active FROM users WHERE id = NEW.approved_by FOR KEY SHARE;
                IF COALESCE(reviewer_active, false) = false THEN
                    RAISE EXCEPTION 'CAPA reviewer must be an active user';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'approved' AND NEW.status = 'implemented' THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'implementation_summary', 'implementation_evidence', 'implemented_by', 'implemented_at'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'implementation_summary', 'implementation_evidence', 'implemented_by', 'implemented_at'])
                   OR NEW.implemented_by IS DISTINCT FROM NEW.owner_id
                   OR NEW.implemented_at IS NULL OR NEW.implemented_at > now()
                   OR NEW.implemented_at < NEW.approved_at
                   OR NULLIF(BTRIM(NEW.implementation_summary), '') IS NULL
                   OR NULLIF(BTRIM(NEW.implementation_evidence), '') IS NULL THEN
                    RAISE EXCEPTION 'CAPA implementation must be completed by its assigned owner with summary, evidence and timestamp';
                END IF;
                SELECT is_active INTO owner_active FROM users WHERE id = NEW.implemented_by FOR KEY SHARE;
                IF COALESCE(owner_active, false) = false THEN
                    RAISE EXCEPTION 'CAPA implementer must be an active user';
                END IF;
                RETURN NEW;
            END IF;

            IF OLD.status = 'implemented' AND NEW.status IN ('verified', 'ineffective') THEN
                IF (to_jsonb(OLD) - ARRAY['status', 'verification_outcome', 'verification_evidence',
                        'verification_notes', 'verified_by', 'verified_at'])
                   IS DISTINCT FROM
                   (to_jsonb(NEW) - ARRAY['status', 'verification_outcome', 'verification_evidence',
                        'verification_notes', 'verified_by', 'verified_at'])
                   OR (NEW.status = 'verified' AND NEW.verification_outcome <> 'effective')
                   OR (NEW.status = 'ineffective' AND NEW.verification_outcome <> 'ineffective')
                   OR NEW.verified_by IS NULL OR NEW.verified_by <= 0
                   OR NEW.verified_by IN (NEW.proposed_by, NEW.owner_id, NEW.implemented_by)
                   OR NEW.verified_at IS NULL OR NEW.verified_at > now()
                   OR NEW.verified_at < NEW.implemented_at
                   OR NULLIF(BTRIM(NEW.verification_evidence), '') IS NULL
                   OR NULLIF(BTRIM(NEW.verification_notes), '') IS NULL
                   OR NOT EXISTS (
                       SELECT 1
                         FROM capa_evidence_links l
                         JOIN nonconformity_evidence e ON e.id = l.evidence_id
                        WHERE l.action_id = NEW.id
                          AND l.link_type = 'effectiveness'
                          AND e.evidence_type = 'effectiveness'
                          AND e.sha256 ~ '^[0-9a-f]{64}
                    RAISE EXCEPTION 'CAPA verification requires an independent verifier, matching outcome, evidence, notes and timestamp';
                END IF;
                SELECT is_active INTO reviewer_active FROM users WHERE id = NEW.verified_by FOR KEY SHARE;
                IF COALESCE(reviewer_active, false) = false THEN
                    RAISE EXCEPTION 'CAPA verifier must be an active user';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'CAPA action permits only proposed -> approved/rejected -> implemented -> verified/ineffective lifecycle transitions';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_capa_action_lifecycle_guard
        BEFORE INSERT OR UPDATE OR DELETE ON capa_actions
        FOR EACH ROW EXECUTE FUNCTION guard_capa_action_lifecycle()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_capa_evidence_link()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE action_row record;
        DECLARE evidence_row record;
        DECLARE actor_active boolean;
        DECLARE expected_type text;
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                RAISE EXCEPTION 'CAPA evidence links are append-only';
            END IF;
            IF NEW.action_id IS NULL OR NEW.action_id <= 0
               OR NEW.evidence_id IS NULL OR NEW.evidence_id <= 0
               OR NEW.linked_by IS NULL OR NEW.linked_by <= 0
               OR NEW.linked_at IS NULL OR NEW.linked_at > now()
               OR NEW.link_type NOT IN ('root_cause', 'implementation', 'effectiveness', 'other') THEN
                RAISE EXCEPTION 'CAPA evidence link identity, type or timestamp is invalid';
            END IF;
            SELECT nonconformity_id, status INTO action_row
              FROM capa_actions WHERE id = NEW.action_id FOR KEY SHARE;
            SELECT nonconformity_id, evidence_type INTO evidence_row
              FROM nonconformity_evidence WHERE id = NEW.evidence_id FOR KEY SHARE;
            IF action_row.nonconformity_id IS NULL OR evidence_row.nonconformity_id IS NULL
               OR action_row.status NOT IN ('approved', 'implemented')
               OR action_row.nonconformity_id <> evidence_row.nonconformity_id THEN
                RAISE EXCEPTION 'CAPA evidence must belong to the same nonconformity as an approved or implemented action';
            END IF;
            expected_type := CASE NEW.link_type
                WHEN 'root_cause' THEN 'root_cause'
                WHEN 'implementation' THEN 'corrective_action'
                WHEN 'effectiveness' THEN 'effectiveness'
                WHEN 'other' THEN 'other'
            END;
            IF evidence_row.evidence_type <> expected_type THEN
                RAISE EXCEPTION 'CAPA evidence type does not match its link purpose';
            END IF;
            SELECT is_active INTO actor_active FROM users WHERE id = NEW.linked_by FOR KEY SHARE;
            IF COALESCE(actor_active, false) = false THEN
                RAISE EXCEPTION 'CAPA evidence linker must be an active user';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_capa_evidence_link_guard
        BEFORE INSERT OR UPDATE OR DELETE ON capa_evidence_links
        FOR EACH ROW EXECUTE FUNCTION guard_capa_evidence_link()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_nonconformity_event_append_only()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE actor_active boolean;
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                RAISE EXCEPTION 'Nonconformity timeline events are append-only';
            END IF;
            IF NEW.nonconformity_id IS NULL OR NEW.nonconformity_id <= 0
               OR NEW.actor_id IS NULL OR NEW.actor_id <= 0
               OR NEW.created_at IS NULL OR NEW.created_at > now()
               OR NULLIF(BTRIM(NEW.event_type), '') IS NULL
               OR NEW.details IS NULL OR jsonb_typeof(NEW.details::jsonb) <> 'object' THEN
                RAISE EXCEPTION 'Nonconformity event identity, details or timestamp is invalid';
            END IF;
            PERFORM 1 FROM nonconformities WHERE id = NEW.nonconformity_id FOR KEY SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Nonconformity event must reference an existing case';
            END IF;
            SELECT is_active INTO actor_active FROM users WHERE id = NEW.actor_id FOR KEY SHARE;
            IF COALESCE(actor_active, false) = false THEN
                RAISE EXCEPTION 'Nonconformity event actor must be an active user';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_nonconformity_event_append_only
        BEFORE INSERT OR UPDATE OR DELETE ON nonconformity_events
        FOR EACH ROW EXECUTE FUNCTION guard_nonconformity_event_append_only()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_capa_extension_lifecycle()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE action_row record;
        DECLARE actor_active boolean;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'CAPA due-date extension history cannot be deleted';
            END IF;
            IF TG_OP = 'INSERT' THEN
                SELECT nonconformity_id, status, due_at, owner_id, proposed_by
                  INTO action_row FROM capa_actions WHERE id = NEW.action_id FOR UPDATE;
                IF action_row.nonconformity_id IS NULL
                   OR action_row.status NOT IN ('approved', 'implemented')
                   OR NEW.status <> 'pending'
                   OR NEW.previous_due_at IS DISTINCT FROM action_row.due_at
                   OR NEW.requested_due_at <= NEW.previous_due_at
                   OR NEW.requested_due_at <= now()
                   OR NULLIF(BTRIM(NEW.reason), '') IS NULL
                   OR NULLIF(BTRIM(NEW.evidence_reference), '') IS NULL
                   OR NEW.requested_by IS NULL OR NEW.requested_by <= 0
                   OR NEW.requested_at IS NULL OR NEW.requested_at > now()
                   OR NEW.reviewed_by IS NOT NULL OR NEW.reviewed_at IS NOT NULL
                   OR NEW.review_notes IS NOT NULL THEN
                    RAISE EXCEPTION 'CAPA extension request must preserve the current due date and begin as a documented pending request';
                END IF;
                SELECT is_active INTO actor_active FROM users WHERE id = NEW.requested_by FOR KEY SHARE;
                IF COALESCE(actor_active, false) = false THEN
                    RAISE EXCEPTION 'CAPA extension requester must be active';
                END IF;
                RETURN NEW;
            END IF;
            IF (to_jsonb(OLD) - ARRAY['status', 'reviewed_by', 'reviewed_at', 'review_notes'])
               IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY['status', 'reviewed_by', 'reviewed_at', 'review_notes'])
               OR OLD.status <> 'pending'
               OR NEW.status NOT IN ('approved', 'rejected')
               OR NEW.reviewed_by IS NULL OR NEW.reviewed_by <= 0
               OR NEW.reviewed_by = NEW.requested_by
               OR NEW.reviewed_at IS NULL OR NEW.reviewed_at > now()
               OR NEW.reviewed_at < NEW.requested_at
               OR NULLIF(BTRIM(NEW.review_notes), '') IS NULL THEN
                RAISE EXCEPTION 'CAPA extension permits one immutable pending-to-final independent review';
            END IF;
            SELECT nonconformity_id, owner_id, proposed_by INTO action_row
              FROM capa_actions WHERE id = NEW.action_id FOR KEY SHARE;
            IF action_row.nonconformity_id IS NULL
               OR NEW.reviewed_by IN (action_row.owner_id, action_row.proposed_by, NEW.requested_by) THEN
                RAISE EXCEPTION 'CAPA extension reviewer must be independent of requester, owner and proposer';
            END IF;
            SELECT is_active INTO actor_active FROM users WHERE id = NEW.reviewed_by FOR KEY SHARE;
            IF COALESCE(actor_active, false) = false THEN
                RAISE EXCEPTION 'CAPA extension reviewer must be active';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_capa_extension_lifecycle_guard
        BEFORE INSERT OR UPDATE OR DELETE ON capa_due_date_extensions
        FOR EACH ROW EXECUTE FUNCTION guard_capa_extension_lifecycle()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION require_capa_extension_timeline_event()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NOT EXISTS (
                    SELECT 1 FROM nonconformity_events e
                     WHERE e.nonconformity_id = (
                         SELECT nonconformity_id FROM capa_actions WHERE id = NEW.action_id
                     )
                       AND e.event_type = 'capa_due_date_extension_requested'
                       AND e.actor_id = NEW.requested_by
                       AND (e.details->>'action_id')::integer = NEW.action_id
                       AND (e.details->>'extension_id')::integer = NEW.id
                       AND (e.details->>'previous_due_at')::timestamptz = NEW.previous_due_at
                       AND (e.details->>'requested_due_at')::timestamptz = NEW.requested_due_at
                       AND e.details->>'reason' = NEW.reason
                       AND e.details->>'evidence_reference' = NEW.evidence_reference
                ) THEN
                    RAISE EXCEPTION 'CAPA extension request requires its immutable timeline event';
                END IF;
            ELSE
                IF NOT EXISTS (
                    SELECT 1 FROM nonconformity_events e
                     WHERE e.nonconformity_id = (
                         SELECT nonconformity_id FROM capa_actions WHERE id = NEW.action_id
                     )
                       AND e.event_type = 'capa_due_date_extension_reviewed'
                       AND e.actor_id = NEW.reviewed_by
                       AND (e.details->>'action_id')::integer = NEW.action_id
                       AND (e.details->>'extension_id')::integer = NEW.id
                       AND e.details->>'decision' = NEW.status
                       AND (e.details->>'previous_due_at')::timestamptz = NEW.previous_due_at
                       AND (e.details->>'effective_due_at')::timestamptz =
                           CASE WHEN NEW.status = 'approved' THEN NEW.requested_due_at ELSE NEW.previous_due_at END
                       AND e.details->>'notes' = NEW.review_notes
                ) THEN
                    RAISE EXCEPTION 'CAPA extension decision requires its immutable timeline event';
                END IF;
            END IF;
            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_capa_extension_timeline_event_required
        AFTER INSERT OR UPDATE ON capa_due_date_extensions
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION require_capa_extension_timeline_event()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION require_capa_action_timeline_event()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NOT EXISTS (
                    SELECT 1 FROM nonconformity_events e
                     WHERE e.nonconformity_id = NEW.nonconformity_id
                       AND e.event_type = 'capa_action_proposed'
                       AND e.actor_id = NEW.proposed_by
                       AND (e.details->>'action_id')::integer = NEW.id
                       AND e.details->>'action_type' = NEW.action_type
                       AND e.details->>'description' = NEW.description
                       AND (e.details->>'owner_id')::integer = NEW.owner_id
                       AND (e.details->>'due_at')::timestamptz = NEW.due_at
                       AND COALESCE((e.details->>'supersedes_action_id')::integer, 0)
                           = COALESCE(NEW.supersedes_action_id, 0)
                ) THEN
                    RAISE EXCEPTION 'CAPA proposal requires its immutable nonconformity timeline event';
                END IF;
            ELSIF NEW.due_at IS DISTINCT FROM OLD.due_at THEN
                IF NOT EXISTS (
                    SELECT 1
                      FROM nonconformity_events e
                      JOIN capa_due_date_extensions x
                        ON x.id = (e.details->>'extension_id')::integer
                     WHERE e.nonconformity_id = NEW.nonconformity_id
                       AND e.event_type = 'capa_due_date_extension_reviewed'
                       AND e.actor_id = x.reviewed_by
                       AND x.action_id = NEW.id
                       AND x.status = 'approved'
                       AND e.details->>'decision' = 'approved'
                       AND (e.details->>'previous_due_at')::timestamptz = OLD.due_at
                       AND (e.details->>'effective_due_at')::timestamptz = NEW.due_at
                ) THEN
                    RAISE EXCEPTION 'CAPA due-date extension requires its immutable approval event';
                END IF;
            ELSIF NEW.status IS DISTINCT FROM OLD.status THEN
                IF OLD.status = 'proposed' AND NEW.status IN ('approved', 'rejected') THEN
                    IF NOT EXISTS (
                        SELECT 1 FROM nonconformity_events e
                         WHERE e.nonconformity_id = NEW.nonconformity_id
                           AND e.event_type = 'capa_action_reviewed'
                           AND e.actor_id = NEW.approved_by
                           AND (e.details->>'action_id')::integer = NEW.id
                           AND e.details->>'decision' = NEW.status
                           AND e.details->>'notes' = NEW.approval_notes
                    ) THEN
                        RAISE EXCEPTION 'CAPA review requires its immutable decision event';
                    END IF;
                ELSIF OLD.status = 'approved' AND NEW.status = 'implemented' THEN
                    IF NOT EXISTS (
                        SELECT 1 FROM nonconformity_events e
                         WHERE e.nonconformity_id = NEW.nonconformity_id
                           AND e.event_type = 'capa_action_implemented'
                           AND e.actor_id = NEW.implemented_by
                           AND (e.details->>'action_id')::integer = NEW.id
                           AND e.details->>'summary' = NEW.implementation_summary
                           AND e.details->>'evidence_reference' = NEW.implementation_evidence
                    ) THEN
                        RAISE EXCEPTION 'CAPA implementation requires its immutable implementation event';
                    END IF;
                ELSIF OLD.status = 'implemented' AND NEW.status IN ('verified', 'ineffective') THEN
                    IF NOT EXISTS (
                        SELECT 1 FROM nonconformity_events e
                         WHERE e.nonconformity_id = NEW.nonconformity_id
                           AND e.event_type = 'capa_action_verified'
                           AND e.actor_id = NEW.verified_by
                           AND (e.details->>'action_id')::integer = NEW.id
                           AND e.details->>'outcome' = NEW.verification_outcome
                           AND e.details->>'evidence_reference' = NEW.verification_evidence
                           AND e.details->>'notes' = NEW.verification_notes
                    ) THEN
                        RAISE EXCEPTION 'CAPA verification requires its immutable verification event';
                    END IF;
                END IF;
            END IF;
            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_capa_action_timeline_event_required
        AFTER INSERT OR UPDATE ON capa_actions
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION require_capa_action_timeline_event()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION require_capa_evidence_timeline_event()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                  FROM nonconformity_events e
                  JOIN nonconformity_evidence n ON n.id = NEW.evidence_id
                 WHERE e.nonconformity_id = n.nonconformity_id
                   AND e.event_type = 'capa_evidence_linked'
                   AND e.actor_id = NEW.linked_by
                   AND (e.details->>'action_id')::integer = NEW.action_id
                   AND (e.details->>'evidence_id')::integer = NEW.evidence_id
                   AND e.details->>'filename' = n.original_filename
                   AND e.details->>'sha256' = n.sha256
                   AND e.details->>'link_type' = NEW.link_type
                   AND e.details->>'note' IS NOT DISTINCT FROM NEW.note
            ) THEN
                RAISE EXCEPTION 'CAPA evidence link requires its immutable nonconformity timeline event';
            END IF;
            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_capa_evidence_timeline_event_required
        AFTER INSERT ON capa_evidence_links
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION require_capa_evidence_timeline_event()
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_capa_due_date_extension_one_pending")
    op.execute("DROP TRIGGER IF EXISTS trg_capa_extension_timeline_event_required ON capa_due_date_extensions")
    op.execute("DROP FUNCTION IF EXISTS require_capa_extension_timeline_event()")
    op.execute("DROP TRIGGER IF EXISTS trg_capa_evidence_timeline_event_required ON capa_evidence_links")
    op.execute("DROP FUNCTION IF EXISTS require_capa_evidence_timeline_event()")
    op.execute("DROP TRIGGER IF EXISTS trg_capa_action_timeline_event_required ON capa_actions")
    op.execute("DROP FUNCTION IF EXISTS require_capa_action_timeline_event()")
    op.execute("DROP TRIGGER IF EXISTS trg_capa_extension_lifecycle_guard ON capa_due_date_extensions")
    op.execute("DROP FUNCTION IF EXISTS guard_capa_extension_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_nonconformity_event_append_only ON nonconformity_events")
    op.execute("DROP FUNCTION IF EXISTS guard_nonconformity_event_append_only()")
    op.execute("DROP TRIGGER IF EXISTS trg_capa_evidence_link_guard ON capa_evidence_links")
    op.execute("DROP FUNCTION IF EXISTS guard_capa_evidence_link()")
    op.execute("DROP TRIGGER IF EXISTS trg_capa_action_lifecycle_guard ON capa_actions")
    op.execute("DROP FUNCTION IF EXISTS guard_capa_action_lifecycle()")

                   ) THEN
                    RAISE EXCEPTION 'CAPA verification requires an independent verifier, matching outcome, evidence, notes and timestamp';
                END IF;
                SELECT is_active INTO reviewer_active FROM users WHERE id = NEW.verified_by FOR KEY SHARE;
                IF COALESCE(reviewer_active, false) = false THEN
                    RAISE EXCEPTION 'CAPA verifier must be an active user';
                END IF;
                RETURN NEW;
            END IF;

            RAISE EXCEPTION 'CAPA action permits only proposed -> approved/rejected -> implemented -> verified/ineffective lifecycle transitions';
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_capa_action_lifecycle_guard
        BEFORE INSERT OR UPDATE OR DELETE ON capa_actions
        FOR EACH ROW EXECUTE FUNCTION guard_capa_action_lifecycle()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_capa_evidence_link()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE action_row record;
        DECLARE evidence_row record;
        DECLARE actor_active boolean;
        DECLARE expected_type text;
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                RAISE EXCEPTION 'CAPA evidence links are append-only';
            END IF;
            IF NEW.action_id IS NULL OR NEW.action_id <= 0
               OR NEW.evidence_id IS NULL OR NEW.evidence_id <= 0
               OR NEW.linked_by IS NULL OR NEW.linked_by <= 0
               OR NEW.linked_at IS NULL OR NEW.linked_at > now()
               OR NEW.link_type NOT IN ('root_cause', 'implementation', 'effectiveness', 'other') THEN
                RAISE EXCEPTION 'CAPA evidence link identity, type or timestamp is invalid';
            END IF;
            SELECT nonconformity_id, status INTO action_row
              FROM capa_actions WHERE id = NEW.action_id FOR KEY SHARE;
            SELECT nonconformity_id, evidence_type INTO evidence_row
              FROM nonconformity_evidence WHERE id = NEW.evidence_id FOR KEY SHARE;
            IF action_row.nonconformity_id IS NULL OR evidence_row.nonconformity_id IS NULL
               OR action_row.status NOT IN ('approved', 'implemented')
               OR action_row.nonconformity_id <> evidence_row.nonconformity_id THEN
                RAISE EXCEPTION 'CAPA evidence must belong to the same nonconformity as an approved or implemented action';
            END IF;
            expected_type := CASE NEW.link_type
                WHEN 'root_cause' THEN 'root_cause'
                WHEN 'implementation' THEN 'corrective_action'
                WHEN 'effectiveness' THEN 'effectiveness'
                WHEN 'other' THEN 'other'
            END;
            IF evidence_row.evidence_type <> expected_type THEN
                RAISE EXCEPTION 'CAPA evidence type does not match its link purpose';
            END IF;
            SELECT is_active INTO actor_active FROM users WHERE id = NEW.linked_by FOR KEY SHARE;
            IF COALESCE(actor_active, false) = false THEN
                RAISE EXCEPTION 'CAPA evidence linker must be an active user';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_capa_evidence_link_guard
        BEFORE INSERT OR UPDATE OR DELETE ON capa_evidence_links
        FOR EACH ROW EXECUTE FUNCTION guard_capa_evidence_link()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_nonconformity_event_append_only()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE actor_active boolean;
        BEGIN
            IF TG_OP <> 'INSERT' THEN
                RAISE EXCEPTION 'Nonconformity timeline events are append-only';
            END IF;
            IF NEW.nonconformity_id IS NULL OR NEW.nonconformity_id <= 0
               OR NEW.actor_id IS NULL OR NEW.actor_id <= 0
               OR NEW.created_at IS NULL OR NEW.created_at > now()
               OR NULLIF(BTRIM(NEW.event_type), '') IS NULL
               OR NEW.details IS NULL OR jsonb_typeof(NEW.details::jsonb) <> 'object' THEN
                RAISE EXCEPTION 'Nonconformity event identity, details or timestamp is invalid';
            END IF;
            PERFORM 1 FROM nonconformities WHERE id = NEW.nonconformity_id FOR KEY SHARE;
            IF NOT FOUND THEN
                RAISE EXCEPTION 'Nonconformity event must reference an existing case';
            END IF;
            SELECT is_active INTO actor_active FROM users WHERE id = NEW.actor_id FOR KEY SHARE;
            IF COALESCE(actor_active, false) = false THEN
                RAISE EXCEPTION 'Nonconformity event actor must be an active user';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_nonconformity_event_append_only
        BEFORE INSERT OR UPDATE OR DELETE ON nonconformity_events
        FOR EACH ROW EXECUTE FUNCTION guard_nonconformity_event_append_only()
    """)

    op.execute("""
        CREATE OR REPLACE FUNCTION guard_capa_extension_lifecycle()
        RETURNS trigger LANGUAGE plpgsql AS $$
        DECLARE action_row record;
        DECLARE actor_active boolean;
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'CAPA due-date extension history cannot be deleted';
            END IF;
            IF TG_OP = 'INSERT' THEN
                SELECT nonconformity_id, status, due_at, owner_id, proposed_by
                  INTO action_row FROM capa_actions WHERE id = NEW.action_id FOR UPDATE;
                IF action_row.nonconformity_id IS NULL
                   OR action_row.status NOT IN ('approved', 'implemented')
                   OR NEW.status <> 'pending'
                   OR NEW.previous_due_at IS DISTINCT FROM action_row.due_at
                   OR NEW.requested_due_at <= NEW.previous_due_at
                   OR NEW.requested_due_at <= now()
                   OR NULLIF(BTRIM(NEW.reason), '') IS NULL
                   OR NULLIF(BTRIM(NEW.evidence_reference), '') IS NULL
                   OR NEW.requested_by IS NULL OR NEW.requested_by <= 0
                   OR NEW.requested_at IS NULL OR NEW.requested_at > now()
                   OR NEW.reviewed_by IS NOT NULL OR NEW.reviewed_at IS NOT NULL
                   OR NEW.review_notes IS NOT NULL THEN
                    RAISE EXCEPTION 'CAPA extension request must preserve the current due date and begin as a documented pending request';
                END IF;
                SELECT is_active INTO actor_active FROM users WHERE id = NEW.requested_by FOR KEY SHARE;
                IF COALESCE(actor_active, false) = false THEN
                    RAISE EXCEPTION 'CAPA extension requester must be active';
                END IF;
                RETURN NEW;
            END IF;
            IF (to_jsonb(OLD) - ARRAY['status', 'reviewed_by', 'reviewed_at', 'review_notes'])
               IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY['status', 'reviewed_by', 'reviewed_at', 'review_notes'])
               OR OLD.status <> 'pending'
               OR NEW.status NOT IN ('approved', 'rejected')
               OR NEW.reviewed_by IS NULL OR NEW.reviewed_by <= 0
               OR NEW.reviewed_by = NEW.requested_by
               OR NEW.reviewed_at IS NULL OR NEW.reviewed_at > now()
               OR NULLIF(BTRIM(NEW.review_notes), '') IS NULL THEN
                RAISE EXCEPTION 'CAPA extension permits one immutable pending-to-final independent review';
            END IF;
            SELECT nonconformity_id, owner_id, proposed_by INTO action_row
              FROM capa_actions WHERE id = NEW.action_id FOR KEY SHARE;
            IF action_row.nonconformity_id IS NULL
               OR NEW.reviewed_by IN (action_row.owner_id, action_row.proposed_by, NEW.requested_by) THEN
                RAISE EXCEPTION 'CAPA extension reviewer must be independent of requester, owner and proposer';
            END IF;
            SELECT is_active INTO actor_active FROM users WHERE id = NEW.reviewed_by FOR KEY SHARE;
            IF COALESCE(actor_active, false) = false THEN
                RAISE EXCEPTION 'CAPA extension reviewer must be active';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_capa_extension_lifecycle_guard
        BEFORE INSERT OR UPDATE OR DELETE ON capa_due_date_extensions
        FOR EACH ROW EXECUTE FUNCTION guard_capa_extension_lifecycle()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION require_capa_extension_timeline_event()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NOT EXISTS (
                    SELECT 1 FROM nonconformity_events e
                     WHERE e.nonconformity_id = (
                         SELECT nonconformity_id FROM capa_actions WHERE id = NEW.action_id
                     )
                       AND e.event_type = 'capa_due_date_extension_requested'
                       AND e.actor_id = NEW.requested_by
                       AND (e.details->>'action_id')::integer = NEW.action_id
                       AND (e.details->>'extension_id')::integer = NEW.id
                       AND (e.details->>'previous_due_at')::timestamptz = NEW.previous_due_at
                       AND (e.details->>'requested_due_at')::timestamptz = NEW.requested_due_at
                       AND e.details->>'reason' = NEW.reason
                       AND e.details->>'evidence_reference' = NEW.evidence_reference
                ) THEN
                    RAISE EXCEPTION 'CAPA extension request requires its immutable timeline event';
                END IF;
            ELSE
                IF NOT EXISTS (
                    SELECT 1 FROM nonconformity_events e
                     WHERE e.nonconformity_id = (
                         SELECT nonconformity_id FROM capa_actions WHERE id = NEW.action_id
                     )
                       AND e.event_type = 'capa_due_date_extension_reviewed'
                       AND e.actor_id = NEW.reviewed_by
                       AND (e.details->>'action_id')::integer = NEW.action_id
                       AND (e.details->>'extension_id')::integer = NEW.id
                       AND e.details->>'decision' = NEW.status
                       AND (e.details->>'previous_due_at')::timestamptz = NEW.previous_due_at
                       AND (e.details->>'effective_due_at')::timestamptz =
                           CASE WHEN NEW.status = 'approved' THEN NEW.requested_due_at ELSE NEW.previous_due_at END
                       AND e.details->>'notes' = NEW.review_notes
                ) THEN
                    RAISE EXCEPTION 'CAPA extension decision requires its immutable timeline event';
                END IF;
            END IF;
            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_capa_extension_timeline_event_required
        AFTER INSERT OR UPDATE ON capa_due_date_extensions
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION require_capa_extension_timeline_event()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION require_capa_action_timeline_event()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'INSERT' THEN
                IF NOT EXISTS (
                    SELECT 1 FROM nonconformity_events e
                     WHERE e.nonconformity_id = NEW.nonconformity_id
                       AND e.event_type = 'capa_action_proposed'
                       AND e.actor_id = NEW.proposed_by
                       AND (e.details->>'action_id')::integer = NEW.id
                       AND e.details->>'action_type' = NEW.action_type
                       AND e.details->>'description' = NEW.description
                       AND (e.details->>'owner_id')::integer = NEW.owner_id
                       AND (e.details->>'due_at')::timestamptz = NEW.due_at
                       AND COALESCE((e.details->>'supersedes_action_id')::integer, 0)
                           = COALESCE(NEW.supersedes_action_id, 0)
                ) THEN
                    RAISE EXCEPTION 'CAPA proposal requires its immutable nonconformity timeline event';
                END IF;
            ELSIF NEW.due_at IS DISTINCT FROM OLD.due_at THEN
                IF NOT EXISTS (
                    SELECT 1
                      FROM nonconformity_events e
                      JOIN capa_due_date_extensions x
                        ON x.id = (e.details->>'extension_id')::integer
                     WHERE e.nonconformity_id = NEW.nonconformity_id
                       AND e.event_type = 'capa_due_date_extension_reviewed'
                       AND e.actor_id = x.reviewed_by
                       AND x.action_id = NEW.id
                       AND x.status = 'approved'
                       AND e.details->>'decision' = 'approved'
                       AND (e.details->>'previous_due_at')::timestamptz = OLD.due_at
                       AND (e.details->>'effective_due_at')::timestamptz = NEW.due_at
                ) THEN
                    RAISE EXCEPTION 'CAPA due-date extension requires its immutable approval event';
                END IF;
            ELSIF NEW.status IS DISTINCT FROM OLD.status THEN
                IF OLD.status = 'proposed' AND NEW.status IN ('approved', 'rejected') THEN
                    IF NOT EXISTS (
                        SELECT 1 FROM nonconformity_events e
                         WHERE e.nonconformity_id = NEW.nonconformity_id
                           AND e.event_type = 'capa_action_reviewed'
                           AND e.actor_id = NEW.approved_by
                           AND (e.details->>'action_id')::integer = NEW.id
                           AND e.details->>'decision' = NEW.status
                           AND e.details->>'notes' = NEW.approval_notes
                    ) THEN
                        RAISE EXCEPTION 'CAPA review requires its immutable decision event';
                    END IF;
                ELSIF OLD.status = 'approved' AND NEW.status = 'implemented' THEN
                    IF NOT EXISTS (
                        SELECT 1 FROM nonconformity_events e
                         WHERE e.nonconformity_id = NEW.nonconformity_id
                           AND e.event_type = 'capa_action_implemented'
                           AND e.actor_id = NEW.implemented_by
                           AND (e.details->>'action_id')::integer = NEW.id
                           AND e.details->>'summary' = NEW.implementation_summary
                           AND e.details->>'evidence_reference' = NEW.implementation_evidence
                    ) THEN
                        RAISE EXCEPTION 'CAPA implementation requires its immutable implementation event';
                    END IF;
                ELSIF OLD.status = 'implemented' AND NEW.status IN ('verified', 'ineffective') THEN
                    IF NOT EXISTS (
                        SELECT 1 FROM nonconformity_events e
                         WHERE e.nonconformity_id = NEW.nonconformity_id
                           AND e.event_type = 'capa_action_verified'
                           AND e.actor_id = NEW.verified_by
                           AND (e.details->>'action_id')::integer = NEW.id
                           AND e.details->>'outcome' = NEW.verification_outcome
                           AND e.details->>'evidence_reference' = NEW.verification_evidence
                           AND e.details->>'notes' = NEW.verification_notes
                    ) THEN
                        RAISE EXCEPTION 'CAPA verification requires its immutable verification event';
                    END IF;
                END IF;
            END IF;
            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_capa_action_timeline_event_required
        AFTER INSERT OR UPDATE ON capa_actions
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION require_capa_action_timeline_event()
    """)
    op.execute("""
        CREATE OR REPLACE FUNCTION require_capa_evidence_timeline_event()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                  FROM nonconformity_events e
                  JOIN nonconformity_evidence n ON n.id = NEW.evidence_id
                 WHERE e.nonconformity_id = n.nonconformity_id
                   AND e.event_type = 'capa_evidence_linked'
                   AND e.actor_id = NEW.linked_by
                   AND (e.details->>'action_id')::integer = NEW.action_id
                   AND (e.details->>'evidence_id')::integer = NEW.evidence_id
                   AND e.details->>'filename' = n.original_filename
                   AND e.details->>'sha256' = n.sha256
                   AND e.details->>'link_type' = NEW.link_type
                   AND e.details->>'note' IS NOT DISTINCT FROM NEW.note
            ) THEN
                RAISE EXCEPTION 'CAPA evidence link requires its immutable nonconformity timeline event';
            END IF;
            RETURN NULL;
        END;
        $$;
    """)
    op.execute("""
        CREATE CONSTRAINT TRIGGER trg_capa_evidence_timeline_event_required
        AFTER INSERT ON capa_evidence_links
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION require_capa_evidence_timeline_event()
    """)


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_capa_due_date_extension_one_pending")
    op.execute("DROP TRIGGER IF EXISTS trg_capa_extension_timeline_event_required ON capa_due_date_extensions")
    op.execute("DROP FUNCTION IF EXISTS require_capa_extension_timeline_event()")
    op.execute("DROP TRIGGER IF EXISTS trg_capa_evidence_timeline_event_required ON capa_evidence_links")
    op.execute("DROP FUNCTION IF EXISTS require_capa_evidence_timeline_event()")
    op.execute("DROP TRIGGER IF EXISTS trg_capa_action_timeline_event_required ON capa_actions")
    op.execute("DROP FUNCTION IF EXISTS require_capa_action_timeline_event()")
    op.execute("DROP TRIGGER IF EXISTS trg_capa_extension_lifecycle_guard ON capa_due_date_extensions")
    op.execute("DROP FUNCTION IF EXISTS guard_capa_extension_lifecycle()")
    op.execute("DROP TRIGGER IF EXISTS trg_nonconformity_event_append_only ON nonconformity_events")
    op.execute("DROP FUNCTION IF EXISTS guard_nonconformity_event_append_only()")
    op.execute("DROP TRIGGER IF EXISTS trg_capa_evidence_link_guard ON capa_evidence_links")
    op.execute("DROP FUNCTION IF EXISTS guard_capa_evidence_link()")
    op.execute("DROP TRIGGER IF EXISTS trg_capa_action_lifecycle_guard ON capa_actions")
    op.execute("DROP FUNCTION IF EXISTS guard_capa_action_lifecycle()")
