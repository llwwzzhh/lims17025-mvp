"""Independent laboratory customer complaint and appeal workflow."""
from datetime import datetime, timezone
import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import Customer, Sample, TestTask
from app.models.identity import User
from app.models.quality import CAPAAction, Nonconformity, Report
from app.models.laboratory_complaints import LaboratoryComplaint, LaboratoryComplaintEvent, LaboratoryComplaintNonconformity
from app.models.optocoupler import LaboratoryOptocouplerReport, LaboratoryOptocouplerReportDelivery, LaboratoryOptocouplerReportArtifact, LaboratoryOptocouplerReportNotice, LaboratoryOptocouplerReportNoticeFollowUpEvent, LaboratoryOptocouplerReportDisputeQualityLink

router = APIRouter(prefix="/api/laboratory", tags=["independent laboratory complaints"])


async def _load_complete_complaint_rows(db: AsyncSession, query, batch_size: int = 500):
    """Load the full complaint register in bounded, stable batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)


def _clean_required(value: str) -> str:
    value = value.strip()
    if not value:
        raise ValueError("This field cannot be blank")
    return value


class ComplaintCreate(BaseModel):
    complaint_code: str = Field(min_length=1, max_length=80)
    customer_id: int = Field(gt=0)
    sample_id: int | None = Field(default=None, gt=0)
    report_id: int | None = Field(default=None, gt=0)
    laboratory_report_id: int | None = Field(default=None, gt=0)
    source: str = Field(pattern="^(customer|regulatory|other)$")
    subject: str = Field(min_length=1, max_length=240)
    description: str = Field(min_length=5, max_length=8000)
    received_at: datetime

    @field_validator("complaint_code", "subject", "description", mode="before")
    @classmethod
    def trim_text(cls, value):
        return _clean_required(value) if isinstance(value, str) else value

    @field_validator("customer_id", "sample_id", "report_id", "laboratory_report_id", mode="before")
    @classmethod
    def reject_boolean_identifiers(cls, value):
        if isinstance(value, bool):
            raise ValueError("Complaint linked identifiers must be integer values, not booleans")
        return value

    @field_validator("received_at")
    @classmethod
    def complaint_received_at_not_in_future(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Complaint received time must be timezone-aware")
        normalized = value.astimezone(timezone.utc)
        if normalized > datetime.now(timezone.utc):
            raise ValueError("Complaint received time cannot be in the future")
        return value

    @model_validator(mode="after")
    def one_report_reference(self):
        if self.report_id is not None and self.laboratory_report_id is not None:
            raise ValueError("Select either a general LIMS report or an optocoupler laboratory report")
        return self


class ComplaintNonconformityLinkCreate(BaseModel):
    nonconformity_id: int = Field(gt=0)
    linkage_reason: str = Field(min_length=5, max_length=4000)

    @field_validator("nonconformity_id", mode="before")
    @classmethod
    def reject_boolean_identifier(cls, value):
        if isinstance(value, bool):
            raise ValueError("nonconformity_id must be an integer, not a boolean")
        return value

    @field_validator("linkage_reason", mode="before")
    @classmethod
    def trim_reason(cls, value):
        return _clean_required(value) if isinstance(value, str) else value


class ComplaintNonconformityLinkView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    complaint_id: int
    nonconformity_id: int
    linkage_reason: str
    linked_by: int
    linked_at: datetime


class ComplaintAssign(BaseModel):
    assigned_to: int = Field(gt=0)
    assignment_notes: str = Field(min_length=1, max_length=4000)

    @field_validator("assigned_to", mode="before")
    @classmethod
    def reject_boolean_assignee(cls, value):
        if isinstance(value, bool):
            raise ValueError("assigned_to must be an integer user ID, not a boolean")
        return value

    @field_validator("assignment_notes", mode="before")
    @classmethod
    def trim_notes(cls, value):
        return _clean_required(value) if isinstance(value, str) else value


class ComplaintInvestigation(BaseModel):
    investigation_summary: str = Field(min_length=5, max_length=8000)
    root_cause: str = Field(min_length=3, max_length=8000)
    corrective_action: str = Field(min_length=3, max_length=8000)
    proposed_response: str = Field(min_length=5, max_length=8000)

    @field_validator("investigation_summary", "root_cause", "corrective_action", "proposed_response", mode="before")
    @classmethod
    def trim_text(cls, value):
        return _clean_required(value) if isinstance(value, str) else value


class ComplaintResponseReview(BaseModel):
    decision: str = Field(pattern="^(approved|rejected)$")
    review_notes: str = Field(min_length=1, max_length=4000)

    @field_validator("review_notes", mode="before")
    @classmethod
    def trim_notes(cls, value):
        return _clean_required(value) if isinstance(value, str) else value


class ComplaintResponseDispatch(BaseModel):
    delivery_method: str = Field(pattern="^(email|customer_portal|letter|other)$")
    evidence_reference: str = Field(min_length=1, max_length=500)
    dispatch_notes: str = Field(min_length=1, max_length=2000)

    @field_validator("evidence_reference", "dispatch_notes", mode="before")
    @classmethod
    def trim_text(cls, value):
        return _clean_required(value) if isinstance(value, str) else value


class ComplaintReopen(BaseModel):
    reason: str = Field(min_length=10, max_length=4000)

    @field_validator("reason", mode="before")
    @classmethod
    def trim_reason(cls, value):
        return _clean_required(value) if isinstance(value, str) else value


class ComplaintClosure(BaseModel):
    closure_notes: str = Field(min_length=5, max_length=4000)

    @field_validator("closure_notes", mode="before")
    @classmethod
    def trim_notes(cls, value):
        return _clean_required(value) if isinstance(value, str) else value


class ComplaintView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    complaint_code: str
    customer_id: int
    sample_id: int | None
    report_id: int | None
    laboratory_report_id: int | None
    source: str
    subject: str
    description: str
    received_at: datetime
    status: str
    assigned_to: int | None
    investigation_summary: str | None
    root_cause: str | None
    corrective_action: str | None
    proposed_response: str | None
    response_reviewed_by: int | None
    response_reviewed_at: datetime | None
    response_review_notes: str | None
    response_sent_by: int | None
    response_sent_at: datetime | None
    response_delivery_method: str | None
    response_evidence_reference: str | None
    closure_notes: str | None
    closed_by: int | None
    closed_at: datetime | None
    created_by: int
    created_at: datetime


class ComplaintEventView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    complaint_id: int
    action: str
    from_status: str | None
    to_status: str
    notes: str
    actor_user_id: int
    occurred_at: datetime


def _check_investigation_assignment(*, status: str, created_by: int, assigned_to: int | None, actor_id: int) -> None:
    if status != "investigating" or assigned_to is None:
        raise HTTPException(409, "Complaint must be assigned before investigation")
    if actor_id != assigned_to:
        raise HTTPException(403, "Only the assigned investigator may submit the investigation")
    if actor_id == created_by:
        raise HTTPException(403, "Complaint registrar cannot investigate the same complaint")


def _check_response_review(*, status: str, created_by: int, assigned_to: int | None, actor_id: int) -> None:
    if status != "response_review":
        raise HTTPException(409, "Investigation must be completed before response review")
    if actor_id in {created_by, assigned_to}:
        raise HTTPException(403, "Response reviewer must be independent of complaint registrar and investigator")


def _check_response_dispatch(*, status: str) -> None:
    if status != "response_approved":
        raise HTTPException(409, "Only an approved response may be sent to the customer")


def _check_complaint_closure(*, status: str, created_by: int, assigned_to: int | None, reviewed_by: int | None, sent_by: int | None, actor_id: int) -> None:
    if status != "response_sent":
        raise HTTPException(409, "Customer response must be sent before complaint closure")
    if actor_id in {created_by, assigned_to, reviewed_by, sent_by}:
        raise HTTPException(403, "Complaint closure requires an independent person")


def _complaint_nonconformity_link_event_notes(*, link_id: int, nonconformity_id: int, nc_code: str, linkage_reason: str) -> str:
    """Serialize immutable relationship details for the complaint event history."""
    return json.dumps({
        "link_id": link_id,
        "nonconformity_id": nonconformity_id,
        "nc_code": nc_code,
        "linkage_reason": linkage_reason,
    }, ensure_ascii=False)


def _is_duplicate_complaint_nonconformity_link_error(exc: IntegrityError) -> bool:
    """Recognize only the named relationship uniqueness violation across DB drivers."""
    pending = [getattr(exc, "orig", None)]
    seen = set()
    while pending:
        error = pending.pop()
        if error is None or id(error) in seen:
            continue
        seen.add(id(error))
        diag = getattr(error, "diag", None)
        if getattr(diag, "constraint_name", None) == "uq_lab_complaint_nonconformity":
            return True
        if "uq_lab_complaint_nonconformity" in str(error):
            return True
        pending.extend((getattr(error, "__cause__", None), getattr(error, "__context__", None)))
    return False


def _closed_cycle_snapshot(item: LaboratoryComplaint) -> dict[str, Any]:
    """Capture every mutable workflow field before a complaint is reopened."""
    return {
        "assigned_to": item.assigned_to,
        "investigation_summary": item.investigation_summary,
        "root_cause": item.root_cause,
        "corrective_action": item.corrective_action,
        "proposed_response": item.proposed_response,
        "response_reviewed_by": item.response_reviewed_by,
        "response_reviewed_at": item.response_reviewed_at.isoformat() if item.response_reviewed_at else None,
        "response_review_notes": item.response_review_notes,
        "response_sent_by": item.response_sent_by,
        "response_sent_at": item.response_sent_at.isoformat() if item.response_sent_at else None,
        "response_delivery_method": item.response_delivery_method,
        "response_evidence_reference": item.response_evidence_reference,
        "closure_notes": item.closure_notes,
        "closed_by": item.closed_by,
        "closed_at": item.closed_at.isoformat() if item.closed_at else None,
    }


def _check_complaint_reopen(*, status: str, created_by: int, assigned_to: int | None, reviewed_by: int | None, sent_by: int | None, closed_by: int | None, actor_id: int) -> None:
    if status != "closed":
        raise HTTPException(409, "Only a closed complaint can be reopened")
    if actor_id in {created_by, assigned_to, reviewed_by, sent_by, closed_by}:
        raise HTTPException(403, "Complaint reopening requires an independent quality authority")


def _check_linked_nonconformities_closed(statuses: list[str]) -> None:
    open_count = sum(item_status != "closed" for item_status in statuses)
    if open_count:
        raise HTTPException(409, f"Complaint cannot close while {open_count} linked nonconformity record(s) remain open")


def _check_linked_nonconformity_effectiveness(nonconformities: list) -> None:
    """Require documented, independent, passed CAPA effectiveness before complaint closure."""
    for nc in nonconformities:
        if nc.status != "closed":
            continue
        if (
            nc.effectiveness_outcome != "passed"
            or not (nc.effectiveness_check or "").strip()
            or not (nc.effectiveness_evidence_reference or "").strip()
            or nc.effectiveness_verified_by is None
            or nc.effectiveness_verified_at is None
        ):
            raise HTTPException(
                409,
                f"Linked nonconformity {nc.nc_code} lacks a passed effectiveness verification with evidence",
            )
        if nc.effectiveness_verified_by in {nc.created_by, nc.owner_id}:
            raise HTTPException(
                409,
                f"Linked nonconformity {nc.nc_code} effectiveness verification is not independent",
            )



def _check_customer_dispute_quality_closure(
    *,
    complaint_id: int,
    disputed_event_ids: list[int],
    links_by_event: dict[int, Any],
    nonconformities_by_id: dict[int, Any],
    capas_by_id: dict[int, Any],
) -> None:
    """A disputed replacement notice cannot close outside its fully verified quality trail."""
    for event_id in disputed_event_ids:
        link = links_by_event.get(event_id)
        if link is None:
            raise HTTPException(
                409,
                f"Customer dispute event {event_id} has no complaint/NCR quality linkage; complaint closure is blocked",
            )
        if link.complaint_id != complaint_id:
            # Another complaint owns this dispute event; it must not block this complaint's cycle.
            continue
        if link.nonconformity_id is None:
            raise HTTPException(
                409,
                f"Customer dispute event {event_id} has no linked nonconformity; quality assessment is required before closure",
            )
        nc = nonconformities_by_id.get(link.nonconformity_id)
        if nc is None:
            raise HTTPException(409, "Linked customer-dispute nonconformity is missing")
        _check_linked_nonconformities_closed([nc.status])
        _check_linked_nonconformity_effectiveness([nc])
        if link.capa_action_id is not None:
            capa = capas_by_id.get(link.capa_action_id)
            if capa is None or capa.nonconformity_id != nc.id:
                raise HTTPException(409, "Linked customer-dispute CAPA is missing or belongs to another nonconformity")
            if (
                capa.status != "verified"
                or capa.verification_outcome != "effective"
                or not (capa.verification_evidence or "").strip()
                or not (capa.verification_notes or "").strip()
                or capa.verified_by is None
                or capa.verified_at is None
                or capa.verified_by in {capa.proposed_by, capa.owner_id, capa.implemented_by}
            ):
                raise HTTPException(
                    409,
                    f"CAPA action {capa.id} has not passed independent effectiveness verification",
                )



def _locked_report_series_notices_query(report_code: str):
    """Lock every supersession/recall notice in a report-code series before dispute closure."""
    return (
        select(LaboratoryOptocouplerReportNotice)
        .join(
            LaboratoryOptocouplerReport,
            or_(
                and_(
                    LaboratoryOptocouplerReportNotice.notice_type == "superseded",
                    LaboratoryOptocouplerReport.id
                    == LaboratoryOptocouplerReportNotice.replacement_report_id,
                ),
                and_(
                    LaboratoryOptocouplerReportNotice.notice_type == "recalled",
                    LaboratoryOptocouplerReport.id
                    == LaboratoryOptocouplerReportNotice.original_report_id,
                ),
            ),
        )
        .where(
            LaboratoryOptocouplerReportNotice.notice_type.in_(("superseded", "recalled")),
            LaboratoryOptocouplerReport.report_code == report_code,
        )
        .order_by(LaboratoryOptocouplerReportNotice.id)
        .with_for_update(of=LaboratoryOptocouplerReportNotice)
    )


def _disputed_report_series_events_statement(*, report_code: str):
    """Load disputes for every version in the complaint's report-code lineage."""
    return (
        select(LaboratoryOptocouplerReportNoticeFollowUpEvent)
        .join(
            LaboratoryOptocouplerReportNotice,
            LaboratoryOptocouplerReportNotice.id
            == LaboratoryOptocouplerReportNoticeFollowUpEvent.notice_id,
        )
        .join(
            LaboratoryOptocouplerReport,
            or_(
                and_(
                    LaboratoryOptocouplerReportNotice.notice_type == "superseded",
                    LaboratoryOptocouplerReport.id
                    == LaboratoryOptocouplerReportNotice.replacement_report_id,
                ),
                and_(
                    LaboratoryOptocouplerReportNotice.notice_type == "recalled",
                    LaboratoryOptocouplerReport.id
                    == LaboratoryOptocouplerReportNotice.original_report_id,
                ),
            ),
        )
        .where(
            LaboratoryOptocouplerReportNotice.notice_type.in_(("superseded", "recalled")),
            LaboratoryOptocouplerReportNoticeFollowUpEvent.event_type == "disputed",
            LaboratoryOptocouplerReport.report_code == report_code,
        )
        .order_by(LaboratoryOptocouplerReportNoticeFollowUpEvent.id)
        .with_for_update()
    )


def _locked_active_complaint_assignee_query(user_id: int):
    """Lock the investigator account while checking assignment eligibility."""
    return select(User).where(User.id == user_id).with_for_update()


def _locked_complaint_nonconformities_query(complaint_id: int):
    """Lock linked NCRs in primary-key order for concurrent complaint closures."""
    return (
        select(Nonconformity)
        .join(
            LaboratoryComplaintNonconformity,
            LaboratoryComplaintNonconformity.nonconformity_id == Nonconformity.id,
        )
        .where(LaboratoryComplaintNonconformity.complaint_id == complaint_id)
        .order_by(Nonconformity.id)
        .with_for_update()
    )


def _locked_report_deliveries_for_closure_query(report_id: int):
    """Lock the original customer delivery ledger before checking recall closure."""
    return (
        select(LaboratoryOptocouplerReportDelivery)
        .where(LaboratoryOptocouplerReportDelivery.report_id == report_id)
        .order_by(LaboratoryOptocouplerReportDelivery.id)
        .with_for_update()
    )


def _locked_replacement_deliveries_for_closure_query(delivery_ids: list[int]):
    """Lock exact replacement deliveries referenced by supersession notices."""
    return (
        select(LaboratoryOptocouplerReportDelivery)
        .where(LaboratoryOptocouplerReportDelivery.id.in_(delivery_ids))
        .order_by(LaboratoryOptocouplerReportDelivery.id)
        .with_for_update()
    )


def _locked_report_notices_for_closure_query(report_id: int, delivery_ids: list[int]):
    """Lock all notices for the original deliveries in stable order during closure."""
    return (
        select(LaboratoryOptocouplerReportNotice)
        .where(
            LaboratoryOptocouplerReportNotice.original_report_id == report_id,
            LaboratoryOptocouplerReportNotice.original_delivery_id.in_(delivery_ids),
        )
        .order_by(LaboratoryOptocouplerReportNotice.id)
        .with_for_update()
    )


def _locked_notice_follow_up_events_query(notice_ids: list[int]):
    """Lock every customer response event for notices considered at complaint closure."""
    return (
        select(LaboratoryOptocouplerReportNoticeFollowUpEvent)
        .where(LaboratoryOptocouplerReportNoticeFollowUpEvent.notice_id.in_(notice_ids))
        .order_by(
            LaboratoryOptocouplerReportNoticeFollowUpEvent.notice_id,
            LaboratoryOptocouplerReportNoticeFollowUpEvent.id,
        )
        .with_for_update()
    )


def _locked_dispute_quality_links_query(event_ids: list[int]):
    return (
        select(LaboratoryOptocouplerReportDisputeQualityLink)
        .where(LaboratoryOptocouplerReportDisputeQualityLink.follow_up_event_id.in_(event_ids))
        .order_by(LaboratoryOptocouplerReportDisputeQualityLink.id)
        .with_for_update()
    )


def _locked_dispute_nonconformities_query(nonconformity_ids: set[int]):
    return (
        select(Nonconformity)
        .where(Nonconformity.id.in_(nonconformity_ids))
        .order_by(Nonconformity.id)
        .with_for_update()
    )


def _locked_dispute_capa_actions_query(capa_ids: set[int]):
    return (
        select(CAPAAction)
        .where(CAPAAction.id.in_(capa_ids))
        .order_by(CAPAAction.id)
        .with_for_update()
    )


def _check_optocoupler_report_customer(*, content: Any, customer_id: int) -> None:
    customer_snapshot = content.get("customer") if isinstance(content, dict) else None
    report_customer_id = customer_snapshot.get("id") if isinstance(customer_snapshot, dict) else None
    if not isinstance(report_customer_id, int) or isinstance(report_customer_id, bool) or report_customer_id != customer_id:
        raise HTTPException(422, "Optocoupler report must contain a valid customer snapshot matching the selected customer")


def _check_nonconformity_sample_consistency(*, complaint_sample_id: int | None, nonconformity_sample_id: int | None) -> None:
    if complaint_sample_id is not None and nonconformity_sample_id != complaint_sample_id:
        raise HTTPException(422, "Linked nonconformity sample must match the complaint sample")


def _check_recalled_report_closure(
    *, report_status: str, deliveries: list, notices: list,
    follow_up_events: list | None = None,
) -> None:
    """Require every original recipient to receive a traceable recall notice and respond."""
    if report_status != "recalled":
        return
    if not deliveries:
        raise HTTPException(409, "Recalled report has no delivery history; closure is blocked pending traceability review")
    delivery_ids = {item.id for item in deliveries}
    recalled_notices = {
        item.original_delivery_id: item
        for item in notices
        if item.notice_type == "recalled"
        and item.replacement_report_id is None
        and item.replacement_delivery_id is None
    }
    missing = delivery_ids - set(recalled_notices)
    if missing:
        raise HTTPException(409, f"Recall notice is missing for {len(missing)} original delivery record(s)")
    events_by_notice: dict[int, list[Any]] = {}
    for event in follow_up_events or []:
        events_by_notice.setdefault(event.notice_id, []).append(event)
    for delivery_id in sorted(delivery_ids):
        notice = recalled_notices[delivery_id]
        events = events_by_notice.get(notice.id, [])
        event_types = [event.event_type for event in events]
        if not event_types or event_types[0] != "opened":
            raise HTTPException(409, f"Recall notice for delivery {delivery_id} has no opened customer-response tracking record")
        if not any(event_type in {"acknowledged", "disputed"} for event_type in event_types):
            raise HTTPException(409, f"Recall notice for delivery {delivery_id} has no customer acknowledgement or recorded dispute")


def _check_superseded_report_closure(
    *, report_status: str, deliveries: list, notices: list,
    replacement_deliveries: list | None = None,
    follow_up_events: list | None = None,
) -> None:
    """Require an exact replacement-delivery lineage, notice and customer response per recipient."""
    if report_status != "superseded":
        return
    if not deliveries:
        raise HTTPException(409, "Superseded report has no delivery history; closure is blocked pending traceability review")
    delivery_ids = {item.id for item in deliveries}
    notified_ids = {
        item.original_delivery_id for item in notices
        if item.notice_type == "superseded"
    }
    missing = delivery_ids - notified_ids
    if missing:
        raise HTTPException(409, f"Customer supersession notice is missing for {len(missing)} original delivery record(s)")
    replacement_by_id = {item.id: item for item in (replacement_deliveries or [])}
    events_by_notice: dict[int, list[Any]] = {}
    for event in follow_up_events or []:
        events_by_notice.setdefault(event.notice_id, []).append(event)
    for delivery in deliveries:
        notice = next((
            item for item in notices
            if item.notice_type == "superseded"
            and item.original_delivery_id == delivery.id
        ), None)
        replacement = replacement_by_id.get(notice.replacement_delivery_id) if notice is not None else None
        if (
            notice is None
            or notice.replacement_delivery_id is None
            or replacement is None
            or replacement.replaces_delivery_id != delivery.id
        ):
            raise HTTPException(409, "Every original delivery must be linked to its exact replacement report delivery before complaint closure")
        events = events_by_notice.get(notice.id, [])
        event_types = [event.event_type for event in events]
        if not event_types or event_types[0] != "opened":
            raise HTTPException(409, f"Supersession notice for delivery {delivery.id} has no opened customer-response tracking record")
        if not any(event_type in {"acknowledged", "disputed"} for event_type in event_types):
            raise HTTPException(409, f"Supersession notice for delivery {delivery.id} has no customer acknowledgement or recorded dispute")


def _check_complaint_report_dispute_eligibility(status: str) -> None:
    """Allow disputes against issued reports, including those later superseded or recalled."""
    if status not in {"approved", "superseded", "recalled"}:
        raise HTTPException(
            409,
            "Only issued, superseded, or recalled optocoupler laboratory reports can be disputed",
        )


def _complaint_report_delivery_snapshot(
    delivery: LaboratoryOptocouplerReportDelivery,
    artifact: LaboratoryOptocouplerReportArtifact | None,
) -> dict[str, Any]:
    """Preserve the exact customer-delivery and issued-PDF provenance at complaint intake."""
    return {
        "delivery_id": delivery.id,
        "report_id": delivery.report_id,
        "channel": delivery.channel,
        "recipient_name": delivery.recipient_name,
        "recipient_email": delivery.recipient_email,
        "delivered_at": delivery.delivered_at.isoformat() if delivery.delivered_at else None,
        "evidence_reference": delivery.evidence_reference,
        "delivered_by": delivery.delivered_by,
        "artifact_id": artifact.id if artifact is not None else None,
        "artifact_snapshot_sha256": artifact.snapshot_sha256 if artifact is not None else None,
        "artifact_pdf_sha256": artifact.pdf_sha256 if artifact is not None else None,
    }



def _complaint_report_delivery_snapshots(
    deliveries: list[LaboratoryOptocouplerReportDelivery],
    artifacts: list[LaboratoryOptocouplerReportArtifact],
) -> list[dict[str, Any]]:
    """Capture every customer delivery so repeat/resend recipients cannot be hidden."""
    artifacts_by_delivery = {item.delivery_id: item for item in artifacts}
    return [
        _complaint_report_delivery_snapshot(delivery, artifacts_by_delivery.get(delivery.id))
        for delivery in sorted(
            deliveries,
            key=lambda item: (item.delivered_at or datetime.min.replace(tzinfo=timezone.utc), item.id),
        )
    ]


def _complaint_event_audit_details(
    item: LaboratoryComplaint, from_status: str, notes: str,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "complaint_code": item.complaint_code,
        "from_status": from_status,
        "to_status": item.status,
        "notes": notes,
        **(extra or {}),
    }


def _complaint_reopen_audit_details(reason: str, previous_cycle: dict[str, Any]) -> dict[str, Any]:
    """Keep the reopen reason and prior closed-cycle snapshot as structured audit data."""
    return {
        "reopen_reason": reason,
        "previous_closed_cycle": previous_cycle,
    }

def _customer_dispute_closure_audit_snapshot(events: list[Any], links_by_event: dict[int, Any], nonconformities_by_id: dict[int, Any], capas_by_id: dict[int, Any]) -> dict[str, Any]:
    """Freeze the disputed notice and verified quality chain relied on at closure."""
    rows = []
    for event in sorted(events, key=lambda item: item.id):
        link = links_by_event.get(event.id)
        nc = nonconformities_by_id.get(link.nonconformity_id) if link and link.nonconformity_id else None
        capa = capas_by_id.get(link.capa_action_id) if link and link.capa_action_id else None
        rows.append({
            "follow_up_event_id": event.id,
            "notice_id": event.notice_id,
            "event_type": event.event_type,
            "event_notes": getattr(event, "notes", None),
            "event_at": event.created_at.isoformat() if getattr(event, "created_at", None) else None,
            "quality_link_id": getattr(link, "id", None),
            "complaint_id": getattr(link, "complaint_id", None),
            "nonconformity_id": getattr(nc, "id", None),
            "nonconformity_code": getattr(nc, "nc_code", None),
            "nonconformity_status": getattr(nc, "status", None),
            "nonconformity_effectiveness_outcome": getattr(nc, "effectiveness_outcome", None),
            "capa_action_id": getattr(capa, "id", None),
            "capa_status": getattr(capa, "status", None),
            "capa_verification_outcome": getattr(capa, "verification_outcome", None),
            "capa_verification_evidence": getattr(capa, "verification_evidence", None),
            "capa_verified_by": getattr(capa, "verified_by", None),
            "capa_verified_at": capa.verified_at.isoformat() if capa and getattr(capa, "verified_at", None) else None,
        })
    return {"disputed_event_count": len(rows), "disputed_quality_chain": rows}


def _complaint_closure_audit_details(
    item: LaboratoryComplaint, linked_ncs: list[Any],
    linked_report: LaboratoryOptocouplerReport | None,
    dispute_snapshot: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Capture the quality records and report state relied on for complaint closure."""
    return {
        "complaint_code": item.complaint_code,
        "laboratory_report_id": linked_report.id if linked_report is not None else None,
        "laboratory_report_code": linked_report.report_code if linked_report is not None else None,
        "laboratory_report_status": linked_report.status if linked_report is not None else None,
        "linked_nonconformity_ids": [nc.id for nc in linked_ncs],
        "linked_nonconformity_codes": [nc.nc_code for nc in linked_ncs],
        "closed_by": item.closed_by,
        "closed_at": item.closed_at.isoformat() if item.closed_at else None,
        "closure_notes": item.closure_notes,
        "customer_dispute_closure": dispute_snapshot or {"disputed_event_count": 0, "disputed_quality_chain": []},
    }

async def _event(db: AsyncSession, item: LaboratoryComplaint, actor_id: int, action: str, from_status: str, notes: str, audit_details: dict[str, Any] | None = None) -> None:
    db.add(LaboratoryComplaintEvent(
        complaint_id=item.id, action=action, from_status=from_status,
        to_status=item.status, notes=notes, actor_user_id=actor_id,
    ))
    await write_audit(
        db, actor_user_id=actor_id, action=f"laboratory.complaint.{action}",
        entity_type="laboratory_complaint", entity_id=str(item.id),
        details=_complaint_event_audit_details(item, from_status, notes, audit_details),
    )


@router.post("/complaints", response_model=ComplaintView, status_code=201)
async def create_complaint(
    payload: ComplaintCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.complaints.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.scalar(select(LaboratoryComplaint.id).where(LaboratoryComplaint.complaint_code == payload.complaint_code)):
        raise HTTPException(409, "Complaint code already exists")
    customer = await db.get(Customer, payload.customer_id)
    if customer is None:
        raise HTTPException(404, "Customer not found")
    if payload.sample_id is not None:
        sample = await db.get(Sample, payload.sample_id)
        if sample is None or sample.customer_id != payload.customer_id:
            raise HTTPException(422, "Complaint sample must belong to the selected customer")
    related_sample_id = payload.sample_id
    if payload.report_id is not None:
        report = await db.get(Report, payload.report_id)
        if report is None:
            raise HTTPException(404, "Related report not found")
        task = await db.get(TestTask, report.task_id)
        sample = await db.get(Sample, task.sample_id) if task else None
        if sample is None or sample.customer_id != payload.customer_id:
            raise HTTPException(422, "Related report must belong to the selected customer")
        if related_sample_id is not None and related_sample_id != sample.id:
            raise HTTPException(422, "Selected sample does not match the related report")
        related_sample_id = sample.id
    if payload.laboratory_report_id is not None:
        report = await db.get(LaboratoryOptocouplerReport, payload.laboratory_report_id, with_for_update=True)
        if report is None:
            raise HTTPException(404, "Related optocoupler laboratory report not found")
        _check_optocoupler_report_customer(content=report.content, customer_id=payload.customer_id)
        _check_complaint_report_dispute_eligibility(report.status)
        deliveries = list((await db.scalars(
            select(LaboratoryOptocouplerReportDelivery).where(
                LaboratoryOptocouplerReportDelivery.report_id == report.id
            ).order_by(
                LaboratoryOptocouplerReportDelivery.delivered_at,
                LaboratoryOptocouplerReportDelivery.id,
            ).with_for_update()
        )).all())
        if not deliveries:
            raise HTTPException(409, "The optocoupler report must have a recorded customer delivery before a dispute can be registered")
        delivery_artifacts = list((await db.scalars(
            select(LaboratoryOptocouplerReportArtifact).where(
                LaboratoryOptocouplerReportArtifact.report_id == report.id,
                LaboratoryOptocouplerReportArtifact.delivery_id.in_([item.id for item in deliveries]),
            ).order_by(LaboratoryOptocouplerReportArtifact.id).with_for_update()
        )).all())
        delivery_snapshots = _complaint_report_delivery_snapshots(deliveries, delivery_artifacts)
        if related_sample_id is not None and related_sample_id != report.sample_id:
            raise HTTPException(422, "Selected sample does not match the optocoupler report")
        related_sample_id = report.sample_id
    item_data = payload.model_dump()
    item_data["sample_id"] = related_sample_id
    item = LaboratoryComplaint(**item_data, created_by=actor.id, status="received")
    db.add(item)
    await db.flush()
    await _event(
        db, item, actor.id, "received", "", "Complaint registered",
        audit_details={
            "customer_id": payload.customer_id,
            "sample_id": related_sample_id,
            "general_report_id": payload.report_id,
            "laboratory_report_id": payload.laboratory_report_id,
            "report_delivery_snapshots": delivery_snapshots if payload.laboratory_report_id is not None else None,
        },
    )
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        # The unique complaint-code constraint is the final arbiter when two
        # operators register the same code concurrently.
        raise HTTPException(409, "Complaint code already exists") from exc
    await db.refresh(item)
    return item


def _complaint_register_query(status_filter: str | None = None):
    query = select(LaboratoryComplaint)
    if status_filter:
        if status_filter not in {"received", "investigating", "response_review", "response_approved", "response_sent", "closed"}:
            raise HTTPException(422, "Invalid complaint status")
        query = query.where(LaboratoryComplaint.status == status_filter)
    return query


@router.get("/complaints", response_model=list[ComplaintView])
async def list_complaints(
    _: Annotated[User, Depends(require_permission("laboratory.complaints.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str | None = None,
):
    query = _complaint_register_query(status_filter).order_by(LaboratoryComplaint.received_at.desc(), LaboratoryComplaint.id.desc())
    return await _load_complete_complaint_rows(db, query)


@router.get("/complaints/paged")
async def list_complaints_paged(
    _: Annotated[User, Depends(require_permission("laboratory.complaints.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    status_filter: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    filtered = _complaint_register_query(status_filter)
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    query = filtered.order_by(LaboratoryComplaint.received_at.desc(), LaboratoryComplaint.id.desc()).offset(offset).limit(limit)
    items = list((await db.scalars(query)).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


@router.post("/complaints/{complaint_id}/assign", response_model=ComplaintView)
async def assign_complaint(
    complaint_id: int,
    payload: ComplaintAssign,
    actor: Annotated[User, Depends(require_permission("laboratory.complaints.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(LaboratoryComplaint).where(
        LaboratoryComplaint.id == complaint_id
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Complaint not found")
    if item.status != "received":
        raise HTTPException(409, "Only newly received complaints can be assigned")
    assignee = await db.scalar(_locked_active_complaint_assignee_query(payload.assigned_to))
    if assignee is None or not assignee.is_active:
        raise HTTPException(422, "Assigned investigator must be an active laboratory user")
    if assignee.id == item.created_by:
        raise HTTPException(422, "Complaint registrar cannot be assigned as investigator")
    old = item.status
    item.assigned_to = assignee.id
    item.status = "investigating"
    await _event(db, item, actor.id, "assigned", old, payload.assignment_notes)
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/complaints/{complaint_id}/investigation", response_model=ComplaintView)
async def submit_complaint_investigation(
    complaint_id: int,
    payload: ComplaintInvestigation,
    actor: Annotated[User, Depends(require_permission("laboratory.complaints.investigate"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(LaboratoryComplaint).where(
        LaboratoryComplaint.id == complaint_id
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Complaint not found")
    _check_investigation_assignment(status=item.status, created_by=item.created_by, assigned_to=item.assigned_to, actor_id=actor.id)
    old = item.status
    for field, value in payload.model_dump().items():
        setattr(item, field, value)
    item.status = "response_review"
    await _event(db, item, actor.id, "investigation_submitted", old, payload.investigation_summary)
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/complaints/{complaint_id}/response-review", response_model=ComplaintView)
async def review_complaint_response(
    complaint_id: int,
    payload: ComplaintResponseReview,
    actor: Annotated[User, Depends(require_permission("laboratory.complaints.review"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(LaboratoryComplaint).where(
        LaboratoryComplaint.id == complaint_id
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Complaint not found")
    _check_response_review(status=item.status, created_by=item.created_by, assigned_to=item.assigned_to, actor_id=actor.id)
    old = item.status
    item.response_review_notes = payload.review_notes
    item.response_reviewed_by = actor.id
    item.response_reviewed_at = datetime.now(timezone.utc)
    item.status = "response_approved" if payload.decision == "approved" else "investigating"
    await _event(db, item, actor.id, f"response_{payload.decision}", old, payload.review_notes)
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/complaints/{complaint_id}/send-response", response_model=ComplaintView)
async def send_complaint_response(
    complaint_id: int,
    payload: ComplaintResponseDispatch,
    actor: Annotated[User, Depends(require_permission("laboratory.complaints.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(LaboratoryComplaint).where(
        LaboratoryComplaint.id == complaint_id
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Complaint not found")
    _check_response_dispatch(status=item.status)
    old = item.status
    item.response_sent_by = actor.id
    item.response_sent_at = datetime.now(timezone.utc)
    item.response_delivery_method = payload.delivery_method
    item.response_evidence_reference = payload.evidence_reference
    item.status = "response_sent"
    await _event(
        db, item, actor.id, "response_sent", old, payload.dispatch_notes,
        audit_details={
            "delivery_method": payload.delivery_method,
            "evidence_reference": payload.evidence_reference,
        },
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/complaints/{complaint_id}/close", response_model=ComplaintView)
async def close_complaint(
    complaint_id: int,
    payload: ComplaintClosure,
    actor: Annotated[User, Depends(require_permission("laboratory.complaints.close"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(LaboratoryComplaint).where(
        LaboratoryComplaint.id == complaint_id
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Complaint not found")
    _check_complaint_closure(status=item.status, created_by=item.created_by, assigned_to=item.assigned_to, reviewed_by=item.response_reviewed_by, sent_by=item.response_sent_by, actor_id=actor.id)
    linked_ncs = list((await db.scalars(
        _locked_complaint_nonconformities_query(item.id)
    )).all())
    _check_linked_nonconformities_closed([nc.status for nc in linked_ncs])
    _check_linked_nonconformity_effectiveness(linked_ncs)
    linked_report = None
    if item.laboratory_report_id is not None:
        linked_report = await db.scalar(select(LaboratoryOptocouplerReport).where(
            LaboratoryOptocouplerReport.id == item.laboratory_report_id
        ).with_for_update())
        if linked_report is None:
            raise HTTPException(409, "Linked optocoupler report is missing; complaint closure is blocked")
        # Follow-up inserts lock their notice row. Lock the complete report
        # series first so a new customer dispute cannot race this closure snapshot.
        await db.scalars(
            _locked_report_series_notices_query(linked_report.report_code)
        )
        disputed_events = list((await db.scalars(
            _disputed_report_series_events_statement(report_code=linked_report.report_code)
        )).all())
        disputed_event_ids = [event.id for event in disputed_events]
        dispute_links = []
        if disputed_event_ids:
            dispute_links = list((await db.scalars(
                _locked_dispute_quality_links_query(disputed_event_ids)
            )).all())
        links_by_event = {link.follow_up_event_id: link for link in dispute_links}
        dispute_nc_ids = {link.nonconformity_id for link in dispute_links if link.nonconformity_id is not None}
        dispute_ncs = []
        if dispute_nc_ids:
            dispute_ncs = list((await db.scalars(
                _locked_dispute_nonconformities_query(dispute_nc_ids)
            )).all())
        dispute_capas_ids = {link.capa_action_id for link in dispute_links if link.capa_action_id is not None}
        dispute_capas = []
        if dispute_capas_ids:
            dispute_capas = list((await db.scalars(
                _locked_dispute_capa_actions_query(dispute_capas_ids)
            )).all())
        dispute_ncs_by_id = {nc.id: nc for nc in dispute_ncs}
        dispute_capas_by_id = {capa.id: capa for capa in dispute_capas}
        _check_customer_dispute_quality_closure(
            complaint_id=item.id,
            disputed_event_ids=disputed_event_ids,
            links_by_event=links_by_event,
            nonconformities_by_id=dispute_ncs_by_id,
            capas_by_id=dispute_capas_by_id,
        )
        dispute_closure_snapshot = _customer_dispute_closure_audit_snapshot(
            disputed_events, links_by_event, dispute_ncs_by_id, dispute_capas_by_id,
        )
        if linked_report.status in {"superseded", "recalled"}:
            deliveries = list((await db.scalars(
                _locked_report_deliveries_for_closure_query(linked_report.id)
            )).all())
            delivery_ids = [delivery.id for delivery in deliveries]
            notices = []
            if delivery_ids:
                notices = list((await db.scalars(
                    _locked_report_notices_for_closure_query(linked_report.id, delivery_ids)
                )).all())
            if linked_report.status == "superseded":
                notice_ids = [notice.id for notice in notices if notice.notice_type == "superseded"]
                supersession_follow_up_events = []
                if notice_ids:
                    supersession_follow_up_events = list((await db.scalars(
                        _locked_notice_follow_up_events_query(notice_ids)
                    )).all())
                replacement_delivery_ids = [
                    notice.replacement_delivery_id for notice in notices
                    if notice.notice_type == "superseded"
                    and notice.replacement_delivery_id is not None
                ]
                replacement_deliveries = []
                if replacement_delivery_ids:
                    replacement_deliveries = list((await db.scalars(
                        _locked_replacement_deliveries_for_closure_query(replacement_delivery_ids)
                    )).all())
                _check_superseded_report_closure(
                    report_status=linked_report.status, deliveries=deliveries,
                    notices=notices, replacement_deliveries=replacement_deliveries,
                    follow_up_events=supersession_follow_up_events,
                )
            else:
                notice_ids = [notice.id for notice in notices if notice.notice_type == "recalled"]
                recall_follow_up_events = []
                if notice_ids:
                    recall_follow_up_events = list((await db.scalars(
                        _locked_notice_follow_up_events_query(notice_ids)
                    )).all())
                _check_recalled_report_closure(
                    report_status=linked_report.status, deliveries=deliveries,
                    notices=notices, follow_up_events=recall_follow_up_events,
                )
    else:
        dispute_closure_snapshot = {"disputed_event_count": 0, "disputed_quality_chain": []}
    old = item.status
    item.status = "closed"
    item.closure_notes = payload.closure_notes
    item.closed_by = actor.id
    item.closed_at = datetime.now(timezone.utc)
    await _event(
        db, item, actor.id, "closed", old, payload.closure_notes,
        audit_details=_complaint_closure_audit_details(item, linked_ncs, linked_report, dispute_closure_snapshot),
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/complaints/{complaint_id}/reopen", response_model=ComplaintView)
async def reopen_complaint(
    complaint_id: int,
    payload: ComplaintReopen,
    actor: Annotated[User, Depends(require_permission("laboratory.complaints.reopen"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    item = await db.scalar(select(LaboratoryComplaint).where(
        LaboratoryComplaint.id == complaint_id
    ).with_for_update())
    if item is None:
        raise HTTPException(404, "Complaint not found")
    _check_complaint_reopen(
        status=item.status, created_by=item.created_by, assigned_to=item.assigned_to,
        reviewed_by=item.response_reviewed_by, sent_by=item.response_sent_by,
        closed_by=item.closed_by, actor_id=actor.id,
    )
    old = item.status
    # Preserve this cycle in the append-only event before resetting active fields.
    previous_cycle = _closed_cycle_snapshot(item)
    reopen_event_notes = json.dumps({"reason": payload.reason, "previous_closed_cycle": previous_cycle}, ensure_ascii=False)
    item.status = "received"
    item.assigned_to = None
    item.investigation_summary = None
    item.root_cause = None
    item.corrective_action = None
    item.proposed_response = None
    item.response_reviewed_by = None
    item.response_reviewed_at = None
    item.response_review_notes = None
    item.response_sent_by = None
    item.response_sent_at = None
    item.response_delivery_method = None
    item.response_evidence_reference = None
    item.closure_notes = None
    item.closed_by = None
    item.closed_at = None
    await _event(
        db, item, actor.id, "reopened", old, reopen_event_notes,
        audit_details=_complaint_reopen_audit_details(payload.reason, previous_cycle),
    )
    await db.commit()
    await db.refresh(item)
    return item


@router.post("/complaints/{complaint_id}/nonconformities", response_model=ComplaintNonconformityLinkView, status_code=201)
async def link_complaint_nonconformity(
    complaint_id: int,
    payload: ComplaintNonconformityLinkCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.complaints.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    complaint = await db.scalar(select(LaboratoryComplaint).where(
        LaboratoryComplaint.id == complaint_id
    ).with_for_update())
    if complaint is None:
        raise HTTPException(404, "Complaint not found")
    if complaint.status == "closed":
        raise HTTPException(409, "Closed complaints cannot be linked to additional nonconformities")
    nc = await db.scalar(select(Nonconformity).where(
        Nonconformity.id == payload.nonconformity_id
    ).with_for_update())
    if nc is None:
        raise HTTPException(404, "Nonconformity not found")
    _check_nonconformity_sample_consistency(complaint_sample_id=complaint.sample_id, nonconformity_sample_id=nc.sample_id)
    existing = await db.scalar(select(LaboratoryComplaintNonconformity.id).where(
        LaboratoryComplaintNonconformity.complaint_id == complaint.id,
        LaboratoryComplaintNonconformity.nonconformity_id == nc.id,
    ))
    if existing is not None:
        raise HTTPException(409, "This nonconformity is already linked to the complaint")
    link = LaboratoryComplaintNonconformity(
        complaint_id=complaint.id, nonconformity_id=nc.id,
        linkage_reason=payload.linkage_reason, linked_by=actor.id,
    )
    db.add(link)
    try:
        await db.flush()
        # Keep relationship changes in the append-only complaint event stream
        # as well as the central audit log. No unlink endpoint is exposed.
        link_event_notes = _complaint_nonconformity_link_event_notes(
            link_id=link.id,
            nonconformity_id=nc.id,
            nc_code=nc.nc_code,
            linkage_reason=payload.linkage_reason,
        )
        await _event(db, complaint, actor.id, "nonconformity_linked", complaint.status, link_event_notes)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        if _is_duplicate_complaint_nonconformity_link_error(exc):
            raise HTTPException(409, "This nonconformity is already linked to the complaint") from exc
        raise
    await db.refresh(link)
    return link


@router.get("/complaints/{complaint_id}/nonconformities", response_model=list[ComplaintNonconformityLinkView])
async def list_complaint_nonconformities(
    complaint_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.complaints.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(LaboratoryComplaint, complaint_id) is None:
        raise HTTPException(404, "Complaint not found")
    return list((await db.scalars(select(LaboratoryComplaintNonconformity).where(
        LaboratoryComplaintNonconformity.complaint_id == complaint_id
    ).order_by(LaboratoryComplaintNonconformity.linked_at, LaboratoryComplaintNonconformity.id))).all())


@router.get("/complaints/{complaint_id}/events/paged")
async def list_complaint_events_paged(
    complaint_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.complaints.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
):
    if await db.get(LaboratoryComplaint, complaint_id) is None:
        raise HTTPException(404, "Complaint not found")
    filtered = select(LaboratoryComplaintEvent).where(
        LaboratoryComplaintEvent.complaint_id == complaint_id
    )
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    query = filtered.order_by(
        LaboratoryComplaintEvent.occurred_at, LaboratoryComplaintEvent.id
    ).offset(offset).limit(limit)
    items = list((await db.scalars(query)).all())
    return {"items": items, "total": total, "limit": limit, "offset": offset, "has_more": offset + len(items) < total}


@router.get("/complaints/{complaint_id}/events", response_model=list[ComplaintEventView])
async def list_complaint_events(
    complaint_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.complaints.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    if await db.get(LaboratoryComplaint, complaint_id) is None:
        raise HTTPException(404, "Complaint not found")
    return list((await db.scalars(select(LaboratoryComplaintEvent).where(
        LaboratoryComplaintEvent.complaint_id == complaint_id
    ).order_by(LaboratoryComplaintEvent.occurred_at, LaboratoryComplaintEvent.id))).all())
