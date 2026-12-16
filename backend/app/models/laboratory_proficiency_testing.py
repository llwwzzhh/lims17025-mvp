"""Proficiency testing and interlaboratory comparison records."""
from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, JSON, String, Text, event
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base

def utcnow():
    return datetime.now(timezone.utc)

class ProficiencyTestingProgram(Base):
    __tablename__ = "proficiency_testing_programs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    program_code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    program_type: Mapped[str] = mapped_column(String(20), index=True)
    provider_name: Mapped[str] = mapped_column(String(240))
    round_reference: Mapped[str] = mapped_column(String(160))
    product_family: Mapped[str] = mapped_column(String(160))
    test_stage: Mapped[str] = mapped_column(String(40))
    measurand: Mapped[str] = mapped_column(String(240))
    method_reference: Mapped[str] = mapped_column(String(240))
    planned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    evaluation_criteria: Mapped[dict] = mapped_column(JSON)
    risk_level: Mapped[str | None] = mapped_column(String(16))
    participation_rationale: Mapped[str | None] = mapped_column(Text)
    participation_frequency_months: Mapped[int | None] = mapped_column(Integer)
    interim_monitoring_plan: Mapped[str | None] = mapped_column(Text)
    strategy_review_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    notes: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="planned", index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class ProficiencyTestingSubmission(Base):
    __tablename__ = "proficiency_testing_submissions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("proficiency_testing_programs.id", ondelete="RESTRICT"), index=True)
    result_value: Mapped[float] = mapped_column()
    result_unit: Mapped[str] = mapped_column(String(80))
    submitted_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    evidence_filename: Mapped[str] = mapped_column(String(240))
    evidence_sha256: Mapped[str] = mapped_column(String(64))
    evidence_reference: Mapped[str] = mapped_column(String(500))
    evidence_file_id: Mapped[int | None] = mapped_column(ForeignKey("proficiency_testing_evidence_files.id", ondelete="RESTRICT"))
    result_note: Mapped[str] = mapped_column(Text)
    supersedes_submission_id: Mapped[int | None] = mapped_column(ForeignKey("proficiency_testing_submissions.id", ondelete="RESTRICT"))
    correction_reason: Mapped[str | None] = mapped_column(Text)

class ProficiencyTestingEvaluation(Base):
    __tablename__ = "proficiency_testing_evaluations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("proficiency_testing_programs.id", ondelete="RESTRICT"), index=True)
    submission_id: Mapped[int] = mapped_column(ForeignKey("proficiency_testing_submissions.id", ondelete="RESTRICT"), unique=True)
    assigned_value: Mapped[float] = mapped_column()
    assigned_unit: Mapped[str] = mapped_column(String(80))
    evaluation_method: Mapped[str] = mapped_column(String(16), default="z_score")
    proficiency_sd: Mapped[float | None] = mapped_column(nullable=True)
    lab_expanded_uncertainty: Mapped[float | None] = mapped_column(nullable=True)
    provider_expanded_uncertainty: Mapped[float | None] = mapped_column(nullable=True)
    common_coverage_factor: Mapped[float | None] = mapped_column(nullable=True)
    score: Mapped[float] = mapped_column()
    outcome: Mapped[str] = mapped_column(String(24), index=True)
    provider_criteria: Mapped[dict] = mapped_column(JSON)
    evaluated_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    evaluated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class ProficiencyTestingReview(Base):
    __tablename__ = "proficiency_testing_reviews"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    evaluation_id: Mapped[int] = mapped_column(ForeignKey("proficiency_testing_evaluations.id", ondelete="RESTRICT"), unique=True)
    reviewed_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    review_notes: Mapped[str] = mapped_column(Text)
    reviewed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class ProficiencyTestingEvent(Base):
    __tablename__ = "proficiency_testing_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("proficiency_testing_programs.id", ondelete="RESTRICT"), index=True)
    event_type: Mapped[str] = mapped_column(String(40))
    actor_user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    notes: Mapped[str] = mapped_column(Text)
    event_data: Mapped[dict] = mapped_column(JSON, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class ProficiencyTestingNCLink(Base):
    __tablename__ = "proficiency_testing_nc_links"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    evaluation_id: Mapped[int] = mapped_column(ForeignKey("proficiency_testing_evaluations.id", ondelete="RESTRICT"), unique=True)
    nonconformity_id: Mapped[int] = mapped_column(ForeignKey("nonconformities.id", ondelete="RESTRICT"))
    rationale: Mapped[str] = mapped_column(Text)
    linked_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    linked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

def _immutable(mapper, connection, target):
    raise ValueError("PT/ILC evidence is append-only; create a superseding record")

def _validate_program(mapper, connection, target):
    if target.program_type not in {"pt", "ilc"}:
        raise ValueError("program_type must be pt or ilc")
    if not target.planned_at or not target.due_at or target.due_at <= target.planned_at:
        raise ValueError("PT/ILC due date must follow its planned date")
    if not isinstance(target.evaluation_criteria, dict) or not target.evaluation_criteria:
        raise ValueError("Provider evaluation criteria are required")
    if not isinstance(target.notes, str) or len(target.notes.strip()) < 5:
        raise ValueError("Program notes are required")
    if target.risk_level not in {"low", "medium", "high"}:
        raise ValueError("PT/ILC participation risk level is required")
    if not isinstance(target.participation_rationale, str) or len(target.participation_rationale.strip()) < 20:
        raise ValueError("PT/ILC participation rationale must be substantive")
    if type(target.participation_frequency_months) is not int or not 1 <= target.participation_frequency_months <= 60:
        raise ValueError("PT/ILC participation frequency must be between 1 and 60 months")
    if not isinstance(target.interim_monitoring_plan, str) or len(target.interim_monitoring_plan.strip()) < 20:
        raise ValueError("Interim monitoring plan must be substantive")
    if (not target.strategy_review_due_at or target.strategy_review_due_at.tzinfo is None
        or target.strategy_review_due_at.utcoffset() is None or target.strategy_review_due_at <= target.planned_at
        or target.strategy_review_due_at <= utcnow()):
        raise ValueError("PT/ILC strategy review due date must be timezone-aware and follow the planned date")

def _protect_program_update(mapper, connection, target):
    from sqlalchemy import inspect
    state = inspect(target)
    changed = {attr.key for attr in state.attrs if attr.history.has_changes()}
    if changed != {"status"}:
        raise ValueError("PT/ILC program details are immutable; only status may change")
    allowed = {
        "planned": {"in_progress", "submitted", "closed"},
        "in_progress": {"submitted", "closed"},
        "submitted": {"evaluated", "closed"},
        "evaluated": {"closed", "submitted"},
        "closed": set(),
    }
    history = state.attrs.status.history
    previous = history.deleted[0] if history.deleted else None
    if target.status not in allowed.get(previous, set()):
        raise ValueError("Invalid PT/ILC program status transition")

for cls in (ProficiencyTestingSubmission, ProficiencyTestingEvaluation, ProficiencyTestingReview, ProficiencyTestingEvent, ProficiencyTestingNCLink):
    event.listen(cls, "before_update", _immutable)
    event.listen(cls, "before_delete", _immutable)
event.listen(ProficiencyTestingProgram, "before_insert", _validate_program)
event.listen(ProficiencyTestingProgram, "before_update", _protect_program_update)
event.listen(ProficiencyTestingProgram, "before_delete", _immutable)


class ProficiencyTestingEvidenceFile(Base):
    __tablename__ = "proficiency_testing_evidence_files"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("proficiency_testing_programs.id", ondelete="RESTRICT"), index=True)
    storage_key: Mapped[str] = mapped_column(String(64), unique=True)
    file_name: Mapped[str] = mapped_column(String(240))
    content_type: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    evidence_type: Mapped[str] = mapped_column(String(30), default="result_source")
    uploaded_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


def _validate_ptilc_evidence_file_insert(mapper, connection, target):
    if target.evidence_type is None:
        target.evidence_type = "result_source"
    if type(target.program_id) is not int or target.program_id <= 0 or type(target.uploaded_by) is not int or target.uploaded_by <= 0:
        raise ValueError("PT/ILC evidence file requires valid program and uploader IDs")
    if not isinstance(target.storage_key, str) or len(target.storage_key) != 32:
        raise ValueError("PT/ILC evidence storage key is invalid")
    if not isinstance(target.sha256, str) or len(target.sha256) != 64 or any(ch not in "0123456789abcdef" for ch in target.sha256):
        raise ValueError("PT/ILC evidence SHA-256 is invalid")
    if type(target.size_bytes) is not int or target.size_bytes <= 0:
        raise ValueError("PT/ILC evidence file must not be empty")
    if not isinstance(target.file_name, str) or not target.file_name.strip():
        raise ValueError("PT/ILC evidence filename is required")
    if target.evidence_type not in {"result_source", "correction_source", "provider_report"}:
        raise ValueError("PT/ILC evidence type is invalid")


event.listen(ProficiencyTestingEvidenceFile, "before_insert", _validate_ptilc_evidence_file_insert)
event.listen(ProficiencyTestingEvidenceFile, "before_update", _immutable)
event.listen(ProficiencyTestingEvidenceFile, "before_delete", _immutable)


class ProficiencyTestingItem(Base):
    """A separately traceable measurand/method within a PT/ILC round."""
    __tablename__ = "proficiency_testing_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("proficiency_testing_programs.id", ondelete="RESTRICT"), index=True)
    item_code: Mapped[str] = mapped_column(String(80))
    measurand: Mapped[str] = mapped_column(String(240))
    method_reference: Mapped[str] = mapped_column(String(240))
    result_type: Mapped[str] = mapped_column(String(16), default="numeric")
    result_unit: Mapped[str | None] = mapped_column(String(80), nullable=True)
    evaluation_criteria: Mapped[dict] = mapped_column(JSON)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

class ProficiencyTestingSample(Base):
    """A separately traceable PT/ILC sample supplied for a round."""
    __tablename__ = "proficiency_testing_samples"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("proficiency_testing_programs.id", ondelete="RESTRICT"), index=True)
    sample_code: Mapped[str] = mapped_column(String(100))
    product_family: Mapped[str] = mapped_column(String(160))
    sample_description: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

def _validate_ptilc_child_insert(mapper, connection, target):
    if type(target.program_id) is not int or target.program_id <= 0:
        raise ValueError("PT/ILC child record requires a valid program")
    if type(target.created_by) is not int or target.created_by <= 0:
        raise ValueError("PT/ILC child record requires a valid creator")
    if isinstance(target, ProficiencyTestingItem):
        if target.result_type not in {"numeric", "qualitative"}:
            raise ValueError("PT/ILC result type must be numeric or qualitative")
        if not isinstance(target.item_code, str) or not target.item_code.strip():
            raise ValueError("PT/ILC item code is required")
        if not isinstance(target.measurand, str) or len(target.measurand.strip()) < 2:
            raise ValueError("PT/ILC item measurand is required")
        if not isinstance(target.method_reference, str) or len(target.method_reference.strip()) < 2:
            raise ValueError("PT/ILC item method reference is required")
        if not isinstance(target.evaluation_criteria, dict) or not target.evaluation_criteria:
            raise ValueError("PT/ILC item requires provider-defined evaluation criteria")
        if target.result_type == "numeric" and (not isinstance(target.result_unit, str) or not target.result_unit.strip()):
            raise ValueError("Numeric PT/ILC item requires a result unit")
        if target.result_type == "qualitative" and target.result_unit is not None:
            raise ValueError("Qualitative PT/ILC item must not define a numeric unit")
    else:
        if not isinstance(target.sample_code, str) or not target.sample_code.strip():
            raise ValueError("PT/ILC sample code is required")
        if not isinstance(target.product_family, str) or not target.product_family.strip():
            raise ValueError("PT/ILC sample product family is required")
        if not isinstance(target.sample_description, str) or len(target.sample_description.strip()) < 5:
            raise ValueError("PT/ILC sample description is required")

for cls in (ProficiencyTestingItem, ProficiencyTestingSample):
    event.listen(cls, "before_insert", _validate_ptilc_child_insert)
    event.listen(cls, "before_update", _immutable)
    event.listen(cls, "before_delete", _immutable)
