"""Customer complaints and appeals for an independent testing laboratory."""
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint, bindparam, event, inspect, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LaboratoryComplaint(Base):
    __tablename__ = "laboratory_complaints"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    complaint_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    customer_id: Mapped[int] = mapped_column(ForeignKey("customers.id"), index=True)
    sample_id: Mapped[int | None] = mapped_column(ForeignKey("samples.id"), index=True)
    report_id: Mapped[int | None] = mapped_column(ForeignKey("reports.id"), index=True)
    laboratory_report_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_optocoupler_reports.id"), index=True)
    source: Mapped[str] = mapped_column(String(30), index=True)
    subject: Mapped[str] = mapped_column(String(240))
    description: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="received", index=True)
    assigned_to: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    investigation_summary: Mapped[str | None] = mapped_column(Text)
    root_cause: Mapped[str | None] = mapped_column(Text)
    corrective_action: Mapped[str | None] = mapped_column(Text)
    proposed_response: Mapped[str | None] = mapped_column(Text)
    response_reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    response_reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_review_notes: Mapped[str | None] = mapped_column(Text)
    response_sent_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    response_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_delivery_method: Mapped[str | None] = mapped_column(String(40))
    response_evidence_reference: Mapped[str | None] = mapped_column(String(500))
    closure_notes: Mapped[str | None] = mapped_column(Text)
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryComplaintEvent(Base):
    __tablename__ = "laboratory_complaint_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    complaint_id: Mapped[int] = mapped_column(ForeignKey("laboratory_complaints.id", ondelete="RESTRICT"), index=True)
    action: Mapped[str] = mapped_column(String(40))
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30))
    notes: Mapped[str] = mapped_column(Text)
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class LaboratoryComplaintNonconformity(Base):
    """Traceable many-to-many link between a customer complaint and laboratory NCRs."""
    __tablename__ = "laboratory_complaint_nonconformities"
    __table_args__ = (UniqueConstraint("complaint_id", "nonconformity_id", name="uq_lab_complaint_nonconformity"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    complaint_id: Mapped[int] = mapped_column(ForeignKey("laboratory_complaints.id", ondelete="RESTRICT"), index=True)
    nonconformity_id: Mapped[int] = mapped_column(ForeignKey("nonconformities.id", ondelete="RESTRICT"), index=True)
    linkage_reason: Mapped[str] = mapped_column(Text)
    linked_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


# Complaint workflow events are the permanent audit trail for each complaint cycle.


def _validate_laboratory_complaint_insert(mapper, connection, target):
    """Require every complaint to enter the controlled workflow as a complete received record."""
    for field in ("customer_id", "created_by"):
        value = getattr(target, field)
        if type(value) is not int or value <= 0:
            raise ValueError("Complaint customer and registrar identifiers must be positive integers")
    for field in ("sample_id", "report_id", "laboratory_report_id"):
        value = getattr(target, field)
        if value is not None and (type(value) is not int or value <= 0):
            raise ValueError("Complaint source identifiers must be positive integers")
    if target.report_id is not None and target.laboratory_report_id is not None:
        raise ValueError("Complaint may reference either a general report or an optocoupler report, not both")
    if not isinstance(target.complaint_code, str) or not target.complaint_code.strip():
        raise ValueError("Complaint code is required")
    if target.source not in {"customer", "regulatory", "other"}:
        raise ValueError("Complaint source is invalid")
    if not isinstance(target.subject, str) or not target.subject.strip():
        raise ValueError("Complaint subject is required")
    if not isinstance(target.description, str) or len(target.description.strip()) < 5:
        raise ValueError("Complaint description requires at least five meaningful characters")
    if target.received_at is None or target.received_at.tzinfo is None or target.received_at.utcoffset() is None:
        raise ValueError("Complaint received timestamp must be timezone-aware")
    if target.received_at > utcnow():
        raise ValueError("Complaint received timestamp cannot be in the future")
    if target.status not in (None, "received"):
        raise ValueError("New complaints must enter the workflow in received status")
    target.status = "received"
    lifecycle_fields = (
        "assigned_to", "investigation_summary", "root_cause", "corrective_action",
        "proposed_response", "response_reviewed_by", "response_reviewed_at",
        "response_review_notes", "response_sent_by", "response_sent_at",
        "response_delivery_method", "response_evidence_reference",
        "closure_notes", "closed_by", "closed_at",
    )
    if any(getattr(target, field) is not None for field in lifecycle_fields):
        raise ValueError("A new complaint cannot contain assignment, review, dispatch or closure evidence")
    if target.created_at is None:
        target.created_at = utcnow()
    if target.created_at.tzinfo is None or target.created_at.utcoffset() is None:
        raise ValueError("Complaint creation timestamp must be timezone-aware")
    if target.created_at > utcnow():
        raise ValueError("Complaint creation timestamp cannot be in the future")


def _validate_complaint_closure_evidence(connection, target):
    """Recheck linked NCR and issued-report customer evidence at the ORM boundary."""
    linked_ncs = connection.execute(
        text(
            "SELECT n.id, n.source, n.status, n.effectiveness_outcome, "
            "n.effectiveness_check, n.effectiveness_evidence_reference, "
            "n.effectiveness_verified_by, n.effectiveness_verified_at, "
            "n.created_by, n.owner_id "
            "FROM nonconformities n "
            "JOIN laboratory_complaint_nonconformities l ON l.nonconformity_id = n.id "
            "WHERE l.complaint_id = :complaint_id ORDER BY n.id FOR UPDATE OF n"
        ),
        {"complaint_id": target.id},
    ).mappings().all()
    for nc in linked_ncs:
        verified_at = nc["effectiveness_verified_at"]
        if (
            nc["status"] != "closed"
            or nc["effectiveness_outcome"] != "passed"
            or not (nc["effectiveness_check"] or "").strip()
            or not (nc["effectiveness_evidence_reference"] or "").strip()
            or type(nc["effectiveness_verified_by"]) is not int
            or nc["effectiveness_verified_by"] in {nc["created_by"], nc["owner_id"]}
            or verified_at is None
            or verified_at.tzinfo is None
            or verified_at.utcoffset() is None
            or verified_at > target.closed_at
        ):
            raise ValueError("Complaint cannot close while a linked nonconformity lacks passed, independent effectiveness evidence")
        if nc["source"] == "calibration_retest":
            from app.models.quality import _validate_calibration_retest_capa_closure
            _validate_calibration_retest_capa_closure(connection, nc["id"], target.closed_at)

    if target.laboratory_report_id is None:
        return
    report = connection.execute(
        text(
            "SELECT id, report_code, status FROM laboratory_optocoupler_reports "
            "WHERE id = :report_id FOR UPDATE"
        ),
        {"report_id": target.laboratory_report_id},
    ).mappings().first()
    if report is None:
        raise ValueError("Complaint linked optocoupler report is missing")

    disputed_rows = connection.execute(
        text(
            "SELECT e.id, ql.complaint_id, ql.nonconformity_id, ql.capa_action_id "
            "FROM laboratory_optocoupler_report_notice_follow_up_events e "
            "JOIN laboratory_optocoupler_report_notices n ON n.id = e.notice_id "
            "JOIN laboratory_optocoupler_reports lineage_report ON lineage_report.id = CASE "
            "WHEN n.notice_type = 'superseded' THEN n.replacement_report_id "
            "ELSE n.original_report_id END "
            "LEFT JOIN laboratory_optocoupler_report_dispute_quality_links ql "
            "ON ql.follow_up_event_id = e.id "
            "WHERE n.notice_type IN ('superseded', 'recalled') "
            "AND e.event_type = 'disputed' AND lineage_report.report_code = :report_code "
            "ORDER BY e.id FOR UPDATE OF n"
        ),
        {"report_code": report["report_code"]},
    ).mappings().all()
    for dispute in disputed_rows:
        if dispute["complaint_id"] is None:
            raise ValueError("Every customer report dispute requires a linked complaint and quality assessment")
        if dispute["complaint_id"] != target.id:
            continue
        if dispute["nonconformity_id"] is None:
            raise ValueError("A complaint cannot close while its customer dispute lacks a linked nonconformity")
        dispute_nc = connection.execute(
            text(
                "SELECT id, source, status, effectiveness_outcome, effectiveness_check, "
                "effectiveness_evidence_reference, effectiveness_verified_by, "
                "effectiveness_verified_at, created_by, owner_id "
                "FROM nonconformities WHERE id = :nonconformity_id FOR UPDATE"
            ),
            {"nonconformity_id": dispute["nonconformity_id"]},
        ).mappings().first()
        if (
            dispute_nc is None
            or dispute_nc["status"] != "closed"
            or dispute_nc["effectiveness_outcome"] != "passed"
            or not (dispute_nc["effectiveness_check"] or "").strip()
            or not (dispute_nc["effectiveness_evidence_reference"] or "").strip()
            or type(dispute_nc["effectiveness_verified_by"]) is not int
            or dispute_nc["effectiveness_verified_by"] in {dispute_nc["created_by"], dispute_nc["owner_id"]}
            or dispute_nc["effectiveness_verified_at"] is None
            or dispute_nc["effectiveness_verified_at"].tzinfo is None
            or dispute_nc["effectiveness_verified_at"].utcoffset() is None
            or dispute_nc["effectiveness_verified_at"] > target.closed_at
        ):
            raise ValueError("Customer dispute nonconformity requires passed independent effectiveness verification")
        if dispute_nc["source"] == "calibration_retest":
            from app.models.quality import _validate_calibration_retest_capa_closure
            _validate_calibration_retest_capa_closure(
                connection, dispute_nc["id"], target.closed_at,
            )
        if dispute["capa_action_id"] is not None:
            dispute_capa = connection.execute(
                text(
                    "SELECT status, verification_outcome, verification_evidence, "
                    "verification_notes, verified_by, verified_at, proposed_by, "
                    "owner_id, implemented_by FROM capa_actions WHERE id = :capa_id FOR UPDATE"
                ),
                {"capa_id": dispute["capa_action_id"]},
            ).mappings().first()
            if (
                dispute_capa is None
                or dispute_capa["status"] != "verified"
                or dispute_capa["verification_outcome"] != "effective"
                or not (dispute_capa["verification_evidence"] or "").strip()
                or not (dispute_capa["verification_notes"] or "").strip()
                or type(dispute_capa["verified_by"]) is not int
                or dispute_capa["verified_by"] in {
                    dispute_capa["proposed_by"], dispute_capa["owner_id"],
                    dispute_capa["implemented_by"],
                }
                or dispute_capa["verified_at"] is None
                or dispute_capa["verified_at"].tzinfo is None
                or dispute_capa["verified_at"].utcoffset() is None
                or dispute_capa["verified_at"] > target.closed_at
            ):
                raise ValueError("Customer dispute CAPA requires independent, effective verification before complaint closure")

    if report["status"] not in {"superseded", "recalled"}:
        return

    deliveries = connection.execute(
        text(
            "SELECT id, replaces_delivery_id FROM laboratory_optocoupler_report_deliveries "
            "WHERE report_id = :report_id ORDER BY id FOR UPDATE"
        ),
        {"report_id": report["id"]},
    ).mappings().all()
    if not deliveries:
        raise ValueError("Superseded or recalled report complaint requires original customer delivery history")

    notices = connection.execute(
        text(
            "SELECT id, original_delivery_id, replacement_delivery_id, notice_type "
            "FROM laboratory_optocoupler_report_notices "
            "WHERE original_report_id = :report_id AND notice_type IN ('superseded', 'recalled') "
            "ORDER BY id FOR UPDATE"
        ),
        {"report_id": report["id"]},
    ).mappings().all()
    notices_by_delivery = {}
    for notice in notices:
        notices_by_delivery.setdefault(notice["original_delivery_id"], []).append(notice)
    replacement_ids = sorted({
        notice["replacement_delivery_id"]
        for notice in notices
        if report["status"] == "superseded" and notice["replacement_delivery_id"] is not None
    })
    replacement_deliveries = []
    if replacement_ids:
        replacement_deliveries = connection.execute(
            text(
                "SELECT id, replaces_delivery_id FROM laboratory_optocoupler_report_deliveries "
                "WHERE id IN :delivery_ids ORDER BY id FOR UPDATE"
            ).bindparams(bindparam("delivery_ids", expanding=True)),
            {"delivery_ids": replacement_ids},
        ).mappings().all()
    replacements_by_id = {item["id"]: item for item in replacement_deliveries}
    notice_ids = []
    for delivery in deliveries:
        matches = [
            notice for notice in notices_by_delivery.get(delivery["id"], [])
            if notice["notice_type"] == report["status"]
        ]
        if len(matches) != 1:
            raise ValueError("Every original customer delivery requires exactly one matching report notice")
        notice = matches[0]
        if report["status"] == "superseded":
            replacement = replacements_by_id.get(notice["replacement_delivery_id"])
            if (
                notice["replacement_delivery_id"] is None
                or replacement is None
                or replacement["replaces_delivery_id"] != delivery["id"]
            ):
                raise ValueError("Supersession notice must reference the exact replacement delivery")
        if report["status"] == "recalled" and notice["replacement_delivery_id"] is not None:
            raise ValueError("Recall notice cannot contain a replacement delivery")
        notice_ids.append(notice["id"])

    follow_ups = connection.execute(
        text(
            "SELECT notice_id, event_type FROM laboratory_optocoupler_report_notice_follow_up_events "
            "WHERE notice_id IN :notice_ids ORDER BY notice_id, id FOR UPDATE"
        ).bindparams(bindparam("notice_ids", expanding=True)),
        {"notice_ids": notice_ids},
    ).mappings().all()
    events_by_notice = {}
    for event in follow_ups:
        events_by_notice.setdefault(event["notice_id"], []).append(event["event_type"])
    for notice_id in notice_ids:
        event_types = events_by_notice.get(notice_id, [])
        if not event_types or event_types[0] != "opened" or not any(
            event_type in {"acknowledged", "disputed"} for event_type in event_types
        ):
            raise ValueError("Every original customer recipient must acknowledge or dispute the report notice before complaint closure")


def _guard_laboratory_complaint_status_transition(mapper, connection, target):
    """Prevent direct ORM status changes from bypassing the complaint state machine."""
    state = inspect(target)
    history = state.attrs.status.history
    changed_fields = {
        attribute.key for attribute in state.attrs
        if attribute.history.has_changes()
    }
    if not history.has_changes():
        if changed_fields:
            raise ValueError("Complaint workflow fields may only change through a controlled status transition")
        return
    previous = history.deleted[0] if history.deleted else None
    current = target.status
    allowed = {
        "received": {"investigating"},
        "investigating": {"response_review"},
        "response_review": {"response_approved", "investigating"},
        "response_approved": {"response_sent"},
        "response_sent": {"closed"},
        "closed": {"received"},
    }
    if current not in allowed.get(previous, set()):
        raise ValueError("Laboratory complaint status transition is not permitted")
    allowed_fields = {
        ("received", "investigating"): {"status", "assigned_to"},
        ("investigating", "response_review"): {
            "status", "investigation_summary", "root_cause",
            "corrective_action", "proposed_response",
        },
        ("response_review", "response_approved"): {
            "status", "response_reviewed_by", "response_reviewed_at",
            "response_review_notes",
        },
        ("response_review", "investigating"): {
            "status", "response_reviewed_by", "response_reviewed_at",
            "response_review_notes",
        },
        ("response_approved", "response_sent"): {
            "status", "response_sent_by", "response_sent_at",
            "response_delivery_method", "response_evidence_reference",
        },
        ("response_sent", "closed"): {
            "status", "closure_notes", "closed_by", "closed_at",
        },
        ("closed", "received"): {
            "status", "assigned_to", "investigation_summary", "root_cause",
            "corrective_action", "proposed_response", "response_reviewed_by",
            "response_reviewed_at", "response_review_notes", "response_sent_by",
            "response_sent_at", "response_delivery_method",
            "response_evidence_reference", "closure_notes", "closed_by", "closed_at",
        },
    }
    unexpected = changed_fields - allowed_fields[(previous, current)]
    if unexpected:
        raise ValueError(
            "Complaint transition contains unrelated field changes: "
            + ", ".join(sorted(unexpected))
        )

    def required_text(value):
        return isinstance(value, str) and bool(value.strip())

    def aware(value):
        return value is not None and value.tzinfo is not None and value.utcoffset() is not None

    if previous == "received" and current == "investigating":
        if type(target.assigned_to) is not int or target.assigned_to <= 0 or target.assigned_to == target.created_by:
            raise ValueError("Complaint assignment requires an active investigator distinct from its registrar")
    elif current == "response_review":
        if (
            target.assigned_to is None
            or not required_text(target.investigation_summary)
            or not required_text(target.root_cause)
            or not required_text(target.corrective_action)
            or not required_text(target.proposed_response)
        ):
            raise ValueError("Complaint investigation must be complete before response review")
    elif previous == "response_review" and current in {"response_approved", "investigating"}:
        if (
            type(target.response_reviewed_by) is not int
            or target.response_reviewed_by <= 0
            or target.response_reviewed_by in {target.created_by, target.assigned_to}
            or not aware(target.response_reviewed_at)
            or not required_text(target.response_review_notes)
        ):
            raise ValueError("Complaint response decision requires an independent, timestamped review")
    elif current == "response_sent":
        if (
            type(target.response_sent_by) is not int
            or target.response_sent_by <= 0
            or not aware(target.response_sent_at)
            or target.response_sent_at > utcnow()
            or target.response_reviewed_at is None
            or target.response_reviewed_at > target.response_sent_at
            or target.response_delivery_method not in {"email", "customer_portal", "letter", "other"}
            or not required_text(target.response_evidence_reference)
        ):
            raise ValueError("Customer response dispatch requires a method, traceable evidence and timezone-aware timestamp")
    elif current == "closed":
        if (
            type(target.closed_by) is not int
            or target.closed_by <= 0
            or target.closed_by in {
                target.created_by, target.assigned_to,
                target.response_reviewed_by, target.response_sent_by,
            }
            or not aware(target.closed_at)
            or target.closed_at > utcnow()
            or target.response_sent_at is None
            or target.response_reviewed_at is None
            or target.response_reviewed_at > target.response_sent_at
            or target.response_sent_at > target.closed_at
            or not required_text(target.closure_notes)
        ):
            raise ValueError("Complaint closure requires an independent actor, timestamp and substantive notes")
        if connection is not None:
            _validate_complaint_closure_evidence(connection, target)
    elif previous == "closed" and current == "received":
        if any(getattr(target, field) is not None for field in (
            "assigned_to", "investigation_summary", "root_cause", "corrective_action",
            "proposed_response", "response_reviewed_by", "response_reviewed_at",
            "response_review_notes", "response_sent_by", "response_sent_at",
            "response_delivery_method", "response_evidence_reference",
            "closure_notes", "closed_by", "closed_at",
        )):
            raise ValueError("Reopened complaint must reset active-cycle fields while preserving its event history")




def _validate_complaint_event_insert(mapper, connection, target):
    """Keep the append-only complaint timeline aligned with its legal state transitions."""
    if type(target.complaint_id) is not int or target.complaint_id <= 0:
        raise ValueError("Complaint event requires a positive complaint identifier")
    if type(target.actor_user_id) is not int or target.actor_user_id <= 0:
        raise ValueError("Complaint event requires a positive actor identifier")
    if not isinstance(target.notes, str) or not target.notes.strip():
        raise ValueError("Complaint event requires substantive notes")
    if target.occurred_at is None:
        target.occurred_at = utcnow()
    if target.occurred_at.tzinfo is None or target.occurred_at.utcoffset() is None:
        raise ValueError("Complaint event timestamp must be timezone-aware")
    if target.occurred_at > utcnow():
        raise ValueError("Complaint event timestamp cannot be in the future")

    transitions = {
        "received": ("", "received"),
        "assigned": ("received", "investigating"),
        "investigation_submitted": ("investigating", "response_review"),
        "response_approved": ("response_review", "response_approved"),
        "response_rejected": ("response_review", "investigating"),
        "response_sent": ("response_approved", "response_sent"),
        "closed": ("response_sent", "closed"),
        "reopened": ("closed", "received"),
    }
    if target.action == "nonconformity_linked":
        if target.from_status not in {
            "received", "investigating", "response_review",
            "response_approved", "response_sent",
        } or target.to_status != target.from_status:
            raise ValueError("Complaint nonconformity-link event must preserve the current complaint status")
    else:
        expected = transitions.get(target.action)
        if expected is None or (target.from_status, target.to_status) != expected:
            raise ValueError("Complaint event action does not match a permitted state transition")

    # Serialize timeline appends on the owning complaint row so concurrent
    # writers cannot both validate against the same stale latest event.
    connection.execute(
        text(
            "SELECT id FROM laboratory_complaints "
            "WHERE id = :complaint_id FOR UPDATE"
        ),
        {"complaint_id": target.complaint_id},
    )
    rows = connection.execute(
        text(
            "SELECT action, to_status, occurred_at "
            "FROM laboratory_complaint_events "
            "WHERE complaint_id = :complaint_id ORDER BY occurred_at, id"
        ),
        {"complaint_id": target.complaint_id},
    ).mappings().all()
    if not rows:
        if target.action != "received":
            raise ValueError("Complaint event history must begin with the received event")
        return
    if target.action == "received":
        raise ValueError("Complaint received event can only be recorded once")
    latest = rows[-1]
    if target.from_status != latest["to_status"]:
        raise ValueError("Complaint event must continue from the latest recorded complaint status")
    previous_at = latest["occurred_at"]
    if previous_at is not None and previous_at.tzinfo is None:
        previous_at = previous_at.replace(tzinfo=timezone.utc)
    if previous_at is not None and target.occurred_at < previous_at:
        raise ValueError("Complaint events must follow their recorded timeline")


def _block_laboratory_complaint_delete(mapper, connection, target):
    raise ValueError("Laboratory complaint records are controlled quality records and cannot be deleted")


def _block_complaint_event_mutation(mapper, connection, target):
    raise ValueError("Laboratory complaint events are append-only and cannot be modified")


def _block_complaint_event_delete(mapper, connection, target):
    raise ValueError("Laboratory complaint events are append-only and cannot be deleted")


event.listen(LaboratoryComplaint, "before_insert", _validate_laboratory_complaint_insert)
event.listen(LaboratoryComplaint, "before_update", _guard_laboratory_complaint_status_transition)
event.listen(LaboratoryComplaint, "before_delete", _block_laboratory_complaint_delete)
event.listen(LaboratoryComplaintEvent, "before_insert", _validate_complaint_event_insert)
event.listen(LaboratoryComplaintEvent, "before_update", _block_complaint_event_mutation)
event.listen(LaboratoryComplaintEvent, "before_delete", _block_complaint_event_delete)


def _validate_complaint_nonconformity_link_insert(mapper, connection, target):
    """Validate complaint/NCR linkage even when a caller bypasses the API route."""
    for field in ("complaint_id", "nonconformity_id", "linked_by"):
        value = getattr(target, field)
        if type(value) is not int or value <= 0:
            raise ValueError("Complaint nonconformity link identifiers must be positive integers")
    if len((target.linkage_reason or "").strip()) < 5:
        raise ValueError("Complaint nonconformity link requires a traceable reason")
    if target.linked_at is None:
        target.linked_at = utcnow()
    if target.linked_at.tzinfo is None or target.linked_at.utcoffset() is None:
        raise ValueError("Complaint nonconformity link timestamp must be timezone-aware")
    if target.linked_at > utcnow():
        raise ValueError("Complaint nonconformity link timestamp cannot be in the future")
    # Match complaint closure lock order: complaint first, then its NCR.
    # This prevents a concurrent link insert from racing the closure evidence query.
    connection.execute(
        text("SELECT id FROM laboratory_complaints WHERE id = :id FOR UPDATE"),
        {"id": target.complaint_id},
    )
    connection.execute(
        text("SELECT id FROM nonconformities WHERE id = :id FOR UPDATE"),
        {"id": target.nonconformity_id},
    )
    lineage = connection.execute(
        text(
            "SELECT c.status AS complaint_status, c.sample_id AS complaint_sample_id, "
            "n.sample_id AS nonconformity_sample_id "
            "FROM laboratory_complaints c "
            "JOIN nonconformities n ON n.id = :nonconformity_id "
            "WHERE c.id = :complaint_id"
        ),
        {
            "complaint_id": target.complaint_id,
            "nonconformity_id": target.nonconformity_id,
        },
    ).mappings().first()
    if lineage is None:
        raise ValueError("Complaint and nonconformity must both exist before they can be linked")
    if lineage["complaint_status"] == "closed":
        raise ValueError("A closed complaint cannot be linked to another nonconformity")
    if (
        lineage["complaint_sample_id"] is not None
        and lineage["complaint_sample_id"] != lineage["nonconformity_sample_id"]
    ):
        raise ValueError("Complaint and nonconformity sample identities must match")


def _block_complaint_nonconformity_link_mutation(mapper, connection, target):
    raise ValueError("Laboratory complaint-nonconformity links are append-only and cannot be modified")


def _block_complaint_nonconformity_link_delete(mapper, connection, target):
    raise ValueError("Laboratory complaint-nonconformity links are append-only and cannot be deleted")


event.listen(LaboratoryComplaintNonconformity, "before_update", _block_complaint_nonconformity_link_mutation)
event.listen(LaboratoryComplaintNonconformity, "before_delete", _block_complaint_nonconformity_link_delete)
event.listen(LaboratoryComplaintNonconformity, "before_insert", _validate_complaint_nonconformity_link_insert)
