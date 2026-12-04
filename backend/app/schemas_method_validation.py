from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
class MethodValidationCreate(BaseModel):
    validation_code:str=Field(min_length=3,max_length=80)
    method_document_id:int
    method_version:str=Field(min_length=1,max_length=40)
    activity_type:str=Field(pattern="^(verification|validation)$")
    intended_use:str=Field(min_length=10,max_length=3000)
    product_family:str=Field(min_length=2,max_length=120)
    test_stage:str=Field(min_length=2,max_length=60)
    characteristics:dict=Field(min_length=1)
    acceptance_criteria:dict=Field(min_length=1)
    protocol_reference:str=Field(min_length=3,max_length=1000)
    evidence_references:list[str]=Field(min_length=1)

    @field_validator("validation_code", "method_version", "intended_use", "product_family", "test_stage", "protocol_reference", mode="before")
    @classmethod
    def trim_required_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @model_validator(mode="after")
    def trim_refs(self):
        self.evidence_references=[x.strip() for x in self.evidence_references if x.strip()]
        if not self.evidence_references: raise ValueError("At least one evidence reference is required")
        return self
class MethodValidationReview(BaseModel):
    conclusion:str=Field(min_length=20,max_length=4000)
    status:str=Field(pattern="^(approved|rejected|needs_action)$")
class MethodValidationView(BaseModel):
    model_config=ConfigDict(from_attributes=True)
    id:int
    validation_code:str
    method_document_id:int
    method_version:str
    activity_type:str
    intended_use:str
    product_family:str
    test_stage:str
    characteristics:dict
    acceptance_criteria:dict
    protocol_reference:str
    evidence_references:list
    conclusion:str|None
    status:str
    created_by:int
    reviewed_by:int|None
    reviewed_at:datetime|None
    created_at:datetime
