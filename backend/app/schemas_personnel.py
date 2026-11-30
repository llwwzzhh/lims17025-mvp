"""Personnel authorization API schemas."""
from datetime import datetime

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
        if self.valid_until and self.valid_until <= self.valid_from:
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
