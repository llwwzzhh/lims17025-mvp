"""Raw data, review, report, nonconformity and validation records."""

from datetime import datetime, timezone
import json
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, JSON, String, Text, UniqueConstraint, event, inspect, text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RawDataRecord(Base):
    __tablename__ = "raw_data_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("test_tasks.id"), index=True)
    sample_id: Mapped[int] = mapped_column(ForeignKey("samples.id"), index=True)
    record_type: Mapped[str] = mapped_column(String(60), default="measurement")
    values: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    source_filename: Mapped[str | None] = mapped_column(String(255))
    source_sha256: Mapped[str | None] = mapped_column(String(64))
    values_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    recorded_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


def _canonical_raw_data_digest(values: dict[str, Any]) -> str:
    import hashlib
    serialized = json.dumps(
        values, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(serialized).hexdigest()


def _quality_positive_id(value, field_name):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")


def _quality_aware(value, field_name):
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")


def _validate_nonconformity_event_insert(mapper, connection, target) -> None:
    _quality_positive_id(target.nonconformity_id, "nonconformity_id")
    _quality_positive_id(target.actor_id, "actor_id")
    allowed_events = {
        "created", "effectiveness_verified", "reopened",
        "structured_failure_analysis_submitted", "structured_failure_analysis_reviewed",
        "updated", "capa_action_proposed", "capa_action_reviewed",
        "capa_action_implemented", "capa_action_verified", "evidence_uploaded",
        "capa_evidence_linked", "capa_failure_analysis_linked",
        "capa_escalation_reviewed", "capa_due_date_extension_requested",
        "capa_due_date_extension_reviewed", "calibration_retest_failure_escalated",
        "external_provider_report_rejected",
    }
    if target.event_type not in allowed_events:
        raise ValueError("Unsupported nonconformity event type")
    if not isinstance(target.details, dict) or not target.details:
        raise ValueError("Nonconformity event requires structured audit details")
    target.created_at = target.created_at or utcnow()
    _quality_aware(target.created_at, "created_at")
    nc = connection.execute(
        text("SELECT created_by, owner_id FROM nonconformities WHERE id = :id"),
        {"id": target.nonconformity_id},
    ).mappings().first()
    if nc is None:
        raise ValueError("Nonconformity event requires an existing parent record")
    if target.event_type == "created" and target.actor_id != nc["created_by"]:
        raise ValueError("Nonconformity creation event actor must match its creator")
    if target.event_type == "structured_failure_analysis_submitted":
        required = (
            "failure_mode", "observed_evidence", "root_cause_hypothesis",
            "hypothesis_verification", "conclusion",
        )
        if (
            target.details.get("analysis_method") not in {
                "visual_inspection", "electrical_characterization", "curve_tracing",
                "thermal_analysis", "xray", "decapsulation", "microscopy",
                "cross_section", "material_analysis", "other",
            }
            or any(
                not isinstance(target.details.get(field), str)
                or len(target.details[field].strip()) < 5
                for field in required
            )
        ):
            raise ValueError("Structured failure analysis event requires complete method, findings, evidence and conclusion")
        evidence_ids = target.details.get("evidence_ids")
        if (
            not isinstance(evidence_ids, list)
            or len(evidence_ids) > 50
            or any(type(value) is not int or value <= 0 for value in evidence_ids)
            or len(evidence_ids) != len(set(evidence_ids))
        ):
            raise ValueError("Structured failure analysis evidence IDs must be unique positive integers")
        for evidence_id in evidence_ids:
            evidence = connection.execute(
                text("SELECT nonconformity_id FROM nonconformity_evidence WHERE id = :id"),
                {"id": evidence_id},
            ).mappings().first()
            if evidence is None or evidence["nonconformity_id"] != target.nonconformity_id:
                raise ValueError("Structured failure analysis evidence must belong to the same nonconformity")
    if target.event_type == "structured_failure_analysis_reviewed":
        source_event_id = target.details.get("source_event_id")
        _quality_positive_id(source_event_id, "source_event_id")
        if (
            target.details.get("decision") not in {"accepted", "rejected", "needs_more_evidence"}
            or not isinstance(target.details.get("notes"), str)
            or len(target.details["notes"].strip()) < 10
        ):
            raise ValueError("Structured failure analysis review requires a supported decision and substantive notes")
        source = connection.execute(
            text("SELECT actor_id, details FROM nonconformity_events WHERE id = :id AND nonconformity_id = :nc_id AND event_type = 'structured_failure_analysis_submitted'"),
            {"id": source_event_id, "nc_id": target.nonconformity_id},
        ).mappings().first()
        if source is None:
            raise ValueError("Structured failure analysis review must reference a submitted analysis from the same nonconformity")
        if target.actor_id in {source["actor_id"], nc["created_by"], nc["owner_id"]}:
            raise ValueError("Structured failure analysis reviewer must be independent of its author, NC creator and owner")
    if target.event_type == "evidence_uploaded":
        evidence_id = target.details.get("evidence_id")
        _quality_positive_id(evidence_id, "evidence_id")
        evidence = connection.execute(
            text("SELECT nonconformity_id, uploaded_by, original_filename, sha256 FROM nonconformity_evidence WHERE id = :id"),
            {"id": evidence_id},
        ).mappings().first()
        if (
            evidence is None or evidence["nonconformity_id"] != target.nonconformity_id
            or evidence["uploaded_by"] != target.actor_id
            or target.details.get("filename") != evidence["original_filename"]
            or target.details.get("sha256") != evidence["sha256"]
        ):
            raise ValueError("Evidence upload event must match the exact persisted attachment and uploader")
    if target.event_type == "capa_evidence_linked":
        action_id = target.details.get("action_id")
        evidence_id = target.details.get("evidence_id")
        _quality_positive_id(action_id, "action_id")
        _quality_positive_id(evidence_id, "evidence_id")
        link = connection.execute(
            text("SELECT a.nonconformity_id, l.linked_by, l.link_type, l.note FROM capa_evidence_links l JOIN capa_actions a ON a.id = l.action_id WHERE l.action_id = :action_id AND l.evidence_id = :evidence_id"),
            {"action_id": action_id, "evidence_id": evidence_id},
        ).mappings().first()
        if (
            link is None or link["nonconformity_id"] != target.nonconformity_id
            or link["linked_by"] != target.actor_id
            or target.details.get("link_type") != link["link_type"]
        ):
            raise ValueError("CAPA evidence event must match the exact persisted evidence link and actor")


def _validate_nonconformity_evidence_insert(mapper, connection, target) -> None:
    from pathlib import PurePosixPath
    _quality_positive_id(target.nonconformity_id, "nonconformity_id")
    _quality_positive_id(target.uploaded_by, "uploaded_by")
    if getattr(target, "event_id", None) is not None:
        raise ValueError("Nonconformity evidence event link must be assigned only after its upload event is persisted")
    if not isinstance(target.original_filename, str) or not target.original_filename.strip():
        raise ValueError("Nonconformity evidence filename cannot be blank")
    filename = target.original_filename.strip()
    if PurePosixPath(filename).name != filename or "/" in filename or "\\\\" in filename or "\x00" in filename:
        raise ValueError("Nonconformity evidence filename must be a safe basename")
    target.original_filename = filename
    if not isinstance(target.media_type, str) or not target.media_type.strip():
        raise ValueError("Nonconformity evidence media_type cannot be blank")
    if type(target.size_bytes) is not int or target.size_bytes <= 0:
        raise ValueError("Nonconformity evidence size_bytes must be a positive integer")
    if not isinstance(target.sha256, str) or len(target.sha256) != 64 or any(ch not in "0123456789abcdefABCDEF" for ch in target.sha256):
        raise ValueError("Nonconformity evidence SHA-256 must be a 64-character hexadecimal digest")
    target.sha256 = target.sha256.lower()
    if not isinstance(target.storage_key, str) or not target.storage_key.strip() or "/" in target.storage_key or "\\\\" in target.storage_key or target.storage_key in {".", ".."}:
        raise ValueError("Nonconformity evidence storage_key must be a safe single path component")
    if target.evidence_type not in {"investigation", "containment", "root_cause", "corrective_action", "effectiveness", "other"}:
        raise ValueError("Unsupported nonconformity evidence type")
    if target.description is not None:
        if not isinstance(target.description, str):
            raise ValueError("Nonconformity evidence description must be text")
        target.description = target.description.strip() or None
    target.uploaded_at = target.uploaded_at or utcnow()
    _quality_aware(target.uploaded_at, "uploaded_at")
    nc = connection.execute(
        text("SELECT status FROM nonconformities WHERE id = :id"),
        {"id": target.nonconformity_id},
    ).mappings().first()
    if nc is None or nc["status"] == "closed":
        raise ValueError("Nonconformity evidence can only be attached to an existing open case")


def _validate_capa_evidence_link_insert(mapper, connection, target) -> None:
    _quality_positive_id(target.action_id, "action_id")
    _quality_positive_id(target.evidence_id, "evidence_id")
    _quality_positive_id(target.linked_by, "linked_by")
    if target.link_type not in {"root_cause", "implementation", "effectiveness", "other"}:
        raise ValueError("Unsupported CAPA evidence link_type")
    if target.note is not None:
        if not isinstance(target.note, str):
            raise ValueError("CAPA evidence link note must be text")
        target.note = target.note.strip() or None
    target.linked_at = target.linked_at or utcnow()
    _quality_aware(target.linked_at, "linked_at")
    rows = connection.execute(
        text("SELECT a.nonconformity_id, a.status, e.nonconformity_id AS evidence_nc_id, e.evidence_type FROM capa_actions a JOIN nonconformity_evidence e ON e.id = :evidence_id WHERE a.id = :action_id"),
        {"action_id": target.action_id, "evidence_id": target.evidence_id},
    ).mappings().first()
    if rows is None or rows["status"] not in {"approved", "implemented"}:
        raise ValueError("CAPA evidence can only be linked to an approved or implemented action")
    if rows["nonconformity_id"] != rows["evidence_nc_id"]:
        raise ValueError("CAPA evidence must belong to the same nonconformity as its action")
    expected_types = {
        "root_cause": {"root_cause"},
        "implementation": {"corrective_action"},
        "effectiveness": {"effectiveness"},
        "other": {"other"},
    }
    if rows["evidence_type"] not in expected_types[target.link_type]:
        raise ValueError("CAPA evidence type does not match its link purpose")


def _validate_raw_data_insert(mapper, connection, target) -> None:
    from pathlib import PurePosixPath
    _quality_positive_id(target.task_id, "task_id")
    _quality_positive_id(target.sample_id, "sample_id")
    _quality_positive_id(target.recorded_by, "recorded_by")
    target.record_type = target.record_type or "measurement"
    if not isinstance(target.record_type, str) or not target.record_type.strip():
        raise ValueError("Raw data record_type cannot be blank")
    target.record_type = target.record_type.strip()
    if len(target.record_type) > 60:
        raise ValueError("Raw data record_type exceeds 60 characters")
    if not isinstance(target.values, dict):
        raise ValueError("Raw data values must be a JSON object")
    calculated = _canonical_raw_data_digest(target.values)
    if target.values_sha256 is not None and target.values_sha256 != calculated:
        raise ValueError("Raw data values_sha256 does not match the immutable measurement values")
    target.values_sha256 = calculated
    if (target.source_filename is None) != (target.source_sha256 is None):
        raise ValueError("Original source filename and SHA-256 must be supplied together")
    if target.source_filename is not None:
        if not isinstance(target.source_filename, str) or not target.source_filename.strip():
            raise ValueError("Raw data source filename cannot be blank")
        filename = target.source_filename.strip()
        if PurePosixPath(filename).name != filename or "/" in filename or "\\\\" in filename:
            raise ValueError("Raw data source filename must be a safe basename")
        target.source_filename = filename
        if not isinstance(target.source_sha256, str) or len(target.source_sha256) != 64 or any(ch not in "0123456789abcdefABCDEF" for ch in target.source_sha256):
            raise ValueError("Raw data source SHA-256 must be a 64-character hexadecimal digest")
        target.source_sha256 = target.source_sha256.lower()
    target.recorded_at = target.recorded_at or utcnow()
    _quality_aware(target.recorded_at, "recorded_at")
    task = connection.execute(
        text("SELECT sample_id, status, assigned_to FROM test_tasks WHERE id = :id"),
        {"id": target.task_id},
    ).mappings().first()
    if task is None or task["sample_id"] != target.sample_id or task["status"] not in {"in_progress", "completed"}:
        raise ValueError("Raw data must match an active or completed test task and its sample")
    if task["assigned_to"] is not None and task["assigned_to"] != target.recorded_by:
        raise ValueError("Raw data recorder must match the assigned test technician")


def _block_raw_data_mutation(mapper, connection, target) -> None:
    raise ValueError("RawDataRecord is immutable original evidence; create a separately reviewed DataCorrection")


def _block_data_correction_delete(mapper, connection, target) -> None:
    raise ValueError("DataCorrection is retained as append-only correction and review evidence")


def _validate_data_correction_insert(mapper, connection, target) -> None:
    from sqlalchemy import text
    _quality_positive_id(target.raw_data_id, "raw_data_id")
    _quality_positive_id(target.corrected_by, "corrected_by")
    if not isinstance(target.reason, str) or len(target.reason.strip()) < 3:
        raise ValueError("Data correction requires a substantive reason")
    target.reason = target.reason.strip()
    if not isinstance(target.previous_values, dict) or not isinstance(target.corrected_values, dict):
        raise ValueError("Data correction previous and corrected values must be JSON objects")
    if target.previous_values == target.corrected_values:
        raise ValueError("Data correction must change at least one recorded value")
    previous_digest = _canonical_raw_data_digest(target.previous_values)
    corrected_digest = _canonical_raw_data_digest(target.corrected_values)
    if target.previous_values_sha256 != previous_digest:
        raise ValueError("Data correction previous values digest does not match the original values")
    if target.corrected_values_sha256 != corrected_digest:
        raise ValueError("Data correction corrected values digest does not match the correction")
    target.status = target.status or "pending"
    if target.status != "pending" or any(getattr(target, field, None) is not None for field in (
        "reviewed_by", "reviewed_at", "review_notes",
    )):
        raise ValueError("New data correction must start pending without review provenance")
    target.corrected_at = target.corrected_at or utcnow()
    _quality_aware(target.corrected_at, "corrected_at")
    raw = connection.execute(
        text('SELECT "values", values_sha256 FROM raw_data_records WHERE id = :id'),
        {"id": target.raw_data_id},
    ).mappings().first()
    if raw is None or raw["values"] != target.previous_values:
        raise ValueError("Data correction previous values must exactly match the immutable raw record")
    if raw["values_sha256"] is not None and raw["values_sha256"] != previous_digest:
        raise ValueError("Data correction cannot proceed from a raw record with a mismatched integrity seal")


class DataCorrection(Base):
    __tablename__ = "data_corrections"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    raw_data_id: Mapped[int] = mapped_column(ForeignKey("raw_data_records.id"), index=True)
    previous_values: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    corrected_values: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    previous_values_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    corrected_values_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    reason: Mapped[str] = mapped_column(Text)
    corrected_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    corrected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    status: Mapped[str] = mapped_column(String(20), default="pending", nullable=False, index=True)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)


def _protect_data_correction_review(mapper, connection, target) -> None:
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    allowed = {"status", "reviewed_by", "reviewed_at", "review_notes"}
    status_history = state.attrs.status.history
    if (
        changed
        and changed.issubset(allowed)
        and status_history.deleted == ["pending"]
        and len(status_history.added) == 1
        and status_history.added[0] in {"approved", "rejected"}
        and isinstance(target.reviewed_by, int)
        and not isinstance(target.reviewed_by, bool)
        and target.reviewed_by > 0
        and target.reviewed_by != target.corrected_by
        and target.reviewed_at is not None
        and target.reviewed_at.tzinfo is not None
        and target.reviewed_at.utcoffset() is not None
        and isinstance(target.review_notes, str)
        and target.review_notes.strip()
    ):
        return
    raise ValueError("DataCorrection is immutable except for one pending-to-final independent review with timezone-aware provenance")


event.listen(DataCorrection, "before_update", _protect_data_correction_review)


class WorkflowReview(Base):
    __tablename__ = "workflow_reviews"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("test_tasks.id"), index=True)
    stage: Mapped[str] = mapped_column(String(30))
    decision: Mapped[str] = mapped_column(String(30))
    comments: Mapped[str | None] = mapped_column(Text)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def _validate_workflow_review_insert(mapper, connection, target) -> None:
    _quality_positive_id(target.task_id, "task_id")
    _quality_positive_id(target.reviewer_id, "reviewer_id")
    if target.stage != "technical":
        raise ValueError("Workflow review stage must be technical")
    if target.decision not in {"accepted", "rejected", "needs_correction"}:
        raise ValueError("Workflow review decision is invalid")
    if target.comments is not None:
        if not isinstance(target.comments, str):
            raise ValueError("Workflow review comments must be text")
        target.comments = target.comments.strip() or None
    if target.decision in {"rejected", "needs_correction"} and (target.comments is None or len(target.comments) < 5):
        raise ValueError("Rejected or returned workflow reviews require substantive comments")
    target.reviewed_at = target.reviewed_at or utcnow()
    _quality_aware(target.reviewed_at, "reviewed_at")
    task = connection.execute(
        text("SELECT created_by, assigned_to FROM test_tasks WHERE id = :id"),
        {"id": target.task_id},
    ).mappings().first()
    if task is None:
        raise ValueError("Workflow review requires an existing test task")
    if target.reviewer_id == task["created_by"] or target.reviewer_id == task["assigned_to"]:
        raise ValueError("Workflow reviewer must be independent of task creator and assigned technician")


def _block_workflow_review_mutation(mapper, connection, target) -> None:
    raise ValueError("WorkflowReview is append-only; create a new review decision")


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        UniqueConstraint("report_code", "version", name="uq_reports_report_code_version"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    report_code: Mapped[str] = mapped_column(String(80), nullable=False)
    task_id: Mapped[int] = mapped_column(ForeignKey("test_tasks.id"), index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(30), default="draft", index=True)
    content: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    revision_reason: Mapped[str | None] = mapped_column(Text)
    superseded_by_report_id: Mapped[int | None] = mapped_column(ForeignKey("reports.id", ondelete="RESTRICT"), nullable=True, index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def _protect_report_snapshot_update(mapper, connection, target) -> None:
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    if not changed:
        return
    status_history = state.attrs.status.history
    approved_transition = (
        changed.issubset({"status", "approved_by", "approved_at"})
        and status_history.deleted == ["draft"]
        and status_history.added == ["approved"]
        and isinstance(target.approved_by, int)
        and not isinstance(target.approved_by, bool)
        and target.approved_by > 0
        and target.approved_by != target.created_by
        and target.approved_at is not None
        and target.approved_at.tzinfo is not None
        and target.approved_at.utcoffset() is not None
    )
    superseded_transition = False
    if (
        changed == {"status", "superseded_by_report_id"}
        and status_history.deleted == ["approved"]
        and status_history.added == ["superseded"]
        and type(target.superseded_by_report_id) is int
        and target.superseded_by_report_id > 0
        and type(target.id) is int
        and target.id > 0
    ):
        successor = connection.execute(
            text("SELECT report_code, task_id, version, status, content FROM reports WHERE id = :id"),
            {"id": target.superseded_by_report_id},
        ).mappings().first()
        successor_content = successor["content"] if successor is not None else None
        superseded_transition = (
            successor is not None
            and successor["report_code"] == target.report_code
            and successor["task_id"] == target.task_id
            and successor["version"] == target.version + 1
            and successor["status"] in {"draft", "approved"}
            and isinstance(successor_content, dict)
            and successor_content.get("source_snapshot_parent_report_id") == target.id
        )
    if approved_transition or superseded_transition:
        return
    raise ValueError("Report content and identity are immutable; create a new report revision instead")


def _block_report_delete(mapper, connection, target) -> None:
    raise ValueError("Report snapshots are controlled quality records and cannot be deleted")


event.listen(Report, "before_update", _protect_report_snapshot_update)
event.listen(Report, "before_delete", _block_report_delete)


class Nonconformity(Base):
    __tablename__ = "nonconformities"
    __table_args__ = (Index("ix_nonconformities_optocoupler_test_record_id", "optocoupler_test_record_id", unique=True), Index("ix_nonconformities_laboratory_opto_record_id", "laboratory_optocoupler_test_record_id", unique=True), Index("ix_nonconformities_lab_rel_observation_id", "laboratory_reliability_observation_id", unique=True), Index("ix_nonconformities_ic_electrical_measurement_id", "electrical_measurement_id", unique=True),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nc_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(240))
    description: Mapped[str] = mapped_column(Text)
    source: Mapped[str] = mapped_column(String(100))
    task_id: Mapped[int | None] = mapped_column(ForeignKey("test_tasks.id"), index=True)
    sample_id: Mapped[int | None] = mapped_column(ForeignKey("samples.id"), index=True)
    report_id: Mapped[int | None] = mapped_column(ForeignKey("reports.id"), index=True)
    optocoupler_test_record_id: Mapped[int | None] = mapped_column(ForeignKey("ic_optocoupler_test_records.id"), index=True)
    laboratory_optocoupler_test_record_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_optocoupler_test_records.id"), index=True)
    reliability_observation_id: Mapped[int | None] = mapped_column(ForeignKey("ic_reliability_observations.id"), index=True)
    laboratory_reliability_observation_id: Mapped[int | None] = mapped_column(ForeignKey("laboratory_reliability_observations.id"), nullable=True)
    electrical_measurement_id: Mapped[int | None] = mapped_column(ForeignKey("ic_electrical_measurements.id", ondelete="RESTRICT"), nullable=True)
    immediate_action: Mapped[str | None] = mapped_column(Text)
    root_cause: Mapped[str | None] = mapped_column(Text)
    corrective_action: Mapped[str | None] = mapped_column(Text)
    effectiveness_check: Mapped[str | None] = mapped_column(Text)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    risk_level: Mapped[str] = mapped_column(String(20), default="medium", index=True)
    risk_assessment: Mapped[str | None] = mapped_column(Text)
    effectiveness_verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    effectiveness_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    effectiveness_outcome: Mapped[str | None] = mapped_column(String(20))
    effectiveness_evidence_reference: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(30), default="open", index=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    closed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def _validate_nonconformity_insert(mapper, connection, target) -> None:
    """Only allow a new NC to enter the workflow as an open, unverified record."""
    if type(target.created_by) is not int or target.created_by <= 0:
        raise ValueError("Nonconformity creator must be a positive user identifier")
    if not isinstance(target.nc_code, str) or not target.nc_code.strip():
        raise ValueError("Nonconformity code is required")
    if not isinstance(target.title, str) or not target.title.strip():
        raise ValueError("Nonconformity title is required")
    if not isinstance(target.description, str) or not target.description.strip():
        raise ValueError("Nonconformity description is required")
    if not isinstance(target.source, str) or not target.source.strip():
        raise ValueError("Nonconformity source is required")
    if target.status not in (None, "open"):
        raise ValueError("New nonconformities must be inserted in open status")
    target.status = "open"
    if target.owner_id is not None and (type(target.owner_id) is not int or target.owner_id <= 0):
        raise ValueError("Nonconformity owner must be a positive user identifier")
    for field in (
        "task_id", "sample_id", "report_id", "optocoupler_test_record_id",
        "laboratory_optocoupler_test_record_id", "reliability_observation_id",
        "laboratory_reliability_observation_id", "electrical_measurement_id",
    ):
        value = getattr(target, field)
        if value is not None and (type(value) is not int or value <= 0):
            raise ValueError("Nonconformity source identifiers must be positive integers")
    if target.due_at is not None and (
        target.due_at.tzinfo is None or target.due_at.utcoffset() is None
    ):
        raise ValueError("Nonconformity due date must be timezone-aware")
    if target.created_at is None:
        target.created_at = utcnow()
    if target.created_at.tzinfo is None or target.created_at.utcoffset() is None:
        raise ValueError("Nonconformity creation timestamp must be timezone-aware")
    if target.risk_level not in {"low", "medium", "high", "critical"}:
        raise ValueError("Nonconformity risk level is invalid")
    if target.risk_level in {"high", "critical"} and (
        target.due_at is None
        or not isinstance(target.risk_assessment, str)
        or len(target.risk_assessment.strip()) < 10
    ):
        raise ValueError("High and critical nonconformities require a due date and substantive risk assessment")
    if target.risk_assessment is not None and not target.risk_assessment.strip():
        raise ValueError("Nonconformity risk assessment cannot be blank")
    lifecycle_fields = (
        "effectiveness_check", "effectiveness_verified_by",
        "effectiveness_verified_at", "effectiveness_outcome",
        "effectiveness_evidence_reference", "closed_by", "closed_at",
    )
    if any(getattr(target, field) is not None for field in lifecycle_fields):
        raise ValueError("A new nonconformity cannot contain effectiveness verification or closure results")


def _validate_calibration_retest_capa_closure(connection, nonconformity_id: int, closed_at: datetime) -> None:
    """Mirror the calibration-retest CAPA closure gate for direct ORM status updates."""
    rows = connection.execute(
        text(
            "SELECT id, status, supersedes_action_id, verification_outcome, "
            "verification_evidence, verification_notes, verified_by, verified_at, "
            "proposed_by, owner_id, implemented_by "
            "FROM capa_actions WHERE nonconformity_id = :nonconformity_id ORDER BY id FOR UPDATE"
        ),
        {"nonconformity_id": nonconformity_id},
    ).mappings().all()
    if not rows:
        raise ValueError("Calibration retest nonconformities require at least one CAPA action before closure")

    action_states = {row["id"]: row["status"] for row in rows}
    successors: dict[int, set[int]] = {}
    for row in rows:
        if row["status"] not in {"verified", "ineffective"}:
            raise ValueError("Every calibration retest CAPA action must be independently verified before NC closure")
        if row["supersedes_action_id"] is not None:
            if action_states.get(row["supersedes_action_id"]) != "ineffective":
                raise ValueError("CAPA follow-up must supersede an ineffective action in the same nonconformity")
            successors.setdefault(row["supersedes_action_id"], set()).add(row["id"])
        verified_at = row["verified_at"]
        expected_outcome = "effective" if row["status"] == "verified" else "ineffective"
        if (
            row["verification_outcome"] != expected_outcome
            or not (row["verification_evidence"] or "").strip()
            or not (row["verification_notes"] or "").strip()
            or type(row["verified_by"]) is not int
            or row["verified_by"] <= 0
            or row["verified_by"] in {row["proposed_by"], row["owner_id"], row["implemented_by"]}
            or type(row["proposed_by"]) is not int
            or type(row["owner_id"]) is not int
            or type(row["implemented_by"]) is not int
            or verified_at is None
            or verified_at.tzinfo is None
            or verified_at.utcoffset() is None
            or verified_at > closed_at
        ):
            raise ValueError("Calibration retest CAPA closure requires complete independent effectiveness evidence")

    unresolved = {row["id"] for row in rows if row["status"] == "ineffective"}
    resolved = {row["id"] for row in rows if row["status"] == "verified"}
    changed = True
    while changed:
        changed = False
        for action_id in tuple(unresolved):
            if successors.get(action_id, set()) & resolved:
                resolved.add(action_id)
                unresolved.remove(action_id)
                changed = True
    if unresolved:
        raise ValueError("Ineffective CAPA actions require a verified follow-up chain before calibration retest NC closure")


def _guard_nonconformity_update(mapper, connection, target) -> None:
    """Enforce the nonconformity lifecycle and protect effectiveness provenance at ORM flush."""
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    if not changed:
        return

    immutable = {
        "nc_code", "title", "description", "source", "task_id", "sample_id",
        "report_id", "optocoupler_test_record_id",
        "laboratory_optocoupler_test_record_id",
        "reliability_observation_id", "laboratory_reliability_observation_id",
        "electrical_measurement_id", "owner_id", "created_by", "created_at",
    }
    forbidden = changed & immutable
    if forbidden:
        raise ValueError(
            "Nonconformity source identity and ownership are immutable: "
            + ", ".join(sorted(forbidden))
        )

    status_history = state.attrs.status.history
    old_status = status_history.deleted[0] if len(status_history.deleted) == 1 else None
    new_status = status_history.added[0] if len(status_history.added) == 1 else None
    verification_fields = {
        "effectiveness_check", "effectiveness_verified_by",
        "effectiveness_verified_at", "effectiveness_outcome",
        "effectiveness_evidence_reference",
    }
    safe_edit_fields = {
        "immediate_action", "root_cause", "corrective_action",
        "due_at", "risk_level", "risk_assessment",
    }

    def valid_verification() -> bool:
        return (
            type(target.effectiveness_verified_by) is int
            and target.effectiveness_verified_by > 0
            and target.effectiveness_verified_by not in {target.created_by, target.owner_id}
            and target.effectiveness_verified_at is not None
            and target.effectiveness_verified_at.tzinfo is not None
            and target.effectiveness_verified_at.utcoffset() is not None
            and target.effectiveness_outcome in {"passed", "failed"}
            and isinstance(target.effectiveness_check, str)
            and bool(target.effectiveness_check.strip())
            and isinstance(target.effectiveness_evidence_reference, str)
            and bool(target.effectiveness_evidence_reference.strip())
        )

    if not status_history.has_changes():
        if changed.issubset(safe_edit_fields) and target.status != "closed":
            if (
                target.effectiveness_outcome == "passed"
                and changed.intersection({"immediate_action", "root_cause", "corrective_action"})
            ):
                raise ValueError("Containment, root cause and corrective action cannot change after effectiveness verification; reopen the NC first")
            return
        if changed.issubset(verification_fields) and "effectiveness_verified_at" in changed:
            expected_outcome = "passed" if target.status == "effectiveness_check" else "failed"
            if target.status in {"action_pending", "effectiveness_check"} and valid_verification() and target.effectiveness_outcome == expected_outcome:
                return
        raise ValueError("Nonconformity workflow evidence may only change through its controlled lifecycle")

    if old_status == "closed" and new_status == "action_pending":
        reopen_fields = {
            "status", "closed_by", "closed_at", *verification_fields,
        }
        if (
            changed.issubset(reopen_fields)
            and target.closed_by is None
            and target.closed_at is None
            and all(getattr(target, field) is None for field in verification_fields)
        ):
            return
        raise ValueError("Reopening a nonconformity must clear prior closure and effectiveness fields together")

    allowed_transitions = {
        "open": {"investigating", "action_pending"},
        "investigating": {"action_pending"},
        "action_pending": {"effectiveness_check", "closed"},
        "effectiveness_check": {"action_pending", "closed"},
    }
    if new_status not in allowed_transitions.get(old_status, set()):
        raise ValueError("Nonconformity status transition is not permitted")

    if new_status == "closed":
        allowed = {"status", "closed_by", "closed_at"}
        if (
            changed.issubset(allowed)
            and type(target.closed_by) is int
            and target.closed_by > 0
            and target.closed_by not in {
                target.created_by, target.owner_id, target.effectiveness_verified_by,
            }
            and target.closed_at is not None
            and target.closed_at.tzinfo is not None
            and target.closed_at.utcoffset() is not None
            and target.effectiveness_verified_at <= target.closed_at
            and target.effectiveness_outcome == "passed"
            and valid_verification()
        ):
            if target.source == "calibration_retest":
                _validate_calibration_retest_capa_closure(connection, target.id, target.closed_at)
            return
        raise ValueError(
            "Nonconformity closure requires independent, passed, timestamped effectiveness verification "
            f"(changed={sorted(changed)}, allowed={changed.issubset(allowed)}, "
            f"closer_independent={target.closed_by not in {target.created_by, target.owner_id, target.effectiveness_verified_by}}, "
            f"closed_at_present={target.closed_at is not None}, "
            f"verified_at_before_close={target.effectiveness_verified_at is not None and target.closed_at is not None and target.effectiveness_verified_at <= target.closed_at}, "
            f"outcome={target.effectiveness_outcome}, verification_valid={valid_verification()})"
        )

    if new_status == "effectiveness_check":
        if changed.issubset({"status", *verification_fields}) and valid_verification() and target.effectiveness_outcome == "passed":
            return
        raise ValueError("Effectiveness-check status requires a complete passed independent verification")

    if new_status == "action_pending" and changed.issubset({"status", *verification_fields}):
        if valid_verification() and target.effectiveness_outcome == "failed":
            return
        raise ValueError("A failed effectiveness verification must be complete and independently recorded")

    if (
        old_status in {"open", "investigating"}
        and new_status in {"investigating", "action_pending"}
        and changed.issubset({"status", *safe_edit_fields})
    ):
        return
    raise ValueError("Nonconformity transition contains unrelated or uncontrolled field changes")


def _block_nonconformity_delete(mapper, connection, target) -> None:
    raise ValueError("Nonconformity records are controlled quality records and cannot be deleted")


class SystemValidationRecord(Base):
    __tablename__ = "system_validation_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    validation_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    system_version: Mapped[str] = mapped_column(String(80))
    scope: Mapped[str] = mapped_column(Text)
    test_summary: Mapped[str] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(String(30), default="planned")
    evidence_reference: Mapped[str | None] = mapped_column(String(500))
    performed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    performed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def _guard_system_validation_approval(mapper, connection, target) -> None:
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    approved_by_history = state.attrs.approved_by.history
    approved_at_history = state.attrs.approved_at.history
    if (
        changed != {"approved_by", "approved_at"}
        or approved_by_history.deleted != [None]
        or len(approved_by_history.added) != 1
        or approved_by_history.added[0] is None
        or approved_at_history.deleted != [None]
        or len(approved_at_history.added) != 1
        or approved_at_history.added[0] is None
    ):
        raise ValueError("System validation evidence is immutable except for one complete approval")

    if (
        isinstance(target.approved_by, bool)
        or not isinstance(target.approved_by, int)
        or target.approved_by <= 0
        or target.approved_by == target.performed_by
    ):
        raise ValueError("System validation approval requires a positive independent approver")
    if (
        target.approved_at.tzinfo is None
        or target.approved_at.utcoffset() is None
    ):
        raise ValueError("System validation approval requires a timezone-aware timestamp")
    if target.outcome not in {"passed", "conditionally_accepted"}:
        raise ValueError("Only passed or conditionally accepted system validation can be approved")
    if not (target.evidence_reference or "").strip():
        raise ValueError("System validation approval requires traceable evidence")
    if not (target.scope or "").strip() or not (target.test_summary or "").strip():
        raise ValueError("System validation approval requires complete scope and execution summary")
    if target.outcome == "conditionally_accepted" and len(target.test_summary.strip()) < 30:
        raise ValueError("Conditional system validation acceptance requires a detailed rationale and follow-up plan")


def _block_system_validation_delete(mapper, connection, target) -> None:
    raise ValueError("System validation records are controlled evidence and cannot be deleted")


event.listen(SystemValidationRecord, "before_update", _guard_system_validation_approval)
event.listen(SystemValidationRecord, "before_delete", _block_system_validation_delete)


def _guard_capa_action_update(mapper, connection, target) -> None:
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    status_history = state.attrs.status.history
    old_status = status_history.deleted[0] if len(status_history.deleted) == 1 else None
    new_status = status_history.added[0] if len(status_history.added) == 1 else None

    if old_status == "proposed" and new_status in {"approved", "rejected"}:
        allowed = {"status", "approved_by", "approved_at", "approval_notes"}
        valid = (
            changed.issubset(allowed)
            and {"status", "approved_by", "approved_at", "approval_notes"}.issubset(changed)
            and isinstance(target.approved_by, int)
            and not isinstance(target.approved_by, bool)
            and target.approved_by > 0
            and target.approved_by not in {target.proposed_by, target.owner_id}
            and target.approved_at is not None
            and target.approved_at.tzinfo is not None
            and target.approved_at.utcoffset() is not None
            and isinstance(target.approval_notes, str)
            and bool(target.approval_notes.strip())
        )
    elif old_status == "approved" and new_status == "implemented":
        allowed = {"status", "implementation_summary", "implementation_evidence", "implemented_by", "implemented_at"}
        valid = (
            changed.issubset(allowed)
            and allowed.issubset(changed)
            and isinstance(target.implemented_by, int)
            and not isinstance(target.implemented_by, bool)
            and target.implemented_by == target.owner_id
            and target.implemented_at is not None
            and target.implemented_at.tzinfo is not None
            and target.implemented_at.utcoffset() is not None
            and isinstance(target.implementation_summary, str)
            and bool(target.implementation_summary.strip())
            and isinstance(target.implementation_evidence, str)
            and bool(target.implementation_evidence.strip())
        )
    elif old_status == "implemented" and new_status in {"verified", "ineffective"}:
        allowed = {"status", "verification_outcome", "verification_evidence", "verification_notes", "verified_by", "verified_at"}
        valid = (
            changed.issubset(allowed)
            and allowed.issubset(changed)
            and target.verification_outcome == ("effective" if new_status == "verified" else "ineffective")
            and isinstance(target.verified_by, int)
            and not isinstance(target.verified_by, bool)
            and target.verified_by > 0
            and target.verified_by not in {target.proposed_by, target.owner_id, target.implemented_by}
            and target.verified_at is not None
            and target.verified_at.tzinfo is not None
            and target.verified_at.utcoffset() is not None
            and isinstance(target.verification_evidence, str)
            and bool(target.verification_evidence.strip())
            and isinstance(target.verification_notes, str)
            and bool(target.verification_notes.strip())
        )
    else:
        valid = False

    if not valid:
        raise ValueError("CAPAAction permits only complete, provenance-validated lifecycle transitions")


def _validate_capa_action_insert(mapper, connection, target) -> None:
    """Only permit a complete, proposed CAPA action to enter the controlled workflow."""
    for field in ("nonconformity_id", "owner_id", "proposed_by"):
        value = getattr(target, field)
        if type(value) is not int or value <= 0:
            raise ValueError("CAPA action identifiers must be positive integers")
    if target.owner_id == target.proposed_by:
        raise ValueError("CAPA action proposer cannot be its assigned owner")
    if target.action_type not in {"correction", "corrective", "preventive"}:
        raise ValueError("CAPA action type is invalid")
    if not isinstance(target.description, str) or len(target.description.strip()) < 10:
        raise ValueError("CAPA action requires a substantive description")
    if target.due_at is None or target.due_at.tzinfo is None or target.due_at.utcoffset() is None:
        raise ValueError("CAPA action due date must be timezone-aware")
    if target.proposed_at is None:
        target.proposed_at = utcnow()
    if target.proposed_at.tzinfo is None or target.proposed_at.utcoffset() is None:
        raise ValueError("CAPA action proposal timestamp must be timezone-aware")
    if target.status not in (None, "proposed"):
        raise ValueError("CAPA actions must be inserted in proposed status")
    target.status = "proposed"
    lifecycle_fields = (
        "approved_by", "approved_at", "approval_notes",
        "implementation_summary", "implementation_evidence",
        "implemented_by", "implemented_at", "verification_outcome",
        "verification_evidence", "verification_notes", "verified_by", "verified_at",
    )
    if any(getattr(target, field) is not None for field in lifecycle_fields):
        raise ValueError("A new CAPA action cannot contain approval, implementation or verification results")

    nc = connection.execute(
        text("SELECT status FROM nonconformities WHERE id = :nonconformity_id FOR UPDATE"),
        {"nonconformity_id": target.nonconformity_id},
    ).mappings().first()
    if nc is None or nc["status"] == "closed":
        raise ValueError("CAPA action must belong to an existing open nonconformity")

    if target.supersedes_action_id is not None:
        if type(target.supersedes_action_id) is not int or target.supersedes_action_id <= 0:
            raise ValueError("Superseded CAPA action identifier must be a positive integer")
        previous = connection.execute(
            text(
                "SELECT nonconformity_id, status FROM capa_actions "
                "WHERE id = :action_id"
            ),
            {"action_id": target.supersedes_action_id},
        ).mappings().first()
        if (
            previous is None
            or previous["nonconformity_id"] != target.nonconformity_id
            or previous["status"] != "ineffective"
        ):
            raise ValueError("A replacement CAPA must supersede an ineffective action from the same nonconformity")


def _block_capa_action_delete(mapper, connection, target) -> None:
    raise ValueError("CAPA actions are controlled quality records and cannot be deleted")


class CAPAAction(Base):
    """Controlled corrective/preventive action with independent approval and verification."""
    __tablename__ = "capa_actions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nonconformity_id: Mapped[int] = mapped_column(ForeignKey("nonconformities.id", ondelete="RESTRICT"), index=True)
    supersedes_action_id: Mapped[int | None] = mapped_column(ForeignKey("capa_actions.id"), index=True)
    action_type: Mapped[str] = mapped_column(String(20), index=True)
    description: Mapped[str] = mapped_column(Text)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(20), default="proposed", index=True)
    proposed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    proposed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    approved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    approval_notes: Mapped[str | None] = mapped_column(Text)
    implementation_summary: Mapped[str | None] = mapped_column(Text)
    implementation_evidence: Mapped[str | None] = mapped_column(String(1000))
    implemented_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    implemented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verification_outcome: Mapped[str | None] = mapped_column(String(20))
    verification_evidence: Mapped[str | None] = mapped_column(String(1000))
    verification_notes: Mapped[str | None] = mapped_column(Text)
    verified_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


def _block_append_only_update(mapper, connection, target) -> None:
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    if isinstance(target, NonconformityEvidence) and changed == {"event_id"}:
        history = state.attrs.event_id.history
        if (
            history.deleted == [None] and len(history.added) == 1
            and type(history.added[0]) is int and history.added[0] > 0
            and type(target.id) is int and target.id > 0
        ):
            event_row = connection.execute(
                text("""
                    SELECT nonconformity_id, event_type, actor_id, details,
                           details->>'evidence_id' AS evidence_id,
                           details->>'filename' AS filename,
                           details->>'sha256' AS sha256
                      FROM nonconformity_events
                     WHERE id = :id
                """),
                {"id": history.added[0]},
            ).mappings().first()
            details = event_row["details"] if event_row is not None and "details" in event_row else None
            if isinstance(details, str):
                try:
                    details = json.loads(details)
                except (TypeError, ValueError):
                    details = None
            evidence_id = event_row.get("evidence_id") if event_row is not None else None
            filename = event_row.get("filename") if event_row is not None else None
            sha256 = event_row.get("sha256") if event_row is not None else None
            if isinstance(details, dict):
                evidence_id = evidence_id if evidence_id is not None else details.get("evidence_id")
                filename = filename if filename is not None else details.get("filename")
                sha256 = sha256 if sha256 is not None else details.get("sha256")
            if (
                event_row is not None
                and event_row["nonconformity_id"] == target.nonconformity_id
                and event_row["event_type"] == "evidence_uploaded"
                and event_row["actor_id"] == target.uploaded_by
                and str(evidence_id) == str(target.id)
                and filename == target.original_filename
                and sha256 == target.sha256
            ):
                return
    if isinstance(target, NonconformityEvidence):
        raise ValueError("NonconformityEvidence is append-only; create a correction or a new event instead")
    raise ValueError(f"{type(target).__name__} is append-only; create a correction or a new event instead")


def _block_append_only_delete(mapper, connection, target) -> None:
    raise ValueError(f"{type(target).__name__} is append-only and cannot be deleted")


def _block_capa_extension_mutation(mapper, connection, target) -> None:
    state = inspect(target)
    changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
    allowed = {"status", "reviewed_by", "reviewed_at", "review_notes"}
    status_history = state.attrs.status.history
    if (
        changed
        and changed.issubset(allowed)
        and status_history.deleted == ["pending"]
        and len(status_history.added) == 1
        and status_history.added[0] in {"approved", "rejected"}
        and isinstance(target.reviewed_by, int)
        and not isinstance(target.reviewed_by, bool)
        and target.reviewed_by > 0
        and target.reviewed_by != target.requested_by
        and target.reviewed_at is not None
        and target.reviewed_at.tzinfo is not None
        and target.reviewed_at.utcoffset() is not None
        and isinstance(target.review_notes, str)
        and target.review_notes.strip()
    ):
        return
    raise ValueError("CAPADueDateExtension permits only one pending-to-final independent review with timezone-aware provenance")


class NonconformityEvent(Base):
    """Append-only timeline of nonconformity investigation and CAPA workflow events."""
    __tablename__ = "nonconformity_events"
    __table_args__ = (Index("ix_nonconformity_events_nc_created", "nonconformity_id", "created_at"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nonconformity_id: Mapped[int] = mapped_column(ForeignKey("nonconformities.id", ondelete="RESTRICT"), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(60), nullable=False, index=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class NonconformityEvidence(Base):
    """Immutable original evidence attachment for an investigation record."""
    __tablename__ = "nonconformity_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    nonconformity_id: Mapped[int] = mapped_column(ForeignKey("nonconformities.id", ondelete="RESTRICT"), nullable=False, index=True)
    event_id: Mapped[int | None] = mapped_column(ForeignKey("nonconformity_events.id", ondelete="RESTRICT"), nullable=True, index=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    media_type: Mapped[str] = mapped_column(String(100), nullable=False)
    size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    storage_key: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    evidence_type: Mapped[str] = mapped_column(String(60), nullable=False, default="investigation")
    description: Mapped[str | None] = mapped_column(Text)
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CAPADueDateExtension(Base):
    """Append-only approval record for a requested CAPA due-date change."""
    __tablename__ = "capa_due_date_extensions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    action_id: Mapped[int] = mapped_column(ForeignKey("capa_actions.id", ondelete="RESTRICT"), nullable=False, index=True)
    previous_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    requested_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_reference: Mapped[str] = mapped_column(String(1000), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending", index=True)
    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    reviewed_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[str | None] = mapped_column(Text)


class CAPAReminder(Base):
    """Deduplicated in-app reminder generated from an approved CAPA due date."""
    __tablename__ = "capa_reminders"
    __table_args__ = (
        UniqueConstraint("action_id", "recipient_id", "reminder_type", "due_at_snapshot", name="uq_capa_reminder_recipient_window"),
        Index("ix_capa_reminders_recipient_read", "recipient_id", "read_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    action_id: Mapped[int] = mapped_column(ForeignKey("capa_actions.id", ondelete="RESTRICT"), nullable=False, index=True)
    recipient_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    reminder_type: Mapped[str] = mapped_column(String(30), nullable=False)
    due_at_snapshot: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    message: Mapped[str] = mapped_column(String(1000), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class CAPAEvidenceLink(Base):
    """Append-only link from a CAPA action to immutable NC investigation evidence."""
    __tablename__ = "capa_evidence_links"
    __table_args__ = (Index("ix_capa_evidence_links_action", "action_id"), Index("ix_capa_evidence_links_evidence", "evidence_id"), UniqueConstraint("action_id", "evidence_id", name="uq_capa_evidence_action_evidence"))

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    action_id: Mapped[int] = mapped_column(ForeignKey("capa_actions.id", ondelete="RESTRICT"), nullable=False, index=True)
    evidence_id: Mapped[int] = mapped_column(ForeignKey("nonconformity_evidence.id", ondelete="RESTRICT"), nullable=False, index=True)
    link_type: Mapped[str] = mapped_column(String(30), nullable=False)
    note: Mapped[str | None] = mapped_column(Text)
    linked_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# Enforce append-only semantics for critical laboratory and quality evidence at ORM flush time.
for _append_only_model in (
    RawDataRecord, WorkflowReview, NonconformityEvent,
    NonconformityEvidence, CAPAEvidenceLink,
):
    event.listen(_append_only_model, "before_update", _block_append_only_update)
    event.listen(_append_only_model, "before_delete", _block_append_only_delete)

event.listen(DataCorrection, "before_delete", _block_append_only_delete)

# A CAPA extension request may be reviewed exactly once; request details stay immutable.
event.listen(CAPADueDateExtension, "before_update", _block_capa_extension_mutation)
event.listen(CAPADueDateExtension, "before_delete", _block_append_only_delete)
event.listen(Nonconformity, "before_insert", _validate_nonconformity_insert)
event.listen(Nonconformity, "before_update", _guard_nonconformity_update)
event.listen(Nonconformity, "before_delete", _block_nonconformity_delete)
event.listen(CAPAAction, "before_insert", _validate_capa_action_insert)
event.listen(CAPAAction, "before_update", _guard_capa_action_update)
event.listen(CAPAAction, "before_delete", _block_capa_action_delete)


event.listen(RawDataRecord, "before_insert", _validate_raw_data_insert)
event.listen(RawDataRecord, "before_update", _block_raw_data_mutation)
event.listen(RawDataRecord, "before_delete", _block_raw_data_mutation)
event.listen(DataCorrection, "before_insert", _validate_data_correction_insert)
event.listen(DataCorrection, "before_delete", _block_data_correction_delete)


event.listen(WorkflowReview, "before_insert", _validate_workflow_review_insert)
event.listen(WorkflowReview, "before_update", _block_workflow_review_mutation)
event.listen(WorkflowReview, "before_delete", _block_workflow_review_mutation)


event.listen(NonconformityEvidence, "before_insert", _validate_nonconformity_evidence_insert)
event.listen(CAPAEvidenceLink, "before_insert", _validate_capa_evidence_link_insert)


event.listen(NonconformityEvent, "before_insert", _validate_nonconformity_event_insert)
