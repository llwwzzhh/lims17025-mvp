from datetime import datetime
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator
class MethodChangeImpactCreate(BaseModel):
 change_code:str=Field(min_length=3,max_length=80)
 method_document_id:int
 from_version:str=Field(min_length=1,max_length=40)
 to_version:str=Field(min_length=1,max_length=40)
 change_summary:str=Field(min_length=10,max_length=4000)
 technical_change_details:dict=Field(min_length=1)
 impact_evaluation:str=Field(min_length=30,max_length=5000)
 evidence_references:list[str]=Field(min_length=1)

 @field_validator("change_code", "from_version", "to_version", "change_summary", "impact_evaluation", mode="before")
 @classmethod
 def trim_required_text(cls, value):
  return value.strip() if isinstance(value, str) else value

 @field_validator("evidence_references", mode="before")
 @classmethod
 def trim_evidence_references(cls, value):
  return [item.strip() if isinstance(item, str) else item for item in value] if isinstance(value, list) else value
 @model_validator(mode="after")
 def validate_versions_and_evidence(self):
  if self.from_version==self.to_version:raise ValueError("Method change must move between different versions")
  self.evidence_references=[x.strip() for x in self.evidence_references if x.strip()]
  if not self.evidence_references:raise ValueError("At least one evidence reference is required")
  return self
class MethodChangeImpactReview(BaseModel):
 disposition:str=Field(pattern="^(no_impact|revalidation_required|retest_required|withdraw_method)$")
 review_conclusion:str=Field(min_length=30,max_length=5000)
 @model_validator(mode="after")
 def nonblank(self):
  if not self.review_conclusion.strip():raise ValueError("Review conclusion is required")
  return self
class MethodChangeImpactView(BaseModel):
 model_config=ConfigDict(from_attributes=True)
 id:int;change_code:str;method_document_id:int;from_version:str;to_version:str;change_summary:str;technical_change_details:dict;impact_evaluation:str;evidence_references:list;affected_template_ids:list;affected_task_ids:list;affected_report_ids:list;proposed_disposition:str|None;review_conclusion:str|None;status:str;created_by:int;created_at:datetime;reviewed_by:int|None;reviewed_at:datetime|None
