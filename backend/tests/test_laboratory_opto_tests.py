import unittest
from pydantic import ValidationError
from sqlalchemy.dialects import sqlite
from app.api.laboratory_opto_tests import (
    LaboratoryOptocouplerTestCreate, _classify_opto_failure, _authorization_test_type, _required_authorization_test_types,
    _validate_specimen_quantity, _normalize_trend_window, _repeated_failure_query, _validate_active_method_version,
    _locked_opto_equipment_query, _locked_opto_method_query, _locked_opto_specification_query,
    _retest_record_flags, _validate_laboratory_test_task_link, _validate_opto_equipment_for_test,
    _opto_test_record_audit_details,
)


class OptocouplerMeasurementAuditTests(unittest.TestCase):
    def test_audit_details_preserve_measurement_and_controlled_context(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace

        measured_at = datetime(2026, 12, 7, 9, 30, tzinfo=timezone.utc)
        item = SimpleNamespace(
            sample_id=11, product_id=22, task_id=33, unit_identifier="U-007",
            parameter_code="CTR", measured_value=125.5,
            raw_readings={"replicates": [124.8, 125.5, 126.2]},
            unit="%", lower_limit=100.0, upper_limit=300.0,
            verdict="pass", failure_category="none",
            test_conditions={"led_forward_current_ma": 10, "ambient_temperature_c": 25},
            equipment_id=44, method_document_id=55, method_version="B",
            specification_revision="R3", recorded_by=66, measured_at=measured_at,
        )

        qualification = {
            "user_id": 66, "method_code": "IEC-60747",
            "captured_at": measured_at.isoformat(),
            "scopes": [{"test_type": "final", "authorization": {"id": 9}, "competence_assessment": {"id": 12}}],
        }
        details = _opto_test_record_audit_details(
            item, sample_code="SAMPLE-001", test_type="final",
            personnel_qualification_snapshot=qualification,
        )

        self.assertEqual(details["sample_code"], "SAMPLE-001")
        self.assertEqual(details["measured_value"], 125.5)
        self.assertEqual(details["raw_readings"], item.raw_readings)
        self.assertEqual(details["lower_limit"], 100.0)
        self.assertEqual(details["upper_limit"], 300.0)
        self.assertEqual(details["test_conditions"], item.test_conditions)
        self.assertEqual(details["equipment_id"], 44)
        self.assertEqual(details["method_document_id"], 55)
        self.assertEqual(details["method_version"], "B")
        self.assertEqual(details["specification_revision"], "R3")
        self.assertEqual(details["measured_at"], measured_at.isoformat())
        self.assertEqual(details["personnel_qualification_snapshot"], qualification)


class IndependentLaboratoryOptocouplerTests(unittest.TestCase):
    def base_payload(self, **overrides):
        values = {
            "sample_id": 1, "product_id": 2, "unit_identifier": "U001",
            "parameter_code": "CTR", "measured_value": 125.0, "unit": "%",
            "test_conditions": {"led_forward_current_ma": 10, "collector_emitter_voltage_v": 5, "ambient_temperature_c": 25},
            "equipment_id": 3, "method_document_id": 4, "method_version": "A", "specification_revision": "R1",
        }
        values.update(overrides)
        return values

    def test_manual_test_locks_equipment_method_and_approved_specification(self):
        from sqlalchemy.dialects import postgresql
        statements = (
            _locked_opto_equipment_query(3),
            _locked_opto_method_query(4),
            _locked_opto_specification_query(2, "R1"),
        )
        expected_tables = ("EQUIPMENT", "CONTROLLED_DOCUMENTS", "IC_OPTOCOUPLER_SPECIFICATIONS")
        for statement, table in zip(statements, expected_tables, strict=True):
            sql = str(statement.compile(dialect=postgresql.dialect())).upper()
            self.assertIn("FOR UPDATE", sql)
            self.assertIn(table, sql)

    def test_manual_test_requires_exact_independently_approved_method_version(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace
        from fastapi import HTTPException

        method = SimpleNamespace(id=4, status="active", current_version="A")
        approved = SimpleNamespace(
            document_id=4, version="A", status="approved",
            approved_by=9, approved_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        self.assertIs(_validate_active_method_version(method, approved, "A"), method)

        invalid_versions = (
            None,
            SimpleNamespace(document_id=4, version="A", status="draft", approved_by=None, approved_at=None),
            SimpleNamespace(document_id=4, version="A", status="approved", approved_by=None, approved_at=approved.approved_at),
            SimpleNamespace(document_id=4, version="A", status="approved", approved_by=9, approved_at=None),
            SimpleNamespace(document_id=5, version="A", status="approved", approved_by=9, approved_at=approved.approved_at),
            SimpleNamespace(document_id=4, version="B", status="approved", approved_by=9, approved_at=approved.approved_at),
        )
        for version_record in invalid_versions:
            with self.subTest(version_record=version_record):
                with self.assertRaises(HTTPException) as raised:
                    _validate_active_method_version(method, version_record, "A")
                self.assertEqual(raised.exception.status_code, 409)

        with self.assertRaises(HTTPException) as inactive:
            _validate_active_method_version(
                SimpleNamespace(id=4, status="retired", current_version="A"), approved, "A",
            )
        self.assertEqual(inactive.exception.status_code, 409)

    def test_ctr_requires_traceable_test_conditions(self):
        payload = LaboratoryOptocouplerTestCreate(**self.base_payload())
        self.assertEqual(payload.parameter_code, "CTR")
        with self.assertRaises(ValidationError):
            LaboratoryOptocouplerTestCreate(**self.base_payload(test_conditions={"led_forward_current_ma": 10}))
        with self.assertRaises(ValidationError):
            LaboratoryOptocouplerTestCreate(**self.base_payload(test_conditions={
                "led_forward_current_ma": float("nan"), "collector_emitter_voltage_v": 5, "ambient_temperature_c": 25,
            }))

    def test_parameter_and_identifiers_are_normalized(self):
        payload = LaboratoryOptocouplerTestCreate(**self.base_payload(parameter_code=" ctr ", unit_identifier=" U001 ", method_version=" A "))
        self.assertEqual(payload.parameter_code, "CTR")
        self.assertEqual(payload.unit_identifier, "U001")
        self.assertEqual(payload.method_version, "A")

    def test_failure_classification_supports_opto_quality_trending(self):
        self.assertEqual(_classify_opto_failure("CTR"), "optical")
        self.assertEqual(_classify_opto_failure("RISE_TIME_MAX"), "optical")
        self.assertEqual(_classify_opto_failure("VCE"), "electrical")
        self.assertEqual(_classify_opto_failure("DARK_CURRENT_MAX"), "electrical")
        self.assertEqual(_classify_opto_failure("VCE"), "electrical")
        self.assertEqual(_classify_opto_failure("ISOLATION_VOLTAGE"), "insulation")
        self.assertEqual(_classify_opto_failure("OPERATING_TEMPERATURE"), "thermal")
        self.assertEqual(_classify_opto_failure("PACKAGE_DIMENSION"), "mechanical")
        self.assertEqual(_classify_opto_failure("VISUAL_APPEARANCE"), "visual")
        self.assertEqual(_classify_opto_failure("CUSTOM_PARAMETER"), "other")

    def test_retest_history_distinguishes_failed_retest_from_original_failure(self):
        from types import SimpleNamespace

        original, is_retest = _retest_record_flags(10, "fail", [])
        self.assertTrue(original)
        self.assertFalse(is_retest)

        links = [SimpleNamespace(original_test_record_id=10, retest_test_record_id=11)]
        original, is_retest = _retest_record_flags(11, "fail", links)
        self.assertFalse(original)
        self.assertTrue(is_retest)

        original, is_retest = _retest_record_flags(12, "pass", [])
        self.assertFalse(original)
        self.assertFalse(is_retest)

        # A passing retest is still a retest record, even though it is not a
        # failed original result and should remain visible in the history.
        passing_retest_link = [
            SimpleNamespace(original_test_record_id=10, retest_test_record_id=13)
        ]
        original, is_retest = _retest_record_flags(13, "pass", passing_retest_link)
        self.assertFalse(original)
        self.assertTrue(is_retest)

        # A failed retest may itself become the parent of a later retest.
        # It must remain classified as a retest, not be relabelled original.
        chained_links = [
            SimpleNamespace(original_test_record_id=10, retest_test_record_id=11),
            SimpleNamespace(original_test_record_id=11, retest_test_record_id=14),
        ]
        original, is_retest = _retest_record_flags(11, "fail", chained_links)
        self.assertFalse(original)
        self.assertTrue(is_retest)

    def test_repeated_failure_query_applies_filters_before_aggregation(self):
        query = _repeated_failure_query(
            min_samples=3, product_id=12, parameter_code=" rise_time_max ",
            failure_category="optical",
        )
        sql = str(query.compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertLess(sql.index("WHERE"), sql.index("GROUP BY"))
        self.assertIn("product_id", sql)
        self.assertIn("RISE_TIME_MAX", sql)
        self.assertIn("HAVING", sql)
        self.assertIn("LIMIT 200", sql)

    def test_repeated_failure_query_supports_date_window(self):
        from datetime import datetime, timezone
        since = datetime(2026, 1, 1, tzinfo=timezone.utc)
        until = datetime(2026, 2, 1, tzinfo=timezone.utc)
        sql = str(_repeated_failure_query(min_samples=2, since=since, until=until).compile(dialect=sqlite.dialect(), compile_kwargs={"literal_binds": True}))
        self.assertIn("measured_at >=", sql)
        self.assertIn("measured_at <=", sql)
        self.assertLess(sql.index("WHERE"), sql.index("GROUP BY"))

    def test_boolean_measurements_are_rejected(self):
        for value in (True, False):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    LaboratoryOptocouplerTestCreate(**self.base_payload(measured_value=value))
        self.assertEqual(
            LaboratoryOptocouplerTestCreate(**self.base_payload(measured_value=125)).measured_value,
            125.0,
        )

    def test_non_finite_measurement_is_rejected(self):
        with self.assertRaises(ValidationError):
            LaboratoryOptocouplerTestCreate(**self.base_payload(measured_value=float("inf")))

    def test_manual_raw_readings_are_preserved_and_validated(self):
        payload = LaboratoryOptocouplerTestCreate(**self.base_payload(raw_readings=[124.8, 125.1, 125.0]))
        self.assertEqual(payload.raw_readings, [124.8, 125.1, 125.0])
        with self.assertRaises(ValidationError):
            LaboratoryOptocouplerTestCreate(**self.base_payload(raw_readings=[125.0, float("nan")]))
        with self.assertRaises(ValidationError):
            LaboratoryOptocouplerTestCreate(**self.base_payload(raw_readings=[True]))
        with self.assertRaises(ValidationError):
            LaboratoryOptocouplerTestCreate(**self.base_payload(raw_readings=[1.0] * 101))

    def test_nested_test_conditions_reject_non_finite_values(self):
        for invalid in (
            {"led_forward_current_ma": 10, "collector_emitter_voltage_v": 5,
             "ambient_temperature_c": 25, "instrument": {"range": float("nan")}},
            {"led_forward_current_ma": 10, "collector_emitter_voltage_v": 5,
             "ambient_temperature_c": 25, "extra": [1, {"offset": float("inf")}]},
        ):
            with self.assertRaises(ValidationError):
                LaboratoryOptocouplerTestCreate(**self.base_payload(test_conditions=invalid))

    def test_nested_test_conditions_reject_non_json_values(self):
        with self.assertRaises(ValidationError):
            LaboratoryOptocouplerTestCreate(**self.base_payload(test_conditions={
                "led_forward_current_ma": 10, "collector_emitter_voltage_v": 5,
                "ambient_temperature_c": 25, "instrument": object(),
            }))

    def test_trend_window_normalizes_naive_and_aware_datetimes_to_utc(self):
        from datetime import datetime, timezone, timedelta
        start = datetime(2026, 1, 1, 1, 0)
        end = datetime(2026, 1, 1, 10, 0, tzinfo=timezone(timedelta(hours=8)))
        normalized_start, normalized_end = _normalize_trend_window(start, end)
        self.assertEqual(normalized_start.tzinfo, timezone.utc)
        self.assertEqual(normalized_end.tzinfo, timezone.utc)
        self.assertEqual(normalized_end.hour, 2)

    def test_trend_window_rejects_reversed_mixed_timezone_values(self):
        from datetime import datetime, timezone, timedelta
        from fastapi import HTTPException
        start = datetime(2026, 1, 1, 12, 0, tzinfo=timezone(timedelta(hours=8)))
        end = datetime(2026, 1, 1, 3, 0, tzinfo=timezone.utc)
        with self.assertRaises(HTTPException) as raised:
            _normalize_trend_window(start, end)
        self.assertEqual(raised.exception.status_code, 422)

    def test_personnel_authorization_scope_matches_laboratory_test_domain(self):
        self.assertEqual(_authorization_test_type("CTR"), "electrical")
        self.assertEqual(_authorization_test_type("OPERATING_TEMPERATURE"), "reliability")
        self.assertEqual(_authorization_test_type("PACKAGE_DIMENSION"), "package")
        self.assertEqual(_authorization_test_type("VISUAL"), "final")
        self.assertEqual(_authorization_test_type("UNKNOWN_PARAMETER"), "other")
        self.assertEqual(_authorization_test_type("CTR", "fa"), "fa")
        self.assertEqual(_required_authorization_test_types("CTR", "fa"), ("fa", "electrical"))
        self.assertEqual(_required_authorization_test_types("VISUAL", "final"), ("final",))
        self.assertEqual(_required_authorization_test_types("OPERATING_TEMPERATURE", "reliability"), ("reliability",))

    def test_personnel_authorization_scope_rejects_unsupported_domain(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as raised:
            _authorization_test_type("CTR", "manufacturing")
        self.assertEqual(raised.exception.status_code, 422)

    def test_approved_specimen_quantity_is_enforced(self):
        _validate_specimen_quantity(12, 10)
        _validate_specimen_quantity(10, 10)
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as raised:
            _validate_specimen_quantity(8, 10)
        self.assertEqual(raised.exception.status_code, 409)
        with self.assertRaises(HTTPException) as invalid:
            _validate_specimen_quantity(10, -1)
        self.assertEqual(invalid.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()



class LaboratoryTaskLinkAndEquipmentGateTests(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        self.task = SimpleNamespace(
            status="in_progress", assigned_to=17, sample_id=1, equipment_id=3,
            external_provider_id=None, method_version="A",
        )
        self.template = SimpleNamespace(
            is_active=True, method_document_id=4, method_version="A", test_type="electrical",
        )
        self.valid = dict(
            task=self.task, template=self.template, actor_id=17, sample_id=1,
            equipment_id=3, method_document_id=4, method_version="A", test_type="electrical",
        )

    def test_task_link_requires_exact_executor_sample_equipment_and_method_scope(self):
        from fastapi import HTTPException
        _validate_laboratory_test_task_link(**self.valid)
        for field, value, status in (
            ("actor_id", 18, 403), ("sample_id", 2, 422), ("equipment_id", 9, 422),
            ("method_document_id", 8, 409), ("method_version", "B", 409),
            ("test_type", "reliability", 422),
        ):
            with self.subTest(field=field):
                with self.assertRaises(HTTPException) as raised:
                    _validate_laboratory_test_task_link(**{**self.valid, field: value})
                self.assertEqual(raised.exception.status_code, status)

    def test_task_link_rejects_non_running_and_outsourced_tasks(self):
        from fastapi import HTTPException
        from types import SimpleNamespace
        for status in ("planned", "completed", "cancelled"):
            task = SimpleNamespace(**{**vars(self.task), "status": status})
            with self.assertRaises(HTTPException) as raised:
                _validate_laboratory_test_task_link(**{**self.valid, "task": task})
            self.assertEqual(raised.exception.status_code, 409)
        task = SimpleNamespace(**{**vars(self.task), "external_provider_id": 5})
        with self.assertRaises(HTTPException) as raised:
            _validate_laboratory_test_task_link(**{**self.valid, "task": task})
        self.assertEqual(raised.exception.status_code, 409)

    def test_task_link_requires_active_template_and_matching_category(self):
        from fastapi import HTTPException
        from types import SimpleNamespace
        for template in (
            SimpleNamespace(**{**vars(self.template), "is_active": False}),
            SimpleNamespace(**{**vars(self.template), "test_type": "final"}),
        ):
            with self.assertRaises(HTTPException):
                _validate_laboratory_test_task_link(**{**self.valid, "template": template})

    def test_equipment_gate_rejects_expiry_at_exact_test_time(self):
        from datetime import datetime, timedelta, timezone
        from fastapi import HTTPException
        now = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)
        _validate_opto_equipment_for_test(
            status="available", calibration_due_at=now + timedelta(seconds=1),
            maintenance_due_at=None, now=now,
        )
        for field in ("calibration_due_at", "maintenance_due_at"):
            values = {
                "status": "available", "calibration_due_at": now + timedelta(seconds=1),
                "maintenance_due_at": now + timedelta(seconds=1), "now": now,
            }
            values[field] = now
            with self.assertRaises(HTTPException) as raised:
                _validate_opto_equipment_for_test(**values)
            self.assertEqual(raised.exception.status_code, 409)


class SupervisorHoldMeasurementGateTests(unittest.TestCase):
    def test_internal_measurement_is_blocked_during_supervisor_hold(self):
        from fastapi import HTTPException
        from app.api.laboratory_opto_tests import _validate_task_not_supervisor_held

        self.assertIsNone(_validate_task_not_supervisor_held(False))
        with self.assertRaises(HTTPException) as raised:
            _validate_task_not_supervisor_held(True)
        self.assertEqual(raised.exception.status_code, 409)
