from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
class ManagementReviewActionCreate(BaseModel):
    review_id: int
    action_code: str = Field(min_length=3,max_length=80)
    description: str = Field(min_length=10,max_length=4000)
    owner_id: int
    due_at: datetime

    @field_validator("review_id", "owner_id", mode="before")
    @classmethod
    def reject_boolean_ids(cls, value):
        if isinstance(value, bool):
            raise ValueError("review_id and owner_id must be integers, not booleans")
        return value

    @field_validator("action_code", "description", mode="before")
    @classmethod
    def trim_required_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("due_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Management review action due_at must include a timezone")
        return value
class ManagementReviewActionUpdate(BaseModel):
    status: str = Field(pattern="^(in_progress|completed|cancelled)$")
    completion_evidence: str | None = Field(default=None, max_length=4000)
    cancellation_reason: str | None = Field(default=None, max_length=4000)

    @field_validator("completion_evidence", mode="before")
    @classmethod
    def trim_completion_evidence(cls, value):
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("cancellation_reason", mode="before")
    @classmethod
    def trim_cancellation_reason(cls, value):
        if isinstance(value, str):
            return value.strip() or None
        return value

    @model_validator(mode="after")
    def require_evidence_when_completed(self):
        if self.status == "completed" and (
            self.completion_evidence is None or len(self.completion_evidence) < 10
        ):
            raise ValueError("Completion evidence must contain at least 10 characters")
        if self.status == "cancelled" and (self.cancellation_reason is None or len(self.cancellation_reason) < 10):
            raise ValueError("Cancellation reason must contain at least 10 characters")
        if self.status != "cancelled" and self.cancellation_reason is not None:
            raise ValueError("Cancellation reason is only valid when cancelling an action")
        return self
class ManagementReviewActionView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id:int
    review_id:int
    action_code:str
    description:str
    owner_id:int
    due_at:datetime
    status:str
    completion_evidence:str|None
    created_by:int
    created_at:datetime
    updated_at:datetime
