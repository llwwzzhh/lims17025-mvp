from datetime import datetime
from pydantic import BaseModel,ConfigDict,Field
class AuditFindingConvert(BaseModel):
 nc_code:str=Field(min_length=3,max_length=80)
 owner_id:int
 due_at:datetime
 risk_level:str=Field(pattern="^(low|medium|high|critical)$")
 risk_assessment:str=Field(min_length=10,max_length=4000)
 immediate_action:str=Field(min_length=10,max_length=4000)
class AuditFindingLinkView(BaseModel):
 model_config=ConfigDict(from_attributes=True)
 id:int
 audit_id:int
 finding_code:str
 nonconformity_id:int
 linked_by:int
 linked_at:datetime
