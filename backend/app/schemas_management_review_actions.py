from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator
class ManagementReviewActionCreate(BaseModel):
    review_id: int
    action_code: str = Field(min_length=3,max_length=80)
    description: str = Field(min_length=10,max_length=4000)
    owner_id: int
    due_at: datetime
class ManagementReviewActionUpdate(BaseModel):
    status: str = Field(pattern="^(in_progress|completed|cancelled)$")
    completion_evidence: str = Field(min_length=10,max_length=4000)

    @field_validator("completion_evidence", mode="before")
    @classmethod
    def trim_completion_evidence(cls, value):
        return value.strip() if isinstance(value, str) else value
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
