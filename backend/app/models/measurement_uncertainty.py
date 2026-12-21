"""Measurement uncertainty budgets linked to approved method validation."""
from datetime import datetime,timezone
from sqlalchemy import DateTime,ForeignKey,Integer,JSON,String,Float,Text,event,inspect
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


def _protect_uncertainty_assessment_update(mapper, connection, target) -> None:
 state = inspect(target)
 changed = {attribute.key for attribute in state.attrs if attribute.history.has_changes()}
 if not changed:
  return
 allowed = {"status", "conclusion", "reviewed_by", "reviewed_at"}
 status_history = state.attrs.status.history
 if (
  changed.issubset(allowed)
  and status_history.deleted == ["draft"]
  and status_history.added in (["approved"], ["rejected"], ["needs_action"])
  and target.conclusion
  and target.reviewed_by is not None
  and target.reviewed_by != target.created_by
  and target.reviewed_at is not None
  and target.reviewed_at.tzinfo is not None
  and target.reviewed_at.utcoffset() is not None
 ):
  return
 raise ValueError("Uncertainty budget and identity are immutable; create a new assessment revision instead")


def _block_uncertainty_assessment_delete(mapper, connection, target) -> None:
 raise ValueError("Measurement uncertainty assessments cannot be deleted; retain the review history")


event.listen(MeasurementUncertaintyAssessment, "before_update", _protect_uncertainty_assessment_update)
event.listen(MeasurementUncertaintyAssessment, "before_delete", _block_uncertainty_assessment_delete)
