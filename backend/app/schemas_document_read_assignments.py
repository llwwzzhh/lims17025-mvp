from datetime import datetime
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator
class DocumentReadAssignmentCreate(BaseModel):
 document_version_id:int
 user_id:int
 @field_validator("document_version_id", "user_id", mode="before")
 @classmethod
 def reject_boolean_ids(cls,value):
  if isinstance(value,bool):raise ValueError("Document version and user IDs must not be booleans")
  return value
 due_at:datetime|None=None
 @model_validator(mode="after")
 def timezone_aware(self):
  if self.due_at is not None and self.due_at.tzinfo is None:raise ValueError("Due date must include timezone")
  return self
class DocumentReadAcknowledge(BaseModel):
 acknowledgement_text:str=Field(min_length=15,max_length=2000)
class DocumentReadAssignmentView(BaseModel):
 model_config=ConfigDict(from_attributes=True)
 id:int;document_version_id:int;user_id:int;assigned_by:int;due_at:datetime|None;status:str;acknowledged_at:datetime|None;acknowledgement_text:str|None;created_at:datetime
