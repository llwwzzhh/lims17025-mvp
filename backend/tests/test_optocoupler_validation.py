"""Unit tests for optocoupler specification input validation."""
import unittest
from pathlib import Path

from pydantic import ValidationError
from fastapi import HTTPException

from app.api.optocoupler import OptocouplerSpecificationCreate, OptocouplerTestCreate, OptocouplerRetestLinkCreate, OptocouplerReportCreate, OptocouplerReportRevision, _validate_manual_test_coverage, _classify_measurement, _validate_opto_report_technical_review, _validate_opto_report_approval, _validate_opto_report_pdf_export, _validate_opto_report_revision, _csv_safe


class OptocouplerSpecificationValidationTests(unittest.TestCase):
    def test_acceptance_limits_require_unit_and_bound(self):
        with self.assertRaises(ValidationError):
            OptocouplerSpecificationCreate(
                specification_revision="A",
                acceptance_limits={"CTR": {"lower": 50}},
            )

    def test_acceptance_limits_reject_inverted_range(self):
        with self.assertRaises(ValidationError):
            OptocouplerSpecificationCreate(
                specification_revision="A",
                acceptance_limits={"CTR": {"unit": "%", "lower": 80, "upper": 50}},
            )


    def test_acceptance_limits_reject_missing_bounds(self):
        with self.assertRaises(ValidationError):
            OptocouplerSpecificationCreate(
                specification_revision="A",
                acceptance_limits={"CTR": {"unit": "%", "lower": None, "upper": None}},
            )

    def test_acceptance_limits_reject_non_numeric_bounds(self):
        with self.assertRaises(ValidationError):
            OptocouplerSpecificationCreate(
                specification_revision="A",
                acceptance_limits={"CTR": {"unit": "%", "lower": "high"}},
            )
 
    def test_acceptance_limits_reject_boolean_and_non_finite_bounds(self):
        for value in (True, float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    OptocouplerSpecificationCreate(
                        specification_revision="A",
                        acceptance_limits={"CTR": {"unit": "%", "lower": value}},
                    )

    def test_required_test_parameters_must_have_acceptance_limits(self):
        with self.assertRaises(ValidationError):
            OptocouplerSpecificationCreate(
                specification_revision="A",
                acceptance_limits={"CTR": {"unit": "%", "lower": 50}},
                required_test_parameters=["CTR", "VF"],
                required_sample_quantity=3,
            )

    def test_acceptance_limit_codes_are_normalized(self):
        spec = OptocouplerSpecificationCreate(
            specification_revision="A",
            acceptance_limits={"ctr": {"unit": "%", "lower": 50}},
            required_test_parameters=["CTR"],
            required_sample_quantity=2,
        )
        self.assertIn("CTR", spec.acceptance_limits)
        self.assertNotIn("ctr", spec.acceptance_limits)

    def test_required_test_parameters_must_be_unique(self):
        with self.assertRaises(ValidationError):
            OptocouplerSpecificationCreate(
                specification_revision="A",
                acceptance_limits={"CTR": {"unit": "%", "lower": 50}},
                required_test_parameters=["CTR", "ctr"],
                required_sample_quantity=3,
            )

    def test_manual_test_coverage_requires_every_parameter_for_minimum_units(self):
        completed = _validate_manual_test_coverage(
            required_parameters=["CTR", "VF"],
            required_sample_quantity=2,
            unit_parameter_codes={
                "U001": {"CTR", "VF"},
                "U002": {"CTR", "VF"},
                "U003": {"CTR"},
            },
        )
        self.assertEqual(completed, 2)

    def test_manual_test_coverage_rejects_incomplete_sample_set(self):
        with self.assertRaises(HTTPException):
            _validate_manual_test_coverage(
                required_parameters=["CTR", "VF"],
                required_sample_quantity=2,
                unit_parameter_codes={"U001": {"CTR", "VF"}, "U002": {"CTR"}},
            )

    def test_report_creation_requires_lot_and_specification_revision(self):
        with self.assertRaises(ValidationError):
            OptocouplerReportCreate(report_code="OPTO-2026-001", specification_revision="A")
        payload = OptocouplerReportCreate(report_code="OPTO-2026-001", lot_id=5, specification_revision="A")
        self.assertEqual(payload.lot_id, 5)

    def test_report_revision_requires_meaningful_reason(self):
        with self.assertRaises(ValidationError):
            OptocouplerReportRevision(revision_reason="     ")

    def test_report_revision_requires_latest_approved_version(self):
        _validate_opto_report_revision(original_status="approved", original_id=5, latest_id=5, latest_status="approved")
        with self.assertRaises(HTTPException) as ctx:
            _validate_opto_report_revision(original_status="approved", original_id=5, latest_id=6, latest_status="draft")
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            _validate_opto_report_revision(original_status="draft", original_id=5, latest_id=5, latest_status="draft")
        self.assertEqual(ctx.exception.status_code, 409)

    def test_formal_pdf_export_requires_final_approval(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_opto_report_pdf_export(status="technical_reviewed")
        self.assertEqual(ctx.exception.status_code, 409)
        _validate_opto_report_pdf_export(status="approved")

    def test_report_author_cannot_technically_review_own_report(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_opto_report_technical_review(status="draft", created_by=7, actor_id=7)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_only_draft_report_can_enter_technical_review(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_opto_report_technical_review(status="approved", created_by=7, actor_id=8)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_final_report_approval_requires_technical_review(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_opto_report_approval(status="draft", created_by=7, technical_reviewed_by=None, actor_id=9)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_report_author_and_technical_reviewer_cannot_finally_approve(self):
        for actor_id in (7, 8):
            with self.assertRaises(HTTPException) as ctx:
                _validate_opto_report_approval(status="technical_reviewed", created_by=7, technical_reviewed_by=8, actor_id=actor_id)
            self.assertEqual(ctx.exception.status_code, 403)

    def test_independent_report_approver_is_allowed(self):
        _validate_opto_report_approval(status="technical_reviewed", created_by=7, technical_reviewed_by=8, actor_id=9)

    def test_csv_export_neutralizes_spreadsheet_formulas(self):
        self.assertEqual(_csv_safe("=1+1"), "'=1+1")
        self.assertEqual(_csv_safe("@SUM(A1:A2)"), "'@SUM(A1:A2)")
        self.assertEqual(_csv_safe("U001"), "U001")

    def test_csv_export_keeps_negative_numeric_text_safe(self):
        self.assertEqual(_csv_safe("-1.25"), "'-1.25")

    def test_valid_ctr_specification(self):
        spec = OptocouplerSpecificationCreate(
            specification_revision="A",
            ctr_min_percent=50,
            ctr_max_percent=600,
            acceptance_limits={"CTR": {"unit": "%", "lower": 50, "upper": 600}},
        )
        self.assertEqual(spec.acceptance_limits["CTR"]["unit"], "%")

    def test_ctr_requires_explicit_test_conditions(self):
        with self.assertRaises(ValidationError):
            OptocouplerTestCreate(
                product_id=1, lot_id=1, unit_identifier="U001",
                parameter_code="CTR", measured_value=100, unit="%",
                method_document_id=1, method_version="1.0",
                specification_revision="A",
            )

    def test_ctr_accepts_complete_numeric_test_conditions(self):
        record = OptocouplerTestCreate(
            product_id=1, lot_id=1, unit_identifier="U001",
            parameter_code="CTR", measured_value=100, unit="%",
            method_document_id=1, method_version="1.0",
            specification_revision="A",
            test_conditions={
                "led_forward_current_ma": 10,
                "collector_emitter_voltage_v": 5,
                "ambient_temperature_c": 25,
            },
        )
        self.assertEqual(record.test_conditions["led_forward_current_ma"], 10)

    def test_manual_measurement_rejects_boolean_as_numeric_value(self):
        with self.assertRaises(ValidationError):
            OptocouplerTestCreate(
                product_id=1, lot_id=1, unit_identifier="U001",
                parameter_code="VF", measured_value=True, unit="V",
                method_document_id=1, method_version="1.0",
                specification_revision="A",
            )

    def test_manual_measurement_rejects_non_finite_values(self):
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    OptocouplerTestCreate(
                        product_id=1, lot_id=1, unit_identifier="U001",
                        parameter_code="VF", measured_value=value, unit="V",
                        method_document_id=1, method_version="1.0",
                        specification_revision="A",
                    )

    def test_ctr_rejects_non_numeric_test_conditions(self):
        with self.assertRaises(ValidationError):
            OptocouplerTestCreate(
                product_id=1, lot_id=1, unit_identifier="U001",
                parameter_code="CTR", measured_value=100, unit="%",
                method_document_id=1, method_version="1.0",
                specification_revision="A",
                test_conditions={
                    "led_forward_current_ma": "10mA",
                    "collector_emitter_voltage_v": 5,
                    "ambient_temperature_c": 25,
                },
            )

    def test_retest_link_requires_reason(self):
        with self.assertRaises(ValidationError):
            OptocouplerRetestLinkCreate(retest_test_record_id=12, reason="  ")

    def test_retest_link_requires_valid_record_id_and_reason(self):
        link = OptocouplerRetestLinkCreate(
            retest_test_record_id=12,
            reason="Repeat measurement after fixture inspection",
        )
        self.assertEqual(link.retest_test_record_id, 12)
        self.assertIn("fixture inspection", link.reason)

    def test_test_record_requires_specification_revision(self):
        with self.assertRaises(ValidationError):
            OptocouplerTestCreate(
                product_id=1,
                lot_id=1,
                unit_identifier="U001",
                parameter_code="CTR",
                measured_value=100,
                unit="%",
                method_document_id=1,
                method_version="1.0",
            )


class OptocouplerReportSnapshotLockTests(unittest.TestCase):

    def test_initial_report_identity_conflict_matches_only_report_code_version(self):
        from sqlalchemy.exc import IntegrityError
        from app.api.optocoupler import _is_opto_report_identity_unique_conflict

        duplicate = IntegrityError(
            "insert", {},
            Exception("UNIQUE constraint failed: ic_optocoupler_reports.report_code, ic_optocoupler_reports.version"),
        )
        unrelated = IntegrityError(
            "insert", {},
            Exception("FOREIGN KEY constraint failed"),
        )
        other_table = IntegrityError(
            "insert", {},
            Exception("UNIQUE constraint failed: other_table.report_code, other_table.version"),
        )
        self.assertTrue(_is_opto_report_identity_unique_conflict(duplicate))
        self.assertFalse(_is_opto_report_identity_unique_conflict(unrelated))
        self.assertFalse(_is_opto_report_identity_unique_conflict(other_table))

    def test_report_row_lock_is_scoped_to_parent_lot(self):
        from sqlalchemy.dialects import postgresql
        from app.api.optocoupler import _locked_opto_report_for_lot_query

        sql = str(_locked_opto_report_for_lot_query(
            lot_id=17, report_id=23
        ).compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("IC_OPTOCOUPLER_REPORTS.LOT_ID = 17", sql)
        self.assertIn("IC_OPTOCOUPLER_REPORTS.ID = 23", sql)

    def test_report_revision_locks_lot_before_report(self):
        source = (Path(__file__).parents[1] / "app" / "api" / "optocoupler.py").read_text()
        start = source.index("def revise_optocoupler_report(")
        end = source.index("\n\n@router.", start)
        route = source[start:end]
        self.assertLess(route.index("select(ICLot)"), route.index("_locked_opto_report_for_lot_query"))
        self.assertLess(route.index("_locked_opto_report_for_lot_query"), route.index("select(ICOptocouplerReport)"))


    def test_retest_link_locks_parent_lot_before_insert(self):
        source = (Path(__file__).parents[1] / "app" / "api" / "optocoupler.py").read_text()
        start = source.index("def link_optocoupler_retest(")
        end = source.index("\n\n@router.", start)
        route = source[start:end]
        self.assertLess(route.index("select(ICLot)"), route.index("db.add(item)"))


    def test_report_snapshot_locks_fa_cases_before_reading_events(self):
        source = (Path(__file__).parents[1] / "app" / "api" / "optocoupler.py").read_text()
        start = source.index("def _build_optocoupler_report_snapshot(")
        end = source.index("\n\n@router.", start)
        builder = source[start:end]
        case_query = builder.index("select(ICFailureAnalysisCase)")
        self.assertLess(builder.index(".with_for_update()", case_query), builder.index("select(ICFailureAnalysisEvent)", case_query))

    def test_test_record_locks_specification_before_method_and_equipment(self):
        source = (Path(__file__).parents[1] / "app" / "api" / "optocoupler.py").read_text()
        start = source.index("def record_optocoupler_test(")
        end = source.index("\n\n@router.", start)
        route = source[start:end]
        spec_lock = route.index("select(ICOptocouplerSpecification)")
        method_lock = route.index("select(ControlledDocument)")
        equipment_lock = route.index("select(Equipment)")
        self.assertLess(spec_lock, method_lock)
        self.assertLess(method_lock, equipment_lock)
        self.assertIn(".with_for_update()", route[spec_lock:method_lock])
        self.assertIn(".with_for_update()", route[method_lock:equipment_lock])

    def test_report_snapshot_locks_method_and_equipment_metadata_in_stable_order(self):
        source = (Path(__file__).parents[1] / "app" / "api" / "optocoupler.py").read_text()
        start = source.index("def _build_optocoupler_report_snapshot(")
        end = source.index("\n\n@router.", start)
        builder = source[start:end]
        method_lock = builder.index("select(ControlledDocument)")
        equipment_lock = builder.index("select(Equipment)", method_lock)
        observation_copy = builder.index("observations = []", equipment_lock)
        self.assertLess(builder.index("order_by(ControlledDocument.id)", method_lock), method_lock + 300)
        self.assertLess(builder.index("with_for_update()", method_lock), observation_copy)
        self.assertLess(builder.index("order_by(Equipment.id)", equipment_lock), equipment_lock + 300)
        self.assertLess(builder.index("with_for_update()", equipment_lock), observation_copy)
        self.assertLess(method_lock, equipment_lock)

    def test_report_snapshot_locks_lot_before_reading_source_records(self):
        source = (Path(__file__).parents[1] / "app" / "api" / "optocoupler.py").read_text()
        start = source.index("def _build_optocoupler_report_snapshot(")
        end = source.index("\n\n@router.", start)
        builder = source[start:end]
        self.assertIn("select(ICLot).where(ICLot.id == lot_id).with_for_update()", builder)
        self.assertLess(builder.index("with_for_update()"), builder.index("select(ICOptocouplerTestRecord)"))
        self.assertIn("ICOptocouplerSpecification.status == \"approved\",\n    ).with_for_update())", builder)


if __name__ == "__main__":
    unittest.main()


class OptocouplerConcurrencyLockTests(unittest.TestCase):
    def test_specification_approval_locks_all_product_revisions(self):
        from sqlalchemy.dialects import postgresql
        from app.api.optocoupler import _locked_opto_specifications_query
        sql = str(_locked_opto_specifications_query(17).compile(dialect=postgresql.dialect())).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("IC_OPTOCOUPLER_SPECIFICATIONS", sql)
        self.assertIn("ORDER BY", sql)

    def test_report_review_and_approval_share_a_row_lock(self):
        from sqlalchemy.dialects import postgresql
        from app.api.optocoupler import _locked_opto_report_query
        sql = str(_locked_opto_report_query(23).compile(dialect=postgresql.dialect())).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("IC_OPTOCOUPLER_REPORTS", sql)

class OptocouplerManualCompletionConcurrencyTests(unittest.TestCase):
    def test_manual_completion_locks_lot_before_approved_specification(self):
        source = (Path(__file__).parents[1] / "app" / "api" / "optocoupler.py").read_text()
        start = source.index("def complete_optocoupler_manual_testing(")
        end = source.index("\n\n@router.", start)
        route = source[start:end]
        lot_lock = route.index("select(ICLot)")
        spec_lock = route.index("select(ICOptocouplerSpecification)")
        self.assertLess(lot_lock, spec_lock)
        self.assertIn(".with_for_update()", route[lot_lock:spec_lock])
        self.assertIn(".with_for_update()", route[spec_lock:])

class OptocouplerAcceptanceDecisionBoundaryTests(unittest.TestCase):
    def test_lower_and_upper_limits_are_inclusive(self):
        self.assertEqual(_classify_measurement(measured_value=50.0, lower_limit=50.0, upper_limit=600.0), "pass")
        self.assertEqual(_classify_measurement(measured_value=600.0, lower_limit=50.0, upper_limit=600.0), "pass")

    def test_values_outside_either_limit_fail(self):
        self.assertEqual(_classify_measurement(measured_value=49.999, lower_limit=50.0, upper_limit=600.0), "fail")
        self.assertEqual(_classify_measurement(measured_value=600.001, lower_limit=50.0, upper_limit=600.0), "fail")

    def test_one_sided_specification_limits_are_supported(self):
        self.assertEqual(_classify_measurement(measured_value=10.0, lower_limit=10.0, upper_limit=None), "pass")
        self.assertEqual(_classify_measurement(measured_value=9.99, lower_limit=10.0, upper_limit=None), "fail")
        self.assertEqual(_classify_measurement(measured_value=20.0, lower_limit=None, upper_limit=20.0), "pass")
        self.assertEqual(_classify_measurement(measured_value=20.01, lower_limit=None, upper_limit=20.0), "fail")

    def test_classification_rejects_non_finite_or_boolean_numeric_values(self):
        for value in (True, float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaises(HTTPException):
                    _classify_measurement(measured_value=value, lower_limit=0.0, upper_limit=10.0)
                with self.assertRaises(HTTPException):
                    _classify_measurement(measured_value=5.0, lower_limit=value, upper_limit=10.0)

    def test_classification_requires_a_valid_nonempty_range(self):
        with self.assertRaises(HTTPException):
            _classify_measurement(measured_value=5.0, lower_limit=None, upper_limit=None)
        with self.assertRaises(HTTPException):
            _classify_measurement(measured_value=5.0, lower_limit=10.0, upper_limit=1.0)


    def test_non_finite_measurement_or_invalid_bounds_fail_closed(self):
        for kwargs in (
            {"measured_value": float("nan"), "lower_limit": 0.0, "upper_limit": 1.0},
            {"measured_value": float("inf"), "lower_limit": 0.0, "upper_limit": 1.0},
            {"measured_value": 0.5, "lower_limit": float("-inf"), "upper_limit": 1.0},
            {"measured_value": 0.5, "lower_limit": 0.0, "upper_limit": float("nan")},
            {"measured_value": 0.5, "lower_limit": None, "upper_limit": None},
            {"measured_value": 0.5, "lower_limit": 1.0, "upper_limit": 0.0},
            {"measured_value": True, "lower_limit": 0.0, "upper_limit": 1.0},
        ):
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(HTTPException) as caught:
                    _classify_measurement(**kwargs)
                self.assertEqual(caught.exception.status_code, 422)
