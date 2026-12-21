"""Laboratory-wide risks and opportunities under ISO/IEC 17025."""
from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, JSON, event, inspect, text
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base

def utcnow():
    return datetime.now(timezone.utc)

class LaboratoryRiskOpportunity(Base):
    __tablename__ = "laboratory_risk_opportunities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    record_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    record_type: Mapped[str] = mapped_column(String(20), index=True)
    process_area: Mapped[str] = mapped_column(String(100), index=True)
    source: Mapped[str] = mapped_column(String(240))
    description: Mapped[str] = mapped_column(Text)
    potential_effect: Mapped[str] = mapped_column(Text)
    likelihood: Mapped[int] = mapped_column(Integer)
    impact: Mapped[int] = mapped_column(Integer)
    existing_controls: Mapped[str] = mapped_column(Text)
    planned_action: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(30), default="identified", index=True)
    residual_likelihood: Mapped[int | None] = mapped_column(Integer)
    residual_impact: Mapped[int | None] = mapped_column(Integer)
    effectiveness_evidence: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryRiskOpportunityEvent(Base):
    """Append-only history of risk and opportunity lifecycle changes."""
    __tablename__ = "laboratory_risk_opportunity_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    risk_opportunity_id: Mapped[int] = mapped_column(ForeignKey("laboratory_risk_opportunities.id", ondelete="RESTRICT"), index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    details: Mapped[dict] = mapped_column(JSON, default=dict)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def _block_risk_opportunity_mutation(mapper, connection, target):
    raise ValueError("LaboratoryRiskOpportunity records cannot be deleted; create a controlled reassessment")


def _block_risk_opportunity_event_mutation(mapper, connection, target):
    raise ValueError("LaboratoryRiskOpportunityEvent is append-only and cannot be updated")


def _block_risk_opportunity_event_delete(mapper, connection, target):
    raise ValueError("LaboratoryRiskOpportunityEvent is append-only and cannot be deleted")


event.listen(LaboratoryRiskOpportunityEvent, "before_update", _block_risk_opportunity_event_mutation)
event.listen(LaboratoryRiskOpportunityEvent, "before_delete", _block_risk_opportunity_event_delete)
event.listen(LaboratoryRiskOpportunity, "before_delete", _block_risk_opportunity_mutation)


def _risk_positive_id(value):
    return type(value) is int and value > 0


def _risk_aware(value):
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def _validate_risk_opportunity_insert(mapper, connection, target):
    if not _risk_positive_id(target.owner_id) or not _risk_positive_id(target.created_by):
        raise ValueError("Risk/opportunity owner and creator must be positive integer identifiers")
    if target.record_type not in {"risk", "opportunity"} or target.status not in {None, "identified"}:
        raise ValueError("New risk/opportunity records must start in identified status with a valid type")
    for field in ("record_code", "process_area", "source", "description", "potential_effect", "existing_controls", "planned_action"):
        value = getattr(target, field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Risk/opportunity {field} is required")
    for field in ("likelihood", "impact"):
        value = getattr(target, field)
        if type(value) is not int or not 1 <= value <= 5:
            raise ValueError("Initial risk scores must be integers from 1 to 5")
    if target.due_at is not None and not _risk_aware(target.due_at):
        raise ValueError("Risk/opportunity due date must be timezone-aware")
    if target.created_at is None:
        target.created_at = utcnow()
    if not _risk_aware(target.created_at):
        raise ValueError("Risk/opportunity creation timestamp must be timezone-aware")
    if any(value is not None for value in (target.residual_likelihood, target.residual_impact, target.effectiveness_evidence, target.reviewed_by, target.reviewed_at)):
        raise ValueError("New risk/opportunity records cannot contain review or effectiveness results")


def _validate_risk_opportunity_update(mapper, connection, target):
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    if not changed:
        return
    if changed == {"owner_id"}:
        if not _risk_positive_id(target.owner_id):
            raise ValueError("Risk/opportunity reassignment requires a positive active owner identifier")
        return
    allowed = {"status", "residual_likelihood", "residual_impact", "effectiveness_evidence", "reviewed_by", "reviewed_at"}
    if not changed.issubset(allowed):
        raise ValueError("Risk/opportunity identity, initial assessment and action plan are immutable; owner changes require a dedicated reassignment event")
    old_status = state.attrs.status.history.deleted
    new_status = state.attrs.status.history.added
    if len(old_status) == 1 and len(new_status) == 1:
        previous, requested = old_status[0], new_status[0]
        transitions = {"identified": {"in_progress"}, "in_progress": {"in_progress", "effective", "accepted", "ineffective"}, "ineffective": {"in_progress"}}
        if requested not in transitions.get(previous, set()):
            raise ValueError("Invalid risk/opportunity lifecycle transition")
    elif target.status == "in_progress":
        requested = "in_progress"
    else:
        raise ValueError("Risk/opportunity status transition must be explicit")
    if requested == "accepted" and target.record_type != "opportunity":
        raise ValueError("Only opportunities may be accepted")
    for field in ("residual_likelihood", "residual_impact"):
        value = getattr(target, field)
        if type(value) is not int or not 1 <= value <= 5:
            raise ValueError("Residual risk scores must be integers from 1 to 5")
    if not isinstance(target.effectiveness_evidence, str) or len(target.effectiveness_evidence.strip()) < 10:
        raise ValueError("Risk/opportunity review requires traceable effectiveness evidence")
    if not _risk_positive_id(target.reviewed_by) or target.reviewed_by in {target.created_by, target.owner_id}:
        raise ValueError("Risk/opportunity review must be performed by an independent reviewer")
    if not _risk_aware(target.reviewed_at):
        raise ValueError("Risk/opportunity review timestamp must be timezone-aware")
    if requested == "effective" and target.residual_likelihood * target.residual_impact > target.likelihood * target.impact:
        raise ValueError("Effective actions cannot increase the residual risk score")


def _validate_risk_opportunity_event_insert(mapper, connection, target):
    if not _risk_positive_id(target.risk_opportunity_id) or not _risk_positive_id(target.actor_id):
        raise ValueError("Risk/opportunity event identifiers must be positive integers")
    if not isinstance(target.details, dict) or not _risk_aware(target.created_at or utcnow()):
        raise ValueError("Risk/opportunity event details and timezone-aware timestamp are required")
    if target.event_type not in {"created", "reviewed", "owner_reassigned"}:
        raise ValueError("Unsupported risk/opportunity event type")
    parent = connection.execute(text(
        "SELECT record_code, record_type, created_by, owner_id, likelihood, impact, status, residual_likelihood, "
        "residual_impact, effectiveness_evidence, reviewed_by "
        "FROM laboratory_risk_opportunities WHERE id = :record_id"
    ), {"record_id": target.risk_opportunity_id}).mappings().one_or_none()
    if parent is None:
        raise ValueError("Risk/opportunity event must reference an existing record")
    if target.event_type == "created":
        if target.details.get("record_code") != parent["record_code"] or target.actor_id != parent["created_by"]:
            raise ValueError("Risk/opportunity creation event must match its source record and creator")
        if target.details.get("record_type") != parent["record_type"]:
            raise ValueError("Risk/opportunity creation event type must exactly match its source record")
        if target.details.get("initial_score") != parent["likelihood"] * parent["impact"]:
            raise ValueError("Risk/opportunity creation event must preserve the exact initial risk score")
    if target.event_type == "owner_reassigned":
        previous_owner = target.details.get("from_owner_id")
        new_owner = target.details.get("to_owner_id")
        if (
            type(previous_owner) is not int or previous_owner <= 0
            or type(new_owner) is not int or new_owner <= 0
            or previous_owner == new_owner
            or new_owner != parent["owner_id"]
        ):
            raise ValueError("Risk/opportunity reassignment event must exactly match the new owner")
    if target.event_type == "reviewed":
        previous, requested = target.details.get("from_status"), target.details.get("to_status")
        transitions = {"identified": {"in_progress"}, "in_progress": {"in_progress", "effective", "accepted", "ineffective"}, "ineffective": {"in_progress"}}
        if requested not in transitions.get(previous, set()):
            raise ValueError("Risk/opportunity review event must preserve a valid lifecycle transition")
        for field in ("residual_likelihood", "residual_impact"):
            value = target.details.get(field)
            if type(value) is not int or not 1 <= value <= 5:
                raise ValueError("Risk/opportunity review event must preserve bounded residual scores")
        if not isinstance(target.details.get("effectiveness_evidence"), str) or len(target.details["effectiveness_evidence"].strip()) < 10:
            raise ValueError("Risk/opportunity review event must preserve effectiveness evidence")
        if (
            target.actor_id != parent["reviewed_by"]
            or requested != parent["status"]
            or target.details["residual_likelihood"] != parent["residual_likelihood"]
            or target.details["residual_impact"] != parent["residual_impact"]
            or target.details["effectiveness_evidence"] != parent["effectiveness_evidence"]
        ):
            raise ValueError("Risk/opportunity review event must exactly match the reviewed record state")


event.listen(LaboratoryRiskOpportunity, "before_insert", _validate_risk_opportunity_insert)
event.listen(LaboratoryRiskOpportunity, "before_update", _validate_risk_opportunity_update)
event.listen(LaboratoryRiskOpportunityEvent, "before_insert", _validate_risk_opportunity_event_insert)
