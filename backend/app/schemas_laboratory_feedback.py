"""Schemas for internal laboratory feedback and defect tracking."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


FeedbackSeverity = Literal["critical", "high", "medium", "low"]
FeedbackStatus = Literal["submitted", "triaged", "in_progress", "resolved", "closed", "rejected"]


class LaboratoryFeedbackCreate(BaseModel):
    title: str = Field(min_length=4, max_length=240)
    description: str = Field(min_length=10, max_length=12000)
    category: str = Field(default="other", min_length=2, max_length=80)
    severity: FeedbackSeverity = "medium"

    @field_validator("title", "description", "category", mode="before")
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value


class LaboratoryFeedbackTransition(BaseModel):
    status: FeedbackStatus
    severity: FeedbackSeverity | None = None
    assigned_to_user_id: int | None = None
    resolution_notes: str | None = Field(default=None, max_length=4000)

    @field_validator("resolution_notes", mode="before")
    @classmethod
    def trim_notes(cls, value):
        return value.strip() if isinstance(value, str) else value


class LaboratoryFeedbackView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    title: str
    description: str
    category: str
    severity: str
    status: str
    created_by: int
    assigned_to_user_id: int | None
    resolution_notes: str | None
    resolved_at: datetime | None
    closed_at: datetime | None
    created_at: datetime
    updated_at: datetime


class LaboratoryFeedbackScreenshotView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    feedback_id: int
    file_name: str
    content_type: str
    size_bytes: int
    sha256: str
    uploaded_by: int
    uploaded_at: datetime


class LaboratoryFeedbackEventView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    feedback_id: int
    actor_user_id: int
    event_type: str
    from_status: str | None
    to_status: str | None
    note: str | None
    created_at: datetime
