import pytest
from pydantic import ValidationError
from app.schemas_environmental_conditions import EnvironmentalLimitCreate,EnvironmentalReadingCreate

def test_environmental_limit_requires_valid_bounds_and_timezone():
 payload=EnvironmentalLimitCreate(limit_code="ENV-TEMP-001",location="Reliability lab",parameter="temperature",unit="C",minimum_value=18,maximum_value=28,effective_from="2026-12-01T00:00:00Z",method_reference="Controlled laboratory environmental monitoring procedure rev 2")
 assert payload.minimum_value==18
 with pytest.raises(ValidationError):
  EnvironmentalLimitCreate(**{**payload.model_dump(),"minimum_value":29})
 with pytest.raises(ValidationError):
  EnvironmentalLimitCreate(**{**payload.model_dump(),"effective_from":"2026-12-01T00:00:00"})

def test_environmental_reading_requires_timezone_and_instrument_reference():
 EnvironmentalReadingCreate(limit_id=1,measured_value=23,measured_at="2026-12-01T10:00:00Z",instrument_reference="ENV-METER-01")
 with pytest.raises(ValidationError):
  EnvironmentalReadingCreate(limit_id=1,measured_value=23,measured_at="2026-12-01T10:00:00",instrument_reference="ENV-METER-01")

@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_environmental_limits_reject_non_finite_values(value):
 with pytest.raises(ValidationError,match="finite"):
  EnvironmentalLimitCreate(limit_code="ENV-TEMP-002",location="Reliability lab",parameter="temperature",unit="C",minimum_value=value,maximum_value=28,effective_from="2026-12-01T00:00:00Z",method_reference="Controlled laboratory environmental monitoring procedure rev 2")

@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_environmental_readings_reject_non_finite_values(value):
 with pytest.raises(ValidationError,match="finite"):
  EnvironmentalReadingCreate(limit_id=1,measured_value=value,measured_at="2026-12-01T10:00:00Z",instrument_reference="ENV-METER-01")


def test_environmental_limit_review_locks_all_limits_in_the_same_scope():
 from sqlalchemy.dialects import postgresql
 from app.api.environmental_conditions import _locked_environmental_limit_scope_query

 sql=str(_locked_environmental_limit_scope_query("Reliability lab","temperature").compile(dialect=postgresql.dialect())).lower()
 assert "for update" in sql
 assert "environmental_condition_limits.location" in sql
 assert "environmental_condition_limits.parameter" in sql
 assert "order by environmental_condition_limits.id" in sql


def test_approved_environmental_limit_overlap_query_checks_effective_period():
 from datetime import datetime,timezone,timedelta
 from sqlalchemy.dialects import postgresql
 from app.api.environmental_conditions import _overlapping_approved_environmental_limits_query
 from app.models.environmental_conditions import EnvironmentalConditionLimit

 item=EnvironmentalConditionLimit(
  id=10,location="Reliability lab",parameter="temperature",
  effective_from=datetime(2026,12,1,tzinfo=timezone.utc),
  effective_until=datetime(2027,1,1,tzinfo=timezone.utc),
 )
 sql=str(_overlapping_approved_environmental_limits_query(item).compile(dialect=postgresql.dialect())).lower()
 assert "status = " in sql
 assert "effective_until" in sql
 assert "effective_from" in sql
 assert "environmental_condition_limits.id !=" in sql
