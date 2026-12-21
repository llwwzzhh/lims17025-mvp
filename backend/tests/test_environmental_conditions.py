import pytest
from pydantic import ValidationError
from app.schemas_environmental_conditions import EnvironmentalLimitCreate,EnvironmentalReadingCreate,EnvironmentalImpactAssessmentReview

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


def test_environmental_reading_uses_half_open_limit_effective_period():
 from datetime import datetime, timezone
 from app.api.environmental_conditions import _is_within_effective_period

 start = datetime(2026, 12, 1, tzinfo=timezone.utc)
 end = datetime(2027, 1, 1, tzinfo=timezone.utc)
 assert not _is_within_effective_period(start.replace(microsecond=0), start.replace(microsecond=1), end)
 assert _is_within_effective_period(start, start, end)
 assert _is_within_effective_period(datetime(2026, 12, 31, 23, 59, 59, tzinfo=timezone.utc), start, end)
 assert not _is_within_effective_period(end, start, end)
 assert _is_within_effective_period(end, start, None)


def test_environmental_reading_effective_period_normalizes_timezone_offsets():
 from datetime import datetime, timezone, timedelta
 from app.api.environmental_conditions import _is_within_effective_period

 start = datetime(2026, 12, 1, tzinfo=timezone.utc)
 end = datetime(2027, 1, 1, tzinfo=timezone.utc)
 same_as_end = datetime(2027, 1, 1, 9, tzinfo=timezone(timedelta(hours=9)))
 assert not _is_within_effective_period(same_as_end, start, end)


def test_environmental_excursion_timestamp_is_normalized_for_nc_identity_and_audit():
 from datetime import datetime, timezone, timedelta
 from app.api.environmental_conditions import as_utc

 measured = datetime(2026, 12, 7, 9, tzinfo=timezone(timedelta(hours=9)))
 normalized = as_utc(measured)
 assert normalized == datetime(2026, 12, 7, 0, tzinfo=timezone.utc)
 assert normalized.strftime('%Y%m%d%H%M%S') == '20261207000000'
 assert normalized.isoformat() == '2026-12-07T00:00:00+00:00'


def test_environmental_reading_audit_details_capture_observation_and_approved_limits():
 from datetime import datetime, timezone
 from types import SimpleNamespace
 from app.api.environmental_conditions import _environmental_reading_audit_details

 details = _environmental_reading_audit_details(
  limit=SimpleNamespace(id=5, limit_code="ENV-TEMP-05", location="Reliability lab",
                       parameter="temperature", unit="C", minimum_value=18, maximum_value=28,
                       effective_from=datetime(2026, 12, 1, tzinfo=timezone.utc),
                       effective_until=datetime(2027, 1, 1, tzinfo=timezone.utc),
                       method_reference="ENV-MON-PROC rev 2", status="approved",
                       created_by=3, created_at=datetime(2026, 11, 20, tzinfo=timezone.utc),
                       reviewed_by=4, reviewed_at=datetime(2026, 11, 25, tzinfo=timezone.utc),
                       review_conclusion="Approved for controlled monitoring"),
  measured_value=31.2, measured_at=datetime(2026, 12, 7, 1, tzinfo=timezone.utc),
  instrument_reference="ENV-METER-05", notes="Door opened during monitoring",
  within_limits=False, nonconformity_id=77,
 )
 assert details == {
  "limit_id": 5, "limit_code": "ENV-TEMP-05", "location": "Reliability lab",
  "parameter": "temperature",
  "approved_limit_snapshot": {
   "unit": "C", "minimum_value": 18, "maximum_value": 28,
   "effective_from": "2026-12-01T00:00:00+00:00",
   "effective_until": "2027-01-01T00:00:00+00:00",
   "method_reference": "ENV-MON-PROC rev 2", "status": "approved",
   "created_by": 3, "created_at": "2026-11-20T00:00:00+00:00",
   "reviewed_by": 4, "reviewed_at": "2026-11-25T00:00:00+00:00",
   "review_conclusion": "Approved for controlled monitoring",
  },
  "measured_value": 31.2,
  "measured_at": "2026-12-07T01:00:00+00:00", "unit": "C",
  "minimum_value": 18, "maximum_value": 28, "instrument_reference": "ENV-METER-05",
  "notes": "Door opened during monitoring", "within_limits": False, "nonconformity_id": 77,
  "environmental_excursion_quality_snapshot": None,
 }


def test_environmental_excursion_quality_snapshot_freezes_nc_and_detection_event():
 from types import SimpleNamespace
 from app.api.environmental_conditions import _environmental_excursion_quality_snapshot

 nc = SimpleNamespace(
  id=77, nc_code="ENV-ENV-TEMP-05-20261207010000",
  title="环境条件超限：Reliability lab temperature",
  description="监测值 31.2 C 超出批准范围 [18,28]",
  source="environmental_condition", risk_level="medium",
  risk_assessment="评估同期样品、设备和原始数据影响",
  immediate_action="暂停受影响区域检测并隔离样品",
  owner_id=8, status="open",
 )
 event = SimpleNamespace(
  id=91, event_type="environmental_excursion_detected",
  details={"limit_id": 5, "measured_value": 31.2, "instrument_reference": "ENV-METER-05"},
  actor_id=8,
 )
 snapshot = _environmental_excursion_quality_snapshot(nonconformity=nc, event=event)
 assert snapshot["nonconformity_id"] == 77
 assert snapshot["nc_code"] == nc.nc_code
 assert snapshot["source"] == "environmental_condition"
 assert snapshot["risk_assessment"] == nc.risk_assessment
 assert snapshot["immediate_action"] == nc.immediate_action
 assert snapshot["status"] == "open"
 assert snapshot["reading"] is None
 assert snapshot["detection_event"] == {
  "event_id": 91, "event_type": "environmental_excursion_detected",
  "details": {"limit_id": 5, "measured_value": 31.2, "instrument_reference": "ENV-METER-05"},
  "actor_id": 8,
 }
 assert _environmental_excursion_quality_snapshot(nonconformity=None, event=None) is None



def test_environmental_excursion_snapshot_links_nc_event_to_immutable_reading():
 from datetime import datetime, timezone
 from types import SimpleNamespace
 from app.api.environmental_conditions import _environmental_excursion_quality_snapshot

 nc = SimpleNamespace(id=77, nc_code="ENV-77", title="Excursion", description="Out of range",
                      source="environmental_condition", risk_level="medium", risk_assessment="Assess impact",
                      immediate_action="Pause testing", owner_id=8, status="open")
 reading = SimpleNamespace(id=123, measured_at=datetime(2026, 12, 8, tzinfo=timezone.utc),
                           measured_value=31.2, instrument_reference="ENV-METER-05", within_limits=False)
 event = SimpleNamespace(id=91, event_type="environmental_excursion_detected",
                         details={"environmental_reading_id": 123}, actor_id=8)
 snapshot = _environmental_excursion_quality_snapshot(nonconformity=nc, event=event, reading=reading)
 assert snapshot["reading"] == {
  "reading_id": 123, "measured_at": "2026-12-08T00:00:00+00:00",
  "measured_value": 31.2, "instrument_reference": "ENV-METER-05", "within_limits": False,
 }
 assert snapshot["detection_event"]["details"]["environmental_reading_id"] == 123


def test_environmental_impact_candidates_require_equipment_usage_at_excursion_time():
 from datetime import datetime, timezone
 from sqlalchemy.dialects import postgresql
 from app.api.environmental_conditions import _environmental_impact_candidates_query

 query = _environmental_impact_candidates_query(location="Reliability lab", measured_at=datetime(2026, 12, 8, tzinfo=timezone.utc))
 sql = str(query.compile(dialect=postgresql.dialect())).lower()
 assert "equipment_usage_records.started_at <=" in sql
 assert "equipment_usage_records.ended_at is null" in sql
 assert "equipment_usage_records.ended_at >=" in sql
 assert "equipment.location =" in sql
 assert "join samples" in sql
 assert "join test_tasks" not in sql
 assert "join equipment_usage_records" in sql


def test_environmental_impact_review_requires_reasoned_and_consistent_conclusion():
 from app.schemas_environmental_conditions import EnvironmentalImpactAssessmentReview
 from pydantic import ValidationError

 review = EnvironmentalImpactAssessmentReview(
  outcome="impact_confirmed", rationale="The sample was tested in the affected room during the excursion.",
  reviewed_task_ids=[12], reviewed_usage_record_ids=[21], evidence_reference="ENV-IMPACT-2026-01",
 )
 assert review.reviewed_task_ids == [12]
 assert review.reviewed_usage_record_ids == [21]
 with pytest.raises(ValidationError):
  EnvironmentalImpactAssessmentReview(outcome="impact_confirmed", rationale="Insufficient rationale", reviewed_task_ids=[])
 with pytest.raises(ValidationError):
  EnvironmentalImpactAssessmentReview(outcome="no_impact", rationale="No task was affected by the excursion.", reviewed_task_ids=[12])
 with pytest.raises(ValidationError):
  EnvironmentalImpactAssessmentReview(outcome="no_impact", rationale="No task was affected by the excursion.", reviewed_task_ids=[12, 12])


def test_environmental_impact_review_cannot_select_tasks_or_usage_outside_candidate_snapshot():
 from fastapi import HTTPException
 from app.api.environmental_conditions import _validate_environmental_impact_review

 _validate_environmental_impact_review(outcome="impact_confirmed", reviewed_task_ids=[12], reviewed_usage_record_ids=[21], candidate_task_ids={12, 13}, candidate_usage_record_ids={21, 22}, nonconformity_created_by=7, reviewer_id=8)
 with pytest.raises(HTTPException) as unknown:
  _validate_environmental_impact_review(outcome="impact_confirmed", reviewed_task_ids=[14], reviewed_usage_record_ids=[], candidate_task_ids={12, 13}, candidate_usage_record_ids={21, 22}, nonconformity_created_by=7, reviewer_id=8)
 assert unknown.value.status_code == 422
 with pytest.raises(HTTPException) as empty:
  _validate_environmental_impact_review(outcome="impact_confirmed", reviewed_task_ids=[], reviewed_usage_record_ids=[], candidate_task_ids={12}, candidate_usage_record_ids={21}, nonconformity_created_by=7, reviewer_id=8)
 assert empty.value.status_code == 422
 with pytest.raises(HTTPException) as inconsistent:
  _validate_environmental_impact_review(outcome="no_impact", reviewed_task_ids=[12], reviewed_usage_record_ids=[], candidate_task_ids={12}, candidate_usage_record_ids={21}, nonconformity_created_by=7, reviewer_id=8)
 assert inconsistent.value.status_code == 422


def test_environmental_impact_review_history_is_ordered_and_scoped_to_nc_event_type():
 from sqlalchemy.dialects import postgresql
 from app.api.environmental_conditions import _environmental_impact_review_history_query

 sql = str(_environmental_impact_review_history_query(77).compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
 assert "nonconformity_events.nonconformity_id = " in sql
 assert "environmental_impact_assessment_reviewed" in sql
 assert "order by nonconformity_events.created_at, nonconformity_events.id" in sql
 assert "limit" in sql


def test_environmental_impact_review_can_select_equipment_usage_without_task_wide_overstatement():
 from app.api.environmental_conditions import _validate_environmental_impact_review

 _validate_environmental_impact_review(
  outcome="impact_confirmed", reviewed_task_ids=[],
  reviewed_usage_record_ids=[21], candidate_task_ids={12, 13},
  candidate_usage_record_ids={21, 22}, nonconformity_created_by=7, reviewer_id=8,
 )


def test_environmental_impact_review_requires_independent_reviewer():
 from fastapi import HTTPException
 from app.api.environmental_conditions import _validate_environmental_impact_review

 with pytest.raises(HTTPException) as same_actor:
  _validate_environmental_impact_review(
   outcome="no_impact", reviewed_task_ids=[], reviewed_usage_record_ids=[],
   candidate_task_ids={12}, candidate_usage_record_ids={21},
   nonconformity_created_by=7, reviewer_id=7,
  )
 assert same_actor.value.status_code == 403


def test_environmental_reading_model_rejects_mutation_and_deletion():
 from app.models.environmental_conditions import (
  EnvironmentalConditionReading,
  _block_environment_reading_mutation,
  _block_environment_reading_delete,
 )

 reading = EnvironmentalConditionReading(id=1, limit_id=2, measured_value=23.5)
 with pytest.raises(ValueError, match="append-only"):
  _block_environment_reading_mutation(None, None, reading)
 with pytest.raises(ValueError, match="append-only"):
  _block_environment_reading_delete(None, None, reading)



def test_environmental_numeric_inputs_reject_booleans():
    base_limit = dict(
        limit_code="ENV-TEMP-BOOL", location="Reliability lab",
        parameter="temperature", unit="C", minimum_value=18, maximum_value=28,
        effective_from="2026-12-01T00:00:00Z",
        method_reference="Controlled laboratory environmental monitoring procedure rev 2",
    )
    for field in ("minimum_value", "maximum_value"):
        with pytest.raises(ValidationError):
            EnvironmentalLimitCreate(**{**base_limit, field: True})
    with pytest.raises(ValidationError):
        EnvironmentalReadingCreate(
            limit_id=1, measured_value=True, measured_at="2026-12-01T10:00:00Z",
            instrument_reference="ENV-METER-01",
        )
    with pytest.raises(ValidationError):
        EnvironmentalReadingCreate(
            limit_id=True, measured_value=23, measured_at="2026-12-01T10:00:00Z",
            instrument_reference="ENV-METER-01",
        )


def test_environmental_impact_review_rejects_boolean_record_ids():
    with pytest.raises(ValidationError):
        EnvironmentalImpactAssessmentReview(
            outcome="impact_confirmed", rationale="Affected test records were reviewed and linked.",
            reviewed_task_ids=[True], evidence_reference="ENV-IMPACT-001",
        )


@pytest.mark.parametrize("value", [0, -1])
def test_environmental_reading_rejects_non_positive_limit_ids(value):
 with pytest.raises(ValidationError):
  EnvironmentalReadingCreate(limit_id=value, measured_value=23, measured_at="2026-12-01T10:00:00Z", instrument_reference="ENV-METER-01")


@pytest.mark.parametrize("field", ["reviewed_task_ids", "reviewed_usage_record_ids"])
def test_environmental_impact_review_rejects_non_positive_traceability_ids(field):
 payload = dict(outcome="impact_confirmed", rationale="Affected test activity requires an evidence-based impact assessment.", reviewed_task_ids=[12], reviewed_usage_record_ids=[21])
 payload[field] = [0, -1]
 with pytest.raises(ValidationError, match="positive"):
  EnvironmentalImpactAssessmentReview(**payload)



def test_environmental_impact_review_history_base_query_is_complete_and_stably_ordered():
 from sqlalchemy.dialects import postgresql
 from app.api.environmental_conditions import (
  _environmental_impact_review_history_base_query,
  _environmental_impact_review_history_query,
 )
 complete_sql=str(_environmental_impact_review_history_base_query(17).compile(
  dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}
 )).lower()
 legacy_sql=str(_environmental_impact_review_history_query(17).compile(
  dialect=postgresql.dialect()
 )).lower()
 assert "environmental_impact_assessment_reviewed" in complete_sql
 assert "order by nonconformity_events.created_at, nonconformity_events.id" in complete_sql
 assert "limit" not in complete_sql
 assert "limit" in legacy_sql


def test_environmental_readings_query_preserves_filters_and_paged_route():
 from sqlalchemy.dialects import postgresql
 from app.api.environmental_conditions import _environmental_readings_query, router

 query = _environmental_readings_query(limit_id=17, excursions_only=True)
 compiled = str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
 assert "environmental_condition_readings.limit_id = 17" in compiled
 assert "environmental_condition_readings.within_limits is false" in compiled
 paths = {route.path for route in router.routes}
 assert "/api/environmental-conditions/readings" in paths
 assert "/api/environmental-conditions/readings/paged" in paths
