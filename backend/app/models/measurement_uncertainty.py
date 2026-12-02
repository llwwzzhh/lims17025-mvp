"""Measurement uncertainty budgets linked to approved method validation."""
from datetime import datetime,timezone
from sqlalchemy import DateTime,ForeignKey,Integer,JSON,String,Float,Text
from sqlalchemy.orm import Mapped,mapped_column
from app.models.base import Base
def utcnow():return datetime.now(timezone.utc)
class MeasurementUncertaintyAssessment(Base):
 __tablename__="measurement_uncertainty_assessments"
 id:Mapped[int]=mapped_column(Integer,primary_key=True)
 assessment_code:Mapped[str]=mapped_column(String(80),unique=True,index=True)
 method_validation_id:Mapped[int]=mapped_column(ForeignKey("method_validations.id",ondelete="RESTRICT"),index=True)
 measurand:Mapped[str]=mapped_column(String(200))
 measurement_range:Mapped[str]=mapped_column(String(200))
 unit:Mapped[str]=mapped_column(String(40))
 budget_components:Mapped[list]=mapped_column(JSON,default=list)
 combined_standard_uncertainty:Mapped[float]=mapped_column(Float)
 coverage_factor:Mapped[float]=mapped_column(Float)
 expanded_uncertainty:Mapped[float]=mapped_column(Float)
 effective_degrees_of_freedom:Mapped[float|None]=mapped_column(Float,nullable=True)
 confidence_level:Mapped[str]=mapped_column(String(40))
 decision_rule:Mapped[str]=mapped_column(Text)
 status:Mapped[str]=mapped_column(String(24),default="draft",index=True)
 conclusion:Mapped[str|None]=mapped_column(Text)
 created_by:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 reviewed_by:Mapped[int|None]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 reviewed_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)
