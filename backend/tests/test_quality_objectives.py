"""Quality objective schema validation tests."""
import unittest
import pytest
from datetime import datetime, timedelta, timezone
from pydantic import ValidationError
from app.schemas_quality_objectives import QualityObjectiveCreate, QualityObjectiveMeasurementCreate, QualityObjectiveNonconformityLinkCreate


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
        for field in ("owner_id", "target_value"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    QualityObjectiveCreate(**{**base, field: True})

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
        with self.assertRaises(ValidationError):
            QualityObjectiveMeasurementCreate(**{**base, "measured_value": True})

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


def test_quality_objective_measurement_audit_preserves_metric_source_and_target_snapshot():
    from types import SimpleNamespace
    from app.api.quality_objectives import _quality_objective_measurement_audit_details

    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    end = datetime(2027, 1, 1, tzinfo=timezone.utc)
    measured = datetime(2026, 12, 7, 9, tzinfo=timezone.utc)
    objective = SimpleNamespace(
        id=11, objective_code="QO-OPTO-DELIVERY", title="光耦报告按期交付率",
        metric_name="按期交付率", unit="%", target_operator="gte",
        target_value=95, measurement_frequency="monthly",
        period_start=start, period_end=end,
    )
    item = SimpleNamespace(
        id=21, period_label="2026-12", measured_value=92.5,
        measured_at=measured, data_reference="REPORT-DELIVERY-2026-12",
        analysis="核对交付台账后发现部分可靠性报告延期，需分析资源排期。",
        corrective_action_required=True, recorded_by=8, recorded_at=measured,
        snapshot={"target_value": 95, "target_met": False},
    )
    details = _quality_objective_measurement_audit_details(
        objective=objective, item=item, target_met=False,
    )
    assert details["objective_code"] == "QO-OPTO-DELIVERY"
    assert details["target_value"] == 95
    assert details["measurement_id"] == 21
    assert details["measured_value"] == 92.5
    assert details["measured_at"] == measured.isoformat()
    assert details["data_reference"] == "REPORT-DELIVERY-2026-12"
    assert details["analysis"].startswith("核对交付台账")
    assert details["target_met"] is False
    assert details["corrective_action_required"] is True
    assert details["objective_snapshot"] == {"target_value": 95, "target_met": False}

def test_quality_objective_model_insert_rejects_invalid_direct_database_records():
    from types import SimpleNamespace
    from app.models.quality_objectives import _validate_quality_objective_insert

    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    valid = SimpleNamespace(
        status="draft", approved_by=None, approved_at=None, owner_id=1, created_by=2, target_value=95.0,
        target_operator="gte", measurement_frequency="monthly",
        objective_code="QO-MODEL-01", title="Optocoupler report on-time rate",
        description="Monitor timely completion and delivery of optocoupler reports.",
        metric_name="On-time delivery rate", unit="%", data_source="Report delivery ledger",
        period_start=now, period_end=now + timedelta(days=365), created_at=None,
    )
    _validate_quality_objective_insert(None, None, valid)
    assert valid.created_at.tzinfo is not None
    for changes in (
        {"status": "closed"}, {"owner_id": True}, {"created_by": 0},
        {"target_value": True}, {"target_value": float("inf")},
        {"target_operator": "approx"}, {"measurement_frequency": "daily"},
        {"period_start": now.replace(tzinfo=None)},
        {"period_end": now},
        {"description": " "},
    ):
        candidate = SimpleNamespace(**(valid.__dict__ | changes))
        with pytest.raises(ValueError):
            _validate_quality_objective_insert(None, None, candidate)


def test_quality_objective_definition_cannot_be_updated_or_deleted_directly():
    from app.models.quality_objectives import _block_quality_objective_mutation

    objective = object()
    with pytest.raises(ValueError, match="immutable"):
        _block_quality_objective_mutation(None, None, objective)


def test_quality_objective_approval_is_one_time_independent_and_definition_immutable():
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.quality_objectives import QualityObjective, _guard_quality_objective_update

    now = datetime.now(timezone.utc)
    item = QualityObjective(
        id=1, objective_code="QO-APPROVAL-01", title="Optocoupler quality KPI",
        description="Monitor quality performance for optocoupler laboratory testing.",
        metric_name="Report on-time rate", unit="%", target_operator="gte",
        target_value=95.0, measurement_frequency="monthly",
        data_source="Controlled report delivery ledger", owner_id=3,
        period_start=now, period_end=now + timedelta(days=365),
        status="draft", approved_by=None, approved_at=None, created_by=7,
        created_at=now,
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.status = "active"
    item.approved_by = 8
    item.approved_at = now
    _guard_quality_objective_update(None, None, item)

    item.title = "Unauthorized changed title"
    with pytest.raises(ValueError, match="immutable"):
        _guard_quality_objective_update(None, None, item)

    item.title = "Optocoupler quality KPI"
    item.approved_by = 7
    with pytest.raises(ValueError, match="independent"):
        _guard_quality_objective_update(None, None, item)


def test_quality_objective_creation_defaults_to_draft_and_requires_no_approval_provenance():
    from types import SimpleNamespace
    from app.models.quality_objectives import _validate_quality_objective_insert

    now = datetime.now(timezone.utc)
    item = SimpleNamespace(
        status=None, approved_by=None, approved_at=None,
        owner_id=1, created_by=2, target_value=95.0, target_operator="gte",
        measurement_frequency="monthly", objective_code="QO-DRAFT-01",
        title="Optocoupler quality KPI", description="Monitor optocoupler laboratory quality performance.",
        metric_name="Report on-time rate", unit="%", data_source="Report delivery ledger",
        period_start=now, period_end=now + timedelta(days=365), created_at=None,
    )
    _validate_quality_objective_insert(None, None, item)
    assert item.status == "draft"
    item.approved_by = 2
    with pytest.raises(ValueError, match="approval provenance"):
        _validate_quality_objective_insert(None, None, item)


def test_quality_objective_approval_migration_preserves_legacy_records_and_adds_database_guard():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    migration = (root / "migrations" / "versions" / "0234_quality_objective_approval_lifecycle.py").read_text(encoding="utf-8")
    api = (root / "app" / "api" / "quality_objectives.py").read_text(encoding="utf-8")
    assert 'down_revision = "0233_quality_objective_measurement_period_unique"' in migration
    assert "Existing active objectives are retained as legacy records" in migration
    assert "approved_by" in migration and "approved_at" in migration
    assert "NEW.approved_by <> NEW.created_by" in migration
    assert "NEW.approved_at <= CURRENT_TIMESTAMP" in migration
    assert "BEFORE INSERT OR UPDATE OR DELETE ON quality_objectives" in migration
    assert "New quality objectives must start in draft" in migration
    assert "one independent draft-to-active approval transition" in migration
    assert '@router.post("/{objective_id}/approve"' in api
    assert "The quality objective creator cannot approve their own objective" in api



def test_quality_objective_measurement_model_insert_verifies_parent_and_frozen_snapshot():
    from types import SimpleNamespace
    from app.models.quality_objectives import _validate_quality_objective_measurement_insert

    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    end = datetime(2027, 1, 1, tzinfo=timezone.utc)
    measured = datetime(2026, 12, 10, 6, tzinfo=timezone.utc)
    row = {
        "objective_code": "QO-OPTO-DELIVERY", "metric_name": "按期交付率",
        "unit": "%", "target_operator": "gte", "target_value": 95.0,
        "period_start": start, "period_end": end, "status": "active",
    }

    class Result:
        def mappings(self):
            return self
        def one_or_none(self):
            return row
        def scalar_one_or_none(self):
            return None

    class Connection:
        def execute(self, statement, params):
            return Result()

    item = SimpleNamespace(
        objective_id=11, recorded_by=8, period_label="2026-12",
        measured_value=92.5, measured_at=measured,
        data_reference="DELIVERY-LEDGER-2026-12",
        analysis="核对交付记录后识别到延期项目，需跟踪资源排期和改善措施。",
        snapshot={
            "objective_code": "QO-OPTO-DELIVERY", "metric_name": "按期交付率",
            "unit": "%", "target_operator": "gte", "target_value": 95.0,
            "target_met": False,
        },
    )
    _validate_quality_objective_measurement_insert(None, Connection(), item)

    item.snapshot = {**item.snapshot, "target_met": True}
    with pytest.raises(ValueError, match="snapshot"):
        _validate_quality_objective_measurement_insert(None, Connection(), item)


def test_quality_objective_measurement_model_insert_rejects_invalid_direct_records():
    from types import SimpleNamespace
    from app.models.quality_objectives import _validate_quality_objective_measurement_insert

    item = SimpleNamespace(
        objective_id=True, recorded_by=8, period_label="2026-12",
        measured_value=92.5, measured_at=datetime.now(timezone.utc),
        data_reference="DELIVERY-LEDGER-2026-12",
        analysis="核对交付记录后识别到延期项目，需跟踪资源排期和改善措施。",
        snapshot={},
    )
    with pytest.raises(ValueError, match="objective_id"):
        _validate_quality_objective_measurement_insert(None, object(), item)



def test_kpi_nonconformity_link_requires_substantive_rationale_and_integer_id():
    QualityObjectiveNonconformityLinkCreate(
        nonconformity_id=17,
        rationale="该 KPI 指标未达到既定目标，已按实验室不符合工作流程建立对应记录并开展原因调查。",
    )
    with pytest.raises(ValidationError):
        QualityObjectiveNonconformityLinkCreate(
            nonconformity_id=True,
            rationale="该 KPI 指标未达到既定目标，已按实验室不符合工作流程建立对应记录并开展原因调查。",
        )
    with pytest.raises(ValidationError):
        QualityObjectiveNonconformityLinkCreate(
            nonconformity_id=17,
            rationale="不符合",
        )


def test_kpi_nonconformity_links_are_append_only():
    from app.models.quality_objectives import (
        QualityObjectiveNonconformityLink,
        _block_quality_objective_nc_link_mutation,
    )
    link = QualityObjectiveNonconformityLink()
    with pytest.raises(ValueError, match="append-only"):
        _block_quality_objective_nc_link_mutation(None, None, link)



def test_kpi_nonconformity_link_model_validates_ids_rationale_and_timestamp():
    from types import SimpleNamespace
    from datetime import datetime, timezone, timedelta
    from app.models.quality_objectives import _validate_quality_objective_nc_link_insert

    valid = SimpleNamespace(
        measurement_id=1,
        nonconformity_id=2,
        linked_by=3,
        linked_at=datetime.now(timezone.utc),
        rationale="本次质量目标未达到既定要求，已关联正式不符合记录并启动纠正措施跟踪。",
    )
    _validate_quality_objective_nc_link_insert(None, None, valid)
    invalid = SimpleNamespace(
        measurement_id=True,
        nonconformity_id=2,
        linked_by=3,
        linked_at=datetime.now(timezone.utc),
        rationale="本次质量目标未达到既定要求，已关联正式不符合记录并启动纠正措施跟踪。",
    )
    with pytest.raises(ValueError, match="positive integer"):
        _validate_quality_objective_nc_link_insert(None, None, invalid)
    invalid_time = SimpleNamespace(
        measurement_id=1,
        nonconformity_id=2,
        linked_by=3,
        linked_at=datetime.now(timezone.utc) + timedelta(days=1),
        rationale="本次质量目标未达到既定要求，已关联正式不符合记录并启动纠正措施跟踪。",
    )
    with pytest.raises(ValueError, match="non-future"):
        _validate_quality_objective_nc_link_insert(None, None, invalid_time)


def test_quality_objective_measurement_period_has_database_unique_constraint():
    from pathlib import Path
    from app.models.quality_objectives import QualityObjectiveMeasurement

    constraints = {
        constraint.name: tuple(column.name for column in constraint.columns)
        for constraint in QualityObjectiveMeasurement.__table__.constraints
        if constraint.name
    }
    assert constraints["uq_quality_objective_measurement_period"] == (
        "objective_id", "period_label",
    )

    root = Path(__file__).resolve().parents[1]
    migration = (
        root / "migrations" / "versions"
        / "0233_quality_objective_measurement_period_unique.py"
    ).read_text(encoding="utf-8")
    api = (root / "app" / "api" / "quality_objectives.py").read_text(encoding="utf-8")
    assert "GROUP BY objective_id, period_label" in migration
    assert "HAVING count(*) > 1" in migration
    assert "Reconcile them through a controlled quality-record review first" in migration
    assert "op.create_unique_constraint(" in migration
    assert '"uq_quality_objective_measurement_period"' in migration
    assert "except IntegrityError as exc:" in api
    assert "A measurement for this objective and period already exists" in api


def test_quality_objective_period_conflict_detection_is_constraint_specific():
    from types import SimpleNamespace
    from sqlalchemy.exc import IntegrityError
    from app.api.quality_objectives import _is_measurement_period_unique_violation

    def error(constraint_name):
        original = SimpleNamespace(diag=SimpleNamespace(constraint_name=constraint_name))
        return IntegrityError("insert", {}, original)

    assert _is_measurement_period_unique_violation(error("uq_quality_objective_measurement_period"))
    assert not _is_measurement_period_unique_violation(error("fk_quality_objective_measurement_user"))
    assert not _is_measurement_period_unique_violation(IntegrityError("insert", {}, Exception("unknown")))


def test_quality_objective_register_and_measurement_history_have_paged_routes():
    from app.api.quality_objectives import router

    paths = {
        route.path for route in router.routes
        if "GET" in getattr(route, "methods", set())
    }
    assert "/api/quality-objectives/paged" in paths
    assert "/api/quality-objectives/{objective_id}/measurements/paged" in paths
