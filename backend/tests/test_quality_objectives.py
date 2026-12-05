"""Quality objective schema validation tests."""
import unittest
import pytest
from datetime import datetime, timedelta, timezone
from pydantic import ValidationError
from app.schemas_quality_objectives import QualityObjectiveCreate, QualityObjectiveMeasurementCreate


class QualityObjectiveSchemaTests(unittest.TestCase):
    def test_objective_requires_valid_period_and_frequency(self):
        now = datetime.now(timezone.utc)
        base = {
            "objective_code": "QO-TEST-01", "title": "按期交付率",
            "description": "评价实验室检测报告是否按约定期限完成并交付。",
            "metric_name": "按期交付率", "unit": "%", "target_operator": "gte",
            "target_value": 95, "measurement_frequency": "monthly",
            "data_source": "报告交付记录", "owner_id": 1,
            "period_start": now, "period_end": now + timedelta(days=365),
        }
        QualityObjectiveCreate(**base)
        with self.assertRaises(ValidationError):
            QualityObjectiveCreate(**{**base, "period_end": now})
        with self.assertRaises(ValidationError):
            QualityObjectiveCreate(**{**base, "measurement_frequency": "daily"})

    def test_measurement_requires_traceable_source_and_analysis(self):
        base = {
            "period_label": "2026-12", "measured_value": 92.5,
            "measured_at": datetime.now(timezone.utc),
            "data_reference": "LIMS-REPORT-DELIVERY-2026-12",
            "analysis": "本周期未达到目标值，需分析延期原因并评估是否启动纠正措施。",
        }
        QualityObjectiveMeasurementCreate(**base)
        with self.assertRaises(ValidationError):
            QualityObjectiveMeasurementCreate(**{**base, "data_reference": "x"})
        with self.assertRaises(ValidationError):
            QualityObjectiveMeasurementCreate(**{**base, "analysis": "不足"})

if __name__ == "__main__":
    unittest.main()


def test_quality_objective_measurements_are_append_only():
    from app.models.quality_objectives import (
        QualityObjectiveMeasurement,
        _block_quality_objective_measurement_delete,
        _block_quality_objective_measurement_mutation,
    )

    measurement=QualityObjectiveMeasurement()
    with pytest.raises(ValueError,match="append-only"):
        _block_quality_objective_measurement_mutation(None,None,measurement)
    with pytest.raises(ValueError,match="append-only"):
        _block_quality_objective_measurement_delete(None,None,measurement)


def test_quality_objective_measurements_cannot_be_future_dated():
    from datetime import timedelta
    from fastapi import HTTPException
    from app.api.quality_objectives import _validate_quality_objective_measurement_time

    now = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
    _validate_quality_objective_measurement_time(now, now)
    _validate_quality_objective_measurement_time(now - timedelta(seconds=1), now)
    with pytest.raises(HTTPException) as raised:
        _validate_quality_objective_measurement_time(now + timedelta(seconds=1), now)
    assert raised.value.status_code == 422
    with pytest.raises(HTTPException):
        _validate_quality_objective_measurement_time(datetime(2026, 12, 5, 12), now)


def test_quality_objective_measurement_period_is_serialized_by_parent_lock():
    from sqlalchemy.dialects import postgresql
    from app.api.quality_objectives import _locked_quality_objective_query

    sql=str(_locked_quality_objective_query(11).compile(dialect=postgresql.dialect())).lower()
    assert "for update" in sql
    assert "quality_objectives.id" in sql


def test_quality_objective_rejects_non_finite_values_and_naive_periods():
    from math import inf, nan
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)
    base = {
        "objective_code": "QO-OPTO-002", "title": "光耦报告按期交付率",
        "description": "监控光电耦合器检测报告按计划完成并交付的比例。",
        "metric_name": "按期交付率", "unit": "%", "target_operator": "gte",
        "target_value": 95, "measurement_frequency": "monthly",
        "data_source": "报告交付记录", "owner_id": 1,
        "period_start": now, "period_end": now + timedelta(days=365),
    }
    with pytest.raises(ValidationError, match="finite"):
        QualityObjectiveCreate(**{**base, "target_value": inf})
    with pytest.raises(ValidationError, match="period_start must include a timezone"):
        QualityObjectiveCreate(**{**base, "period_start": datetime(2026, 12, 1)})
    measurement = {
        "period_label": "2026-12", "measured_value": 92.5,
        "measured_at": now, "data_reference": "LIMS-REPORT-DELIVERY-2026-12",
        "analysis": "本周期数据已核验，需持续跟踪延期原因和纠正措施。",
    }
    with pytest.raises(ValidationError, match="finite"):
        QualityObjectiveMeasurementCreate(**{**measurement, "measured_value": nan})
    with pytest.raises(ValidationError, match="timezone"):
        QualityObjectiveMeasurementCreate(**{**measurement, "measured_at": datetime(2026, 12, 4)})
