"""Personnel authorization API schemas."""
from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field, model_validator


class AuthorizationCreate(BaseModel):
    user_id: int
    test_type: str = Field(min_length=1, max_length=120)
    method_code: str = Field(min_length=1, max_length=120)
    scope_description: str = Field(min_length=1)
    valid_from: datetime
    valid_until: datetime | None = None
    evidence_reference: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def validate_period(self):
        if self.valid_until is not None:
            valid_from = self.valid_from
            valid_until = self.valid_until
            if valid_from.tzinfo is None:
                valid_from = valid_from.replace(tzinfo=timezone.utc)
            if valid_until.tzinfo is None:
                valid_until = valid_until.replace(tzinfo=timezone.utc)
            if valid_until <= valid_from:
                raise ValueError("valid_until must be later than valid_from")
        return self


class AuthorizationView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    test_type: str
    method_code: str
    scope_description: str
    status: str
    valid_from: datetime
    valid_until: datetime | None
    authorized_by: int
    evidence_reference: str | None
    created_at: datetime



class CompetenceAssessmentCreate(BaseModel):
    user_id: int
    test_type: str = Field(min_length=1, max_length=120)
    method_code: str = Field(min_length=1, max_length=120)
    assessment_type: str = Field(pattern="^(training|practical|witness|proficiency|periodic_review)$")
    outcome: str = Field(pattern="^(competent|not_yet_competent|restricted)$")
    assessment_notes: str = Field(min_length=20, max_length=4000)
    evidence_reference: str = Field(min_length=3, max_length=500)
    assessed_at: datetime
    review_due_at: datetime | None = None

    @model_validator(mode="after")
    def validate_review_date(self):
        assessed = self.assessed_at if self.assessed_at.tzinfo else self.assessed_at.replace(tzinfo=timezone.utc)
        if assessed > datetime.now(timezone.utc):
            raise ValueError("assessed_at cannot be in the future")
        if self.review_due_at:
            review_due = self.review_due_at if self.review_due_at.tzinfo else self.review_due_at.replace(tzinfo=timezone.utc)
            if review_due <= assessed:
                raise ValueError("review_due_at must be later than assessed_at")
        return self


class CompetenceAssessmentView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    user_id: int
    test_type: str
    method_code: str
    assessment_type: str
    outcome: str
    assessment_notes: str
    evidence_reference: str
    assessed_at: datetime
    review_due_at: datetime | None
    assessor_id: int
    created_at: datetime
