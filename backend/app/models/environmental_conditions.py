"""Manual laboratory environmental condition limits and immutable readings."""
from datetime import datetime,timezone
from sqlalchemy import Boolean,DateTime,ForeignKey,Integer,Float,String,Text
from sqlalchemy.orm import Mapped,mapped_column
from sqlalchemy import event
from app.models.base import Base
def utcnow():return datetime.now(timezone.utc)
class EnvironmentalConditionLimit(Base):
 __tablename__="environmental_condition_limits"
 id:Mapped[int]=mapped_column(Integer,primary_key=True)
 limit_code:Mapped[str]=mapped_column(String(80),unique=True,index=True)
 location:Mapped[str]=mapped_column(String(160),index=True)
 parameter:Mapped[str]=mapped_column(String(80),index=True)
 unit:Mapped[str]=mapped_column(String(40))
 minimum_value:Mapped[float|None]=mapped_column(Float)
 maximum_value:Mapped[float|None]=mapped_column(Float)
 effective_from:Mapped[datetime]=mapped_column(DateTime(timezone=True))
 effective_until:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
 method_reference:Mapped[str]=mapped_column(Text)
 status:Mapped[str]=mapped_column(String(24),default="draft",index=True)
 created_by:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 reviewed_by:Mapped[int|None]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 reviewed_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True))
 review_conclusion:Mapped[str|None]=mapped_column(Text)
 created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)
class EnvironmentalConditionReading(Base):
 __tablename__="environmental_condition_readings"
 id:Mapped[int]=mapped_column(Integer,primary_key=True)
 limit_id:Mapped[int]=mapped_column(ForeignKey("environmental_condition_limits.id",ondelete="RESTRICT"),index=True)
 measured_value:Mapped[float]=mapped_column(Float)
 measured_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),index=True)
 instrument_reference:Mapped[str]=mapped_column(String(160))
 notes:Mapped[str|None]=mapped_column(Text)
 within_limits:Mapped[bool]=mapped_column(Boolean,index=True)
 nonconformity_id:Mapped[int|None]=mapped_column(ForeignKey("nonconformities.id",ondelete="RESTRICT"),index=True)
 recorded_by:Mapped[int]=mapped_column(ForeignKey("users.id",ondelete="RESTRICT"))
 recorded_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),default=utcnow)

def _block_environment_reading_mutation(mapper, connection, target):
    raise ValueError("EnvironmentalConditionReading is append-only and cannot be updated")

def _block_environment_reading_delete(mapper, connection, target):
    raise ValueError("EnvironmentalConditionReading is append-only and cannot be deleted")

event.listen(EnvironmentalConditionReading, "before_update", _block_environment_reading_mutation)
event.listen(EnvironmentalConditionReading, "before_delete", _block_environment_reading_delete)
