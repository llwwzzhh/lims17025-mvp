from datetime import datetime
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator
class AuditFindingConvert(BaseModel):
 nc_code:str=Field(min_length=3,max_length=80)
 owner_id:int
 due_at:datetime
 risk_level:str=Field(pattern="^(low|medium|high|critical)$")
 risk_assessment:str=Field(min_length=10,max_length=4000)
 immediate_action:str=Field(min_length=10,max_length=4000)

 @field_validator("owner_id", mode="before")
 @classmethod
 def reject_boolean_owner_id(cls,value):
  if isinstance(value,bool):raise ValueError("owner_id must not be a boolean")
  return value

 @field_validator("nc_code", "risk_assessment", "immediate_action", mode="before")
 @classmethod
 def trim_required_text(cls,value):
  return value.strip() if isinstance(value,str) else value

 @model_validator(mode="after")
 def due_date_timezone(self):
  if self.due_at.tzinfo is None or self.due_at.utcoffset() is None:
   raise ValueError("Due date must include timezone")
  return self
class AuditFindingLinkView(BaseModel):
 model_config=ConfigDict(from_attributes=True)
 id:int
 audit_id:int
 finding_code:str
 nonconformity_id:int
 linked_by:int
 linked_at:datetime
