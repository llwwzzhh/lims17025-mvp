from datetime import datetime
from pydantic import BaseModel,ConfigDict,Field,model_validator
class UncertaintyCreate(BaseModel):
 assessment_code:str=Field(min_length=3,max_length=80)
 method_validation_id:int
 measurand:str=Field(min_length=2,max_length=200)
 measurement_range:str=Field(min_length=2,max_length=200)
 unit:str=Field(min_length=1,max_length=40)
 budget_components:list[dict]=Field(min_length=1)
 combined_standard_uncertainty:float=Field(gt=0)
 coverage_factor:float=Field(gt=0,le=5)
 expanded_uncertainty:float=Field(gt=0)
 confidence_level:str=Field(min_length=2,max_length=40)
 decision_rule:str=Field(min_length=10,max_length=3000)
 @model_validator(mode="after")
 def check_budget(self):
  if self.expanded_uncertainty+1e-12 < self.combined_standard_uncertainty*self.coverage_factor:raise ValueError("Expanded uncertainty must not be below combined standard uncertainty × coverage factor")
  for item in self.budget_components:
   if not {"source","distribution","sensitivity_coefficient","standard_uncertainty"}.issubset(item):raise ValueError("Each budget component needs source, distribution, sensitivity_coefficient and standard_uncertainty")
  return self
class UncertaintyReview(BaseModel):
 status:str=Field(pattern="^(approved|rejected|needs_action)$")
 conclusion:str=Field(min_length=20,max_length=4000)
class UncertaintyView(BaseModel):
 model_config=ConfigDict(from_attributes=True)
 id:int;assessment_code:str;method_validation_id:int;measurand:str;measurement_range:str;unit:str;budget_components:list
 combined_standard_uncertainty:float;coverage_factor:float;expanded_uncertainty:float;confidence_level:str;decision_rule:str;status:str;conclusion:str|None;created_by:int;reviewed_by:int|None;reviewed_at:datetime|None;created_at:datetime
