from datetime import datetime
from math import isfinite
from pydantic import BaseModel,ConfigDict,Field,field_validator,model_validator
class EnvironmentalLimitCreate(BaseModel):
 limit_code:str=Field(min_length=3,max_length=80)
 location:str=Field(min_length=2,max_length=160)
 parameter:str=Field(min_length=2,max_length=80)
 unit:str=Field(min_length=1,max_length=40)
 minimum_value:float|None=None
 maximum_value:float|None=None
 effective_from:datetime
 effective_until:datetime|None=None
 method_reference:str=Field(min_length=5,max_length=3000)
 @field_validator("minimum_value","maximum_value",mode="before")
 @classmethod
 def reject_boolean_bounds(cls,value):
  if isinstance(value,bool):raise ValueError("Environmental bounds must be numeric, not boolean")
  return value
 @model_validator(mode="after")
 def validate_bounds(self):
  if self.minimum_value is None and self.maximum_value is None:raise ValueError("At least one environmental limit bound is required")
  if any(value is not None and not isfinite(value) for value in (self.minimum_value,self.maximum_value)):raise ValueError("Environmental limit values must be finite numbers")
  if self.minimum_value is not None and self.maximum_value is not None and self.minimum_value>=self.maximum_value:raise ValueError("Minimum must be below maximum")
  if self.effective_from.tzinfo is None or (self.effective_until and self.effective_until.tzinfo is None):raise ValueError("Effective dates must include timezone")
  if self.effective_until and self.effective_until<=self.effective_from:raise ValueError("Effective end must be after start")
  return self
class EnvironmentalReadingCreate(BaseModel):
 limit_id:int=Field(gt=0)
 measured_value:float
 measured_at:datetime
 instrument_reference:str=Field(min_length=2,max_length=160)
 notes:str|None=Field(default=None,max_length=3000)
 @field_validator("limit_id",mode="before")
 @classmethod
 def reject_boolean_limit_id(cls,value):
  if isinstance(value,bool):raise ValueError("limit_id must not be a boolean")
  return value
 @field_validator("measured_value",mode="before")
 @classmethod
 def reject_boolean_measured_value(cls,value):
  if isinstance(value,bool):raise ValueError("measured_value must be numeric, not boolean")
  return value
 @model_validator(mode="after")
 def aware(self):
  if self.measured_at.tzinfo is None:raise ValueError("Measurement timestamp must include timezone")
  if not isfinite(self.measured_value):raise ValueError("Measured value must be a finite number")
  return self
class EnvironmentalLimitReview(BaseModel):
 status:str=Field(pattern="^(approved|rejected)$")
 conclusion:str=Field(min_length=20,max_length=3000)
class EnvironmentalLimitView(BaseModel):
 model_config=ConfigDict(from_attributes=True)
 id:int;limit_code:str;location:str;parameter:str;unit:str;minimum_value:float|None;maximum_value:float|None;effective_from:datetime;effective_until:datetime|None;method_reference:str;status:str;created_by:int;reviewed_by:int|None;reviewed_at:datetime|None;review_conclusion:str|None;created_at:datetime
class EnvironmentalReadingView(BaseModel):
 model_config=ConfigDict(from_attributes=True)
 id:int;limit_id:int;measured_value:float;measured_at:datetime;instrument_reference:str;notes:str|None;within_limits:bool;nonconformity_id:int|None;recorded_by:int;recorded_at:datetime


class EnvironmentalImpactAssessmentReview(BaseModel):
 outcome:str=Field(pattern="^(no_impact|impact_confirmed|inconclusive)$")
 rationale:str=Field(min_length=20,max_length=3000)
 reviewed_task_ids:list[int]=Field(default_factory=list,max_length=500)
 reviewed_usage_record_ids:list[int]=Field(default_factory=list,max_length=1000)
 evidence_reference:str|None=Field(default=None,max_length=1000)
 @field_validator("reviewed_task_ids","reviewed_usage_record_ids",mode="before")
 @classmethod
 def reject_boolean_review_ids(cls,value):
  if isinstance(value,list) and any(isinstance(item,bool) for item in value):
   raise ValueError("Reviewed record IDs must be integers, not booleans")
  return value
 @model_validator(mode="after")
 def validate_decision_scope(self):
  if any(value <= 0 for value in self.reviewed_task_ids + self.reviewed_usage_record_ids):
   raise ValueError("Reviewed task and equipment usage record IDs must be positive")
  if len(set(self.reviewed_task_ids))!=len(self.reviewed_task_ids):
   raise ValueError("Reviewed task IDs must be unique")
  if len(set(self.reviewed_usage_record_ids))!=len(self.reviewed_usage_record_ids):
   raise ValueError("Reviewed equipment usage record IDs must be unique")
  if self.outcome=="impact_confirmed" and not (self.reviewed_task_ids or self.reviewed_usage_record_ids):
   raise ValueError("Confirmed impact requires at least one affected task or equipment usage record")
  if self.outcome=="no_impact" and (self.reviewed_task_ids or self.reviewed_usage_record_ids):
   raise ValueError("No-impact conclusion cannot list affected tasks or equipment usage records")
  return self
