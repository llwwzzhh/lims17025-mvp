"""External accreditation, regulatory and customer assessment evidence."""
from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, UniqueConstraint, event, inspect
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LaboratoryExternalAssessment(Base):
    __tablename__ = "laboratory_external_assessments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    assessment_type: Mapped[str] = mapped_column(String(40), index=True)
    assessing_organization: Mapped[str] = mapped_column(String(240))
    assessment_reference: Mapped[str | None] = mapped_column(String(160))
    assessment_date: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    scope: Mapped[str] = mapped_column(Text)
    criteria: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(String(30), index=True)
    summary: Mapped[str] = mapped_column(Text)
    findings: Mapped[list] = mapped_column(JSON, nullable=False, default=list)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class LaboratoryExternalAssessmentEvent(Base):
    __tablename__ = "laboratory_external_assessment_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("laboratory_external_assessments.id", ondelete="RESTRICT"), index=True)
    event_type: Mapped[str] = mapped_column(String(30))
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    notes: Mapped[str] = mapped_column(Text)
    event_data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class LaboratoryExternalAssessmentFindingLink(Base):
    __tablename__ = "laboratory_external_assessment_finding_links"
    __table_args__ = (
        UniqueConstraint("assessment_id", "finding_code", name="uq_external_assessment_finding_code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    assessment_id: Mapped[int] = mapped_column(ForeignKey("laboratory_external_assessments.id", ondelete="RESTRICT"), index=True)
    finding_code: Mapped[str] = mapped_column(String(80))
    nonconformity_id: Mapped[int] = mapped_column(ForeignKey("nonconformities.id", ondelete="RESTRICT"), index=True)
    rationale: Mapped[str] = mapped_column(Text)
    linked_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def _validate_external_assessment_insert(mapper, connection, target):
    from sqlalchemy import text
    if type(target.created_by) is not int or target.created_by <= 0:
        raise ValueError("External assessment creator must be a positive user ID")
    for name in ("assessment_code", "assessing_organization", "scope", "criteria", "summary"):
        value = getattr(target, name, None)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} cannot be blank")
        setattr(target, name, value.strip())
    if target.assessment_type not in {"accreditation", "regulatory", "customer", "other"}:
        raise ValueError("Invalid external assessment type")
    if target.outcome not in {"satisfactory", "findings_raised", "major_findings", "suspended"}:
        raise ValueError("Invalid external assessment outcome")
    if not isinstance(target.findings, list):
        raise ValueError("External assessment findings must be a list")
    finding_codes = []
    for finding in target.findings:
        if not isinstance(finding, dict):
            raise ValueError("Every external assessment finding must be an object")
        for field_name in ("finding_code", "classification", "requirement", "objective_evidence", "description"):
            value = finding.get(field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"External assessment finding requires {field_name}")
        if finding["classification"] not in {"conformity", "observation", "minor_nc", "major_nc"}:
            raise ValueError("External assessment finding classification is invalid")
        finding_codes.append(finding["finding_code"].strip().casefold())
    if len(finding_codes) != len(set(finding_codes)):
        raise ValueError("External assessment finding codes must be unique")
    has_nc = any(item["classification"] in {"minor_nc", "major_nc"} for item in target.findings)
    has_major = any(item["classification"] == "major_nc" for item in target.findings)
    if target.outcome == "satisfactory" and has_nc:
        raise ValueError("Satisfactory external assessment cannot contain NC findings")
    if target.outcome in {"findings_raised", "major_findings", "suspended"} and not target.findings:
        raise ValueError("Adverse external assessment outcome requires findings")
    if target.outcome == "major_findings" and not has_major:
        raise ValueError("Major findings outcome requires a major NC finding")
    if target.assessment_date is None or target.assessment_date.tzinfo is None or target.assessment_date.utcoffset() is None:
        raise ValueError("External assessment date must be timezone-aware")
    target.created_at = target.created_at or utcnow()
    if target.created_at.tzinfo is None or target.created_at.utcoffset() is None:
        raise ValueError("External assessment creation timestamp must be timezone-aware")
    actor = connection.execute(
        text("SELECT is_active FROM users WHERE id = :id"), {"id": target.created_by}
    ).mappings().first()
    if actor is None or not actor["is_active"]:
        raise ValueError("External assessment requires an active recording user")


def _block_external_assessment_mutation(mapper, connection, target):
    raise ValueError("External assessment records are immutable; record a new assessment instead")


def _validate_external_assessment_event_insert(mapper, connection, target):
    from sqlalchemy import text
    if type(target.assessment_id) is not int or target.assessment_id <= 0:
        raise ValueError("External assessment event requires a positive assessment ID")
    if type(target.actor_user_id) is not int or target.actor_user_id <= 0:
        raise ValueError("External assessment event requires a positive actor ID")
    if target.event_type not in {"recorded", "finding_linked"}:
        raise ValueError("Unsupported external assessment event type")
    if not isinstance(target.notes, str) or len(target.notes.strip()) < 5:
        raise ValueError("External assessment event requires substantive notes")
    target.notes = target.notes.strip()
    if not isinstance(target.event_data, dict):
        raise ValueError("External assessment event data must be an object")
    target.occurred_at = target.occurred_at or utcnow()
    if target.occurred_at.tzinfo is None or target.occurred_at.utcoffset() is None:
        raise ValueError("External assessment event timestamp must be timezone-aware")
    if target.occurred_at.astimezone(timezone.utc) > utcnow():
        raise ValueError("External assessment event timestamp cannot be in the future")
    actor = connection.execute(
        text("SELECT is_active FROM users WHERE id = :id"), {"id": target.actor_user_id}
    ).mappings().first()
    if actor is None or not actor["is_active"]:
        raise ValueError("External assessment event requires an active actor")


def _validate_external_assessment_finding_link(mapper, connection, target):
    from sqlalchemy import text
    for name in ("assessment_id", "nonconformity_id", "linked_by"):
        value = getattr(target, name, None)
        if type(value) is not int or value <= 0:
            raise ValueError(f"{name} must be a positive integer")
    if not isinstance(target.finding_code, str) or not target.finding_code.strip():
        raise ValueError("External assessment finding code is required")
    if not isinstance(target.rationale, str) or len(target.rationale.strip()) < 20:
        raise ValueError("External assessment finding link requires substantive rationale")
    row = connection.execute(
        text("SELECT findings FROM laboratory_external_assessments WHERE id = :id FOR UPDATE"),
        {"id": target.assessment_id},
    ).mappings().first()
    if row is None:
        raise ValueError("External assessment must exist before linking a finding")
    finding = next((
        item for item in (row["findings"] or [])
        if isinstance(item, dict) and item.get("finding_code") == target.finding_code
    ), None)
    if finding is None or finding.get("classification") not in {"minor_nc", "major_nc"}:
        raise ValueError("Only classified external-assessment nonconformity findings may link to a formal NC")
    target.finding_code = target.finding_code.strip()
    target.rationale = target.rationale.strip()
    target.linked_at = target.linked_at or utcnow()
    if target.linked_at.tzinfo is None or target.linked_at.utcoffset() is None:
        raise ValueError("External assessment finding link timestamp must be timezone-aware")


def _block_external_assessment_link_mutation(mapper, connection, target):
    raise ValueError("External assessment finding links are append-only")


event.listen(LaboratoryExternalAssessment, "before_insert", _validate_external_assessment_insert)
event.listen(LaboratoryExternalAssessment, "before_update", _block_external_assessment_mutation)
event.listen(LaboratoryExternalAssessment, "before_delete", _block_external_assessment_mutation)
event.listen(LaboratoryExternalAssessmentEvent, "before_insert", _validate_external_assessment_event_insert)
event.listen(LaboratoryExternalAssessmentEvent, "before_update", _block_external_assessment_mutation)
event.listen(LaboratoryExternalAssessmentEvent, "before_delete", _block_external_assessment_mutation)
event.listen(LaboratoryExternalAssessmentFindingLink, "before_insert", _validate_external_assessment_finding_link)
event.listen(LaboratoryExternalAssessmentFindingLink, "before_update", _block_external_assessment_link_mutation)
event.listen(LaboratoryExternalAssessmentFindingLink, "before_delete", _block_external_assessment_link_mutation)
