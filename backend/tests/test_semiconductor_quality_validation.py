"""Input validation tests for semiconductor reliability and FA workflows."""
from datetime import datetime, timezone
import unittest
import pytest
from types import SimpleNamespace

from fastapi import HTTPException
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import make_transient_to_detached
from app.models.semiconductor_quality import ICReliabilityReport, ICPackageInspectionReport, ICReliabilityStudy, _guard_package_report_update, _guard_reliability_report_update

from pydantic import ValidationError

from app.api.semiconductor_quality import (
    ElectricalMeasurementCreate,
    FailureCaseUpdate,
    FailureCaseEvidenceCreate,
    PackageInspectionCreate,
    ReliabilityObservationCreate,
    ReliabilityStudyCreate,
    _apply_reliability_failure_hold,
    _apply_electrical_failure_hold,
    _validate_failure_case_closure,
    _ALLOWED_FA_UPLOADS,
    _safe_attachment_name,
    _locked_failure_case_query,
    _locked_failure_lot_query,
    _locked_failure_test_run_query,
    _locked_controlled_method_query,
    _locked_package_report_lot_query,
    _locked_package_report_inspections_query,
    _locked_quality_report_query,
    _locked_reliability_report_for_study_query,
    _locked_package_report_for_lot_query,
    _locked_reliability_study_for_lot_query,
    _validate_reliability_observation_checkpoint,
    _validate_reliability_unit_capacity,
    _validate_reliability_checkpoint_due,
    ReliabilityReportCreate,
    ReliabilityReportRevisionCreate,
    _validate_reliability_report_revision,
    _validate_reliability_report_technical_review,
    _validate_reliability_report_approval,
    _seal_ic_report_snapshot,
    _verify_ic_report_snapshot,
)


class SemiconductorQualityValidationTests(unittest.TestCase):
    def test_electrical_and_package_report_sources_are_locked(self):
        method_sql = str(_locked_controlled_method_query(91).compile(
            dialect=postgresql.dialect()
        )).upper()
        lot_sql = str(_locked_package_report_lot_query(92).compile(
            dialect=postgresql.dialect()
        )).upper()
        inspection_sql = str(_locked_package_report_inspections_query(92).compile(
            dialect=postgresql.dialect()
        )).upper()
        self.assertIn("FOR UPDATE", method_sql)
        self.assertIn("CONTROLLED_DOCUMENTS", method_sql)
        self.assertIn("FOR UPDATE", lot_sql)
        self.assertIn("IC_LOTS", lot_sql)
        self.assertIn("FOR UPDATE", inspection_sql)
        self.assertIn("IC_PACKAGE_INSPECTIONS", inspection_sql)

    def test_fa_case_creation_locks_lot_and_source_test_run(self):
        lot_sql = str(_locked_failure_lot_query(71).compile(
            dialect=postgresql.dialect()
        )).upper()
        run_sql = str(_locked_failure_test_run_query(82).compile(
            dialect=postgresql.dialect()
        )).upper()
        self.assertIn("FOR UPDATE", lot_sql)
        self.assertIn("IC_LOTS", lot_sql)
        self.assertIn("FOR UPDATE", run_sql)
        self.assertIn("IC_TEST_RUNS", run_sql)

    def test_package_inspection_requires_trimmed_method_and_inspection_fields(self):
        payload = PackageInspectionCreate(
            product_id=1, lot_id=2, profile_id=9, unit_identifier="  U001  ",
            package_type=" DIP ", inspection_item=" Lead coplanarity ",
            result="pass", method_document_id=3, method_version=" A.1 ",
            inspection_data={"coplanarity_um": 12.5},
        )
        self.assertEqual(payload.unit_identifier, "U001")
        self.assertEqual(payload.package_type, "DIP")
        self.assertEqual(payload.inspection_item, "Lead coplanarity")
        self.assertEqual(payload.method_version, "A.1")
        for field in ("unit_identifier", "package_type", "inspection_item", "method_version"):
            values = {
                "product_id": 1, "lot_id": 2, "profile_id": 9, "unit_identifier": "U001",
                "package_type": "DIP", "inspection_item": "Visual",
                "result": "pass", "method_document_id": 3, "method_version": "A",
            }
            values[field] = "   "
            with self.subTest(field=field), self.assertRaises(ValidationError):
                PackageInspectionCreate(**values)

    def test_package_inspection_rejects_invalid_result_and_disposition(self):
        base = dict(product_id=1, lot_id=2, profile_id=9, unit_identifier="U001", package_type="DIP",
                    inspection_item="Visual", method_document_id=3, method_version="A")
        with self.assertRaises(ValidationError):
            PackageInspectionCreate(**base, result="unknown")
        with self.assertRaises(ValidationError):
            PackageInspectionCreate(**base, result="fail", defect_code="BOND_LIFT", inspection_data={"location":"lead-3"}, disposition="approved")

    def test_reliability_study_query_scopes_lock_to_parent_lot_and_study(self):
        statement = _locked_reliability_study_for_lot_query(
            lot_id=12, study_id=9
        ).compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )
        sql = str(statement).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn(ICReliabilityStudy.__tablename__.upper(), sql)
        self.assertIn("LOT_ID", sql)
        self.assertIn("12", sql)
        self.assertIn("9", sql)

    def test_quality_report_review_approval_and_revision_queries_lock_report_rows(self):
        for model in (ICReliabilityReport, ICPackageInspectionReport):
            with self.subTest(model=model.__name__):
                statement = _locked_quality_report_query(model, 7).compile(dialect=postgresql.dialect())
                self.assertIn("FOR UPDATE", str(statement).upper())
                self.assertIn(model.__tablename__, str(statement))

    def test_report_revisions_lock_parent_before_scoped_report_row(self):
        import inspect
        from app.api.semiconductor_quality import (
            create_reliability_report_revision,
            create_package_inspection_report_revision,
        )

        reliability = inspect.getsource(create_reliability_report_revision)
        self.assertLess(reliability.index("select(ICLot)"), reliability.index("select(ICReliabilityStudy)"))
        self.assertLess(reliability.index("select(ICReliabilityStudy)"), reliability.index("_locked_reliability_report_for_study_query("))
        package = inspect.getsource(create_package_inspection_report_revision)
        self.assertLess(package.index("select(ICLot)"), package.index("_locked_package_report_for_lot_query("))

    def test_report_revision_locks_are_scoped_to_parent_and_report(self):
        reliability_sql = str(_locked_reliability_report_for_study_query(
            study_id=31, report_id=42
        ).compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )).upper()
        package_sql = str(_locked_package_report_for_lot_query(
            lot_id=51, report_id=62
        ).compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )).upper()
        for sql, table, parent, child in (
            (reliability_sql, "IC_RELIABILITY_REPORTS", "31", "42"),
            (package_sql, "IC_PACKAGE_INSPECTION_REPORTS", "51", "62"),
        ):
            self.assertIn("FOR UPDATE", sql)
            self.assertIn(table, sql)
            self.assertIn(parent, sql)
            self.assertIn(child, sql)

    def test_reliability_report_snapshot_locks_parent_lot_and_study_before_observations(self):
        import inspect
        from app.api.semiconductor_quality import create_reliability_report

        source = inspect.getsource(create_reliability_report)
        lot_lock = source.index("select(ICLot)")
        study_lock = source.index("_locked_reliability_study_for_lot_query(")
        method_lock = source.index("select(ControlledDocument)")
        equipment_lock = source.index("select(Equipment)")
        observations_read = source.index("select(ICReliabilityObservation)")
        self.assertLess(lot_lock, study_lock)
        self.assertLess(study_lock, method_lock)
        self.assertLess(method_lock, equipment_lock)
        self.assertLess(equipment_lock, observations_read)
        self.assertIn("study.status != \"completed\"", source)


    def test_package_report_locks_shared_sources_in_stable_id_order(self):
        import inspect
        from app.api.semiconductor_quality import create_package_inspection_report

        source = inspect.getsource(create_package_inspection_report)
        for source_ids in ("profile_ids", "method_ids", "equipment_ids"):
            self.assertIn(f"for key in sorted({source_ids})", source)

    def test_package_profile_activation_locks_all_revisions_for_identity(self):
        from app.api.semiconductor_quality import _locked_package_profile_query
        statement = _locked_package_profile_query("DIP-4", "DIP-4").compile(dialect=postgresql.dialect())
        sql = str(statement).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("IC_PACKAGE_INSPECTION_PROFILES", sql)
        self.assertIn("ORDER BY", sql)

    def test_fa_mutations_use_a_row_lock_to_serialize_case_changes(self):
        statement = _locked_failure_case_query(42).compile(dialect=postgresql.dialect())
        self.assertIn("FOR UPDATE", str(statement).upper())
        self.assertIn("failure_analysis_cases", str(statement))

    def test_fa_attachment_filename_and_binary_signatures(self):
        self.assertEqual(_safe_attachment_name("micrograph.png"), "micrograph.png")
        self.assertEqual(_safe_attachment_name("../bad" + chr(10) + "name.png"), "badname.png")
        self.assertEqual(_safe_attachment_name("../nested/micrograph.png"), "micrograph.png")
        self.assertEqual(_safe_attachment_name(r"..\\nested\\micrograph.png"), "micrograph.png")
        with self.assertRaises(HTTPException):
            _safe_attachment_name("   ")
        with self.assertRaises(HTTPException):
            _safe_attachment_name("bad" + chr(0) + "name.png")
        self.assertEqual(_ALLOWED_FA_UPLOADS[".png"][1], bytes.fromhex("89504e470d0a1a0a"))
        self.assertEqual(_ALLOWED_FA_UPLOADS[".jpg"][1], bytes.fromhex("ffd8ff"))
        self.assertTrue(_ALLOWED_FA_UPLOADS[".pdf"][1].startswith(b"%PDF-"))

    def test_initial_report_duplicate_code_race_maps_only_matching_unique_constraint(self):
        import sqlite3
        from sqlalchemy.exc import IntegrityError
        from app.api.semiconductor_quality import _is_report_identity_unique_conflict

        reliability_error = IntegrityError(
            "INSERT", {}, sqlite3.IntegrityError(
                "UNIQUE constraint failed: ic_reliability_reports.report_code, ic_reliability_reports.version"
            ),
        )
        self.assertTrue(_is_report_identity_unique_conflict(
            reliability_error, table_name="ic_reliability_reports",
            constraint_name="uq_ic_reliability_report_code_version",
        ))
        self.assertFalse(_is_report_identity_unique_conflict(
            reliability_error, table_name="ic_package_inspection_reports",
            constraint_name="uq_ic_package_inspection_report_code_version",
        ))
        unrelated_error = IntegrityError("INSERT", {}, sqlite3.IntegrityError("FOREIGN KEY constraint failed"))
        self.assertFalse(_is_report_identity_unique_conflict(
            unrelated_error, table_name="ic_reliability_reports",
            constraint_name="uq_ic_reliability_report_code_version",
        ))


    def test_reliability_report_code_is_trimmed_and_required(self):
        self.assertEqual(ReliabilityReportCreate(report_code="  REL-REPORT-001  ").report_code, "REL-REPORT-001")
        with self.assertRaises(ValidationError):
            ReliabilityReportCreate(report_code="   ")

    def test_reliability_report_revision_requires_reason(self):
        self.assertEqual(
            ReliabilityReportRevisionCreate(revision_reason="  Corrected test condition  ").revision_reason,
            "Corrected test condition",
        )
        for reason in ("", "   ", "bad"):
            with self.subTest(reason=reason), self.assertRaises(ValidationError):
                ReliabilityReportRevisionCreate(revision_reason=reason)

    def test_reliability_report_revision_requires_latest_approved_version(self):
        _validate_reliability_report_revision(status="approved", is_latest=True)
        for status, latest in (("draft", True), ("technical_reviewed", True), ("approved", False)):
            with self.subTest(status=status, latest=latest), self.assertRaises(HTTPException) as ctx:
                _validate_reliability_report_revision(status=status, is_latest=latest)
            self.assertEqual(ctx.exception.status_code, 409)

    def test_reliability_report_author_cannot_review_own_report(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_reliability_report_technical_review(status="draft", created_by=7, actor_id=7)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_reliability_report_review_requires_draft(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_reliability_report_technical_review(status="approved", created_by=7, actor_id=8)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_reliability_report_approval_requires_independent_three_roles(self):
        with self.assertRaises(HTTPException) as ctx:
            _validate_reliability_report_approval(status="draft", created_by=7, technical_reviewed_by=None, actor_id=9)
        self.assertEqual(ctx.exception.status_code, 409)
        for actor_id in (7, 8):
            with self.subTest(actor_id=actor_id), self.assertRaises(HTTPException) as ctx:
                _validate_reliability_report_approval(status="technical_reviewed", created_by=7, technical_reviewed_by=8, actor_id=actor_id)
            self.assertEqual(ctx.exception.status_code, 403)
        _validate_reliability_report_approval(status="technical_reviewed", created_by=7, technical_reviewed_by=8, actor_id=9)


    def test_reliability_duration_must_be_finite_and_positive(self):
        base = dict(
            study_number="REL-001", product_id=1, lot_id=1,
            test_standard="controlled standard", test_type="temperature_cycle",
            sample_quantity=3, stress_conditions={"temperature_c": 125},
            planned_duration_hours=100, equipment_id=1,
            method_document_id=1, method_version="A",
        )
        study = ReliabilityStudyCreate(**base)
        self.assertEqual(study.planned_duration_hours, 100)
        self.assertEqual(study.planned_observation_hours, [100.0])
        scheduled = ReliabilityStudyCreate(**{**base, "planned_observation_hours": [24, 72, 100]})
        self.assertEqual(scheduled.planned_observation_hours, [24.0, 72.0, 100.0])
        for invalid_schedule in ([24, 24], [101], [float("nan")], [72, 24]):
            with self.subTest(schedule=invalid_schedule), self.assertRaises(ValidationError):
                ReliabilityStudyCreate(**{**base, "planned_observation_hours": invalid_schedule})
        with self.assertRaises(ValidationError):
            ReliabilityStudyCreate(**{**base, "stress_conditions": {}})
        with self.assertRaises(ValidationError):
            ReliabilityStudyCreate(**{key: value for key, value in base.items() if key != "equipment_id"})
        for invalid in (0, -1, float("inf"), float("nan")):
            with self.subTest(duration=invalid), self.assertRaises(ValidationError):
                ReliabilityStudyCreate(**{**base, "planned_duration_hours": invalid})

    def test_failed_electrical_measurement_creates_a_lot_hold_without_overwriting_existing_hold(self):
        from datetime import datetime, timezone
        lot = SimpleNamespace(
            id=1, status="in_testing", hold_previous_status=None,
            hold_reason=None, hold_nc_id=None, held_by=None, held_at=None,
        )
        nc = SimpleNamespace(id=9, nc_code="ELEC-NC-00000009")
        now = datetime(2026, 12, 5, tzinfo=timezone.utc)
        self.assertTrue(_apply_electrical_failure_hold(
            lot=lot, nonconformity=nc, actor_id=7, held_at=now,
        ))
        self.assertEqual(lot.status, "hold")
        self.assertEqual(lot.hold_previous_status, "in_testing")
        self.assertEqual(lot.hold_nc_id, 9)
        self.assertEqual(lot.held_by, 7)
        self.assertFalse(_apply_electrical_failure_hold(
            lot=lot, nonconformity=SimpleNamespace(id=10, nc_code="ELEC-NC-10"),
            actor_id=8, held_at=now,
        ))
        self.assertEqual(lot.hold_nc_id, 9)
        with self.assertRaises(HTTPException):
            _apply_electrical_failure_hold(
                lot=SimpleNamespace(status="released"),
                nonconformity=nc, actor_id=7, held_at=now,
            )

    def test_reliability_observation_cannot_exceed_approved_sample_quantity(self):
        _validate_reliability_unit_capacity(
            existing_unit_identifiers={"U1", "U2"},
            new_unit_identifier="U2",
            sample_quantity=2,
        )
        with self.assertRaises(HTTPException) as raised:
            _validate_reliability_unit_capacity(
                existing_unit_identifiers={"U1", "U2"},
                new_unit_identifier="U3",
                sample_quantity=2,
            )
        self.assertEqual(raised.exception.status_code, 409)

    def test_reliability_observation_checkpoint_must_already_be_due(self):
        from datetime import datetime, timezone, timedelta
        started = datetime(2026, 12, 1, 0, tzinfo=timezone.utc)
        _validate_reliability_checkpoint_due(
            started_at=started,
            observation_time_hours=24,
            now=started + timedelta(hours=24),
        )
        with self.assertRaises(HTTPException) as raised:
            _validate_reliability_checkpoint_due(
                started_at=started,
                observation_time_hours=24,
                now=started + timedelta(hours=23, minutes=59),
            )
        self.assertEqual(raised.exception.status_code, 409)
        with self.assertRaises(HTTPException):
            _validate_reliability_checkpoint_due(
                started_at=None,
                observation_time_hours=0,
                now=started,
            )

    def test_reliability_observation_must_match_an_approved_checkpoint(self):
        _validate_reliability_observation_checkpoint(
            observation_time_hours=24,
            planned_observation_hours=[24.0, 72.0, 100.0],
        )
        _validate_reliability_observation_checkpoint(
            observation_time_hours=24.0000000001,
            planned_observation_hours=[24.0, 72.0, 100.0],
        )
        for value in (0, 48, 101):
            with self.subTest(value=value), self.assertRaises(HTTPException) as raised:
                _validate_reliability_observation_checkpoint(
                    observation_time_hours=value,
                    planned_observation_hours=[24.0, 72.0, 100.0],
                )
            self.assertEqual(raised.exception.status_code, 409)

    def test_reliability_observation_rejects_nonfinite_time_and_invalid_result(self):
        with self.assertRaises(ValidationError):
            ReliabilityObservationCreate(observation_time_hours=float("nan"), unit_identifier="U1", result="pass")
        with self.assertRaises(ValidationError):
            ReliabilityObservationCreate(observation_time_hours=24, unit_identifier="U1", result="unknown")

    def test_electrical_measurement_requires_approved_spec_revision_reference(self):
        with self.assertRaises(ValidationError):
            ElectricalMeasurementCreate(
                product_id=1, unit_identifier="U1", parameter_code="CTR",
                parameter_name="Current transfer ratio", measured_value=100,
                unit="%", method_document_id=1, method_version="A",
            )

    def test_electrical_measurement_allows_optional_equipment_attribution(self):
        payload = ElectricalMeasurementCreate(
            product_id=1,
            unit_identifier="U1",
            parameter_code="CTR",
            parameter_name="Current transfer ratio",
            measured_value=100,
            unit="%",
            specification_revision="R1",
            method_document_id=1,
            method_version="A",
        )
        self.assertIsNone(payload.equipment_id)

    def test_failed_package_inspection_requires_defect_code_and_objective_evidence(self):
        base = dict(
            product_id=1, lot_id=2, profile_id=9, unit_identifier="U1",
            package_type="DIP-4", inspection_item="Visual", result="fail",
            method_document_id=3, method_version="A",
        )
        with self.assertRaises(ValidationError):
            PackageInspectionCreate(**base, inspection_data={"location":"lead-3"})
        with self.assertRaises(ValidationError):
            PackageInspectionCreate(**base, defect_code="BOND_LIFT")
        valid = PackageInspectionCreate(
            **base, defect_code="BOND_LIFT", inspection_data={"location":"lead-3"},
        )
        self.assertEqual(valid.disposition, "pending")

    def test_failed_package_inspection_cannot_be_accepted(self):
        base = dict(product_id=1, lot_id=2, profile_id=9, unit_identifier="U1", package_type="DIP-4", inspection_item="Visual", result="fail", method_document_id=3, method_version="A", defect_code="BOND_LIFT", inspection_data={"location":"lead-3"})
        for disposition in ("accept", "use_as_is"):
            with self.subTest(disposition=disposition), self.assertRaises(ValidationError):
                PackageInspectionCreate(**base, disposition=disposition)
        self.assertEqual(PackageInspectionCreate(**base).disposition, "pending")

    def test_package_profile_requires_acceptance_criteria_and_unique_item_codes(self):
        from app.api.semiconductor_quality import PackageInspectionProfileCreate
        base = dict(profile_code="DIP-4", revision="A", package_type="DIP-4", change_reason="Initial controlled profile", inspection_items=[{"code":"VIS","name":"Visual inspection","unit":"grade","acceptance_criteria":{"criterion":"按引用的受控产品规范判定"},"criteria_document_id":12,"criteria_document_version":"A"}])
        self.assertEqual(PackageInspectionProfileCreate(**base).inspection_items[0].code, "VIS")
        with self.assertRaises(ValidationError):
            PackageInspectionProfileCreate(**{**base, "inspection_items":[{"code":"VIS","name":"Visual inspection","unit":"grade","acceptance_criteria":{},"criteria_document_id":12,"criteria_document_version":"A" }]})
        with self.assertRaises(ValidationError):
            PackageInspectionProfileCreate(**{**base, "inspection_items":[base["inspection_items"][0],base["inspection_items"][0]]})

    def test_package_inspection_rejects_unknown_disposition(self):
        with self.assertRaises(ValidationError):
            PackageInspectionCreate(
                product_id=1, lot_id=1, unit_identifier="U1", package_type="DIP-4",
                inspection_item="visual", result="pass", disposition="ship",
            )

    def test_fa_evidence_requires_exactly_one_source_record(self):
        with self.assertRaises(ValidationError):
            FailureCaseEvidenceCreate(description="evidence without a source")
        with self.assertRaises(ValidationError):
            FailureCaseEvidenceCreate(document_version_id=1, raw_data_record_id=2, description="ambiguous sources")
        valid = FailureCaseEvidenceCreate(reliability_observation_id=3, description="reliability observation")
        self.assertEqual(valid.reliability_observation_id, 3)

    def test_fa_update_is_partial(self):
        self.assertEqual(FailureCaseUpdate(root_cause="bonding issue").model_dump(exclude_unset=True), {"root_cause": "bonding issue"})

    def test_fa_update_rejects_blank_or_duplicate_evidence(self):
        with self.assertRaises(ValidationError):
            FailureCaseUpdate(root_cause="   ")
        with self.assertRaises(ValidationError):
            FailureCaseUpdate(evidence_references=["image-1", " image-1 "])

    def test_fa_closure_requires_independent_approver(self):
        case = SimpleNamespace(
            status="open", created_by=7, failure_mode="open bond",
            analysis_method="X-ray", root_cause="bond lift",
            corrective_action="process correction",
            effectiveness_verification="Three subsequent lots passed the defined verification criteria",
            evidence_references=["file:fa/photo-001"],
        )
        with self.assertRaises(HTTPException) as ctx:
            _validate_failure_case_closure(case, 7)
        self.assertEqual(ctx.exception.status_code, 409)
        _validate_failure_case_closure(case, 8, evidence_count=1)

    def test_fa_closure_requires_complete_analysis_effectiveness_and_evidence(self):
        case = SimpleNamespace(
            status="open", created_by=7, failure_mode="open bond",
            analysis_method=None, root_cause="bond lift",
            corrective_action="process correction", effectiveness_verification=None, evidence_references=[],
        )
        with self.assertRaises(HTTPException):
            _validate_failure_case_closure(case, 8, evidence_count=1)

    def test_reliability_failure_places_lot_on_hold_and_preserves_existing_hold(self):
        lot = SimpleNamespace(
            status="in_testing", hold_previous_status=None, hold_reason=None,
            hold_nc_id=None, held_by=None, held_at=None,
        )
        nc = SimpleNamespace(id=123, nc_code="REL-NC-00000001")
        self.assertTrue(_apply_reliability_failure_hold(lot=lot, nonconformity=nc, actor_id=11, held_at=object()))
        self.assertEqual(lot.status, "hold")
        self.assertEqual(lot.hold_previous_status, "in_testing")
        self.assertEqual(lot.hold_nc_id, 123)
        original_reason = lot.hold_reason
        self.assertFalse(_apply_reliability_failure_hold(lot=lot, nonconformity=nc, actor_id=12, held_at=object()))
        self.assertEqual(lot.hold_reason, original_reason)
        self.assertEqual(lot.held_by, 11)


    def test_package_report_approval_fields_can_change_but_snapshot_cannot(self):
        report = ICPackageInspectionReport(
            id=91, report_code="PKG-IMMUTABLE-01", version=1, lot_id=2,
            status="draft", content={"source": {"inspection_ids": [1, 2]}},
            created_by=7,
        )
        make_transient_to_detached(report)
        report.status = "technical_reviewed"
        report.technical_reviewed_by = 8
        report.technical_reviewed_at = datetime(2026, 12, 10, tzinfo=timezone.utc)
        _guard_package_report_update(None, None, report)

        report.content["source"]["inspection_ids"].append(3)
        with self.assertRaisesRegex(ValueError, "snapshot is immutable"):
            _guard_package_report_update(None, None, report)

    def test_package_report_revision_metadata_is_immutable(self):
        report = ICPackageInspectionReport(
            id=92, report_code="PKG-IMMUTABLE-02", version=1, lot_id=2,
            status="draft", content={"source": {}}, created_by=7,
        )
        make_transient_to_detached(report)
        report.version = 2
        with self.assertRaisesRegex(ValueError, "version"):
            _guard_package_report_update(None, None, report)



    def test_reliability_report_approval_fields_can_change_but_snapshot_cannot(self):
        report = ICReliabilityReport(
            id=93, report_code="REL-IMMUTABLE-01", version=1, study_id=3,
            status="draft", content={"source": {"observation_ids": [4, 5]}},
            created_by=7,
        )
        make_transient_to_detached(report)
        report.status = "technical_reviewed"
        report.technical_reviewed_by = 8
        report.technical_reviewed_at = datetime(2026, 12, 10, tzinfo=timezone.utc)
        _guard_reliability_report_update(None, None, report)

        report.content["source"]["observation_ids"].append(6)
        with self.assertRaisesRegex(ValueError, "snapshot is immutable"):
            _guard_reliability_report_update(None, None, report)

    def test_reliability_report_version_and_revision_metadata_are_immutable(self):
        report = ICReliabilityReport(
            id=94, report_code="REL-IMMUTABLE-02", version=1, study_id=3,
            status="draft", content={"source": {}}, created_by=7,
        )
        make_transient_to_detached(report)
        report.version = 2
        with self.assertRaisesRegex(ValueError, "version"):
            _guard_reliability_report_update(None, None, report)

        report = ICReliabilityReport(
            id=95, report_code="REL-IMMUTABLE-03", version=1, study_id=3,
            status="draft", content={"source": {}}, created_by=7,
        )
        make_transient_to_detached(report)
        report.revision_reason = "rewritten without a new version"
        with self.assertRaisesRegex(ValueError, "revision_reason"):
            _guard_reliability_report_update(None, None, report)


if __name__ == "__main__":
    unittest.main()


class ICReportSnapshotDigestTests(unittest.TestCase):
    def test_snapshot_digest_detects_nested_tampering(self):
        content = {"study": {"number": "REL-001"}, "observations": [{"values": {"VF": 1.2}}]}
        digest = _seal_ic_report_snapshot(content)
        self.assertEqual(len(digest), 64)
        self.assertEqual(_verify_ic_report_snapshot(content), digest)
        content["observations"][0]["values"]["VF"] = 9.9
        with self.assertRaisesRegex(HTTPException, "integrity verification failed"):
            _verify_ic_report_snapshot(content)

    def test_snapshot_digest_cannot_be_omitted_or_forged(self):
        with self.assertRaisesRegex(HTTPException, "no valid integrity seal"):
            _verify_ic_report_snapshot({"study": {"number": "REL-002"}})
        content = {"study": {"number": "REL-003"}}
        _seal_ic_report_snapshot(content)
        content["snapshot_sha256"] = "0" * 64
        with self.assertRaisesRegex(HTTPException, "integrity verification failed"):
            _verify_ic_report_snapshot(content)

    def test_sealing_same_snapshot_is_deterministic(self):
        first = {"b": 2, "a": {"x": 1}}
        second = {"a": {"x": 1}, "b": 2}
        self.assertEqual(_seal_ic_report_snapshot(first), _seal_ic_report_snapshot(second))

    def test_snapshot_sealing_rejects_non_json_and_non_finite_values(self):
        for invalid in (object(), float("nan"), float("inf")):
            with self.subTest(value=repr(invalid)):
                with self.assertRaisesRegex(HTTPException, "not valid canonical JSON"):
                    _seal_ic_report_snapshot({"measurement": invalid})

    def test_snapshot_verification_rejects_non_json_mutation(self):
        content = {"measurement": 1.25}
        _seal_ic_report_snapshot(content)
        content["measurement"] = float("nan")
        with self.assertRaisesRegex(HTTPException, "not valid canonical JSON"):
            _verify_ic_report_snapshot(content)



def test_reliability_study_orm_insert_matches_product_lot_and_sample_plan():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor_quality import _validate_reliability_study_insert

    class Result:
        def mappings(self): return self
        def first(self): return {"product_id": 1, "quantity": 20, "status": "received"}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        study_number="REL-ORM-001", product_id=1, lot_id=2,
        test_standard="IEC 60749", test_type="temperature_cycle",
        sample_quantity=5, stress_conditions={"temperature_c": 125},
        planned_duration_hours=100.0, planned_observation_hours=[24.0, 72.0, 100.0],
        status=None, started_at=None, completed_at=None, equipment_id=3,
        method_document_id=4, method_version="A", created_by=5,
        created_at=datetime.now(timezone.utc),
    )
    item = SimpleNamespace(**base)
    _validate_reliability_study_insert(None, Connection(), item)
    assert item.status == "planned"
    for field, value in (
        ("sample_quantity", True), ("planned_duration_hours", float("inf")),
        ("planned_observation_hours", [24, 24]), ("status", "completed"),
        ("stress_conditions", {}),
    ):
        with pytest.raises(ValueError):
            _validate_reliability_study_insert(
                None, Connection(), SimpleNamespace(**{**base, field: value})
            )


def test_reliability_observation_orm_insert_requires_due_approved_checkpoint():
    from datetime import datetime, timezone, timedelta
    from types import SimpleNamespace
    from app.models.semiconductor_quality import _validate_reliability_observation_insert

    started = datetime(2026, 12, 1, tzinfo=timezone.utc)
    observed = started + timedelta(hours=24)
    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self):
            self.rows = [
                {"status": "in_progress", "started_at": started, "sample_quantity": 2,
                 "planned_duration_hours": 48.0, "planned_observation_hours": [24.0, 48.0]},
                {"unit_count": 1},
            ]
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    base = dict(
        study_id=7, recorded_by=8, observation_time_hours=24.0,
        unit_identifier="U-001", result="pass", measurements={"leakage": 0.1},
        observed_at=observed, notes=None,
    )
    _validate_reliability_observation_insert(None, Connection(), SimpleNamespace(**base))
    with pytest.raises(ValueError, match="approved checkpoint"):
        _validate_reliability_observation_insert(
            None, Connection(), SimpleNamespace(**{**base, "observation_time_hours": 36.0})
        )


def test_electrical_measurement_orm_insert_recomputes_verdict_and_requires_limits():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor_quality import _validate_electrical_measurement_insert

    base = dict(
        product_id=1, lot_id=None, unit_identifier="U-001",
        parameter_code="CTR", parameter_name="Current transfer ratio",
        measured_value=90.0, unit="%", lower_limit=100.0, upper_limit=200.0,
        specification_revision="R1", verdict="fail", test_conditions={"temperature_c": 25},
        equipment_id=None, method_document_id=None, method_version=None,
        recorded_by=8, measured_at=datetime.now(timezone.utc),
    )
    item = SimpleNamespace(**base)
    _validate_electrical_measurement_insert(None, object(), item)
    with pytest.raises(ValueError, match="verdict must match"):
        _validate_electrical_measurement_insert(
            None, object(), SimpleNamespace(**{**base, "verdict": "pass"})
        )
    with pytest.raises(ValueError, match="at least one"):
        _validate_electrical_measurement_insert(
            None, object(), SimpleNamespace(**{**base, "lower_limit": None, "upper_limit": None})
        )


def test_package_inspection_orm_insert_requires_active_profile_and_matching_lot():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor_quality import _validate_package_inspection_insert

    class Result:
        def mappings(self): return self
        def first(self):
            return {
                "product_id": 1, "status": "received",
                "profile_status": "active", "profile_package_type": "DIP-4",
                "inspection_items": [{"code": "VIS", "name": "Visual inspection"}],
            }
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        product_id=1, lot_id=2, inspected_by=8, profile_id=9, method_document_id=4,
        equipment_id=None, unit_identifier="U-001", package_type="DIP-4",
        inspection_item="VIS", result="pass", defect_code=None,
        evidence_reference=None, inspection_data={}, method_version="A",
        disposition=None, inspected_at=datetime.now(timezone.utc), nonconformity_id=None,
    )
    item = SimpleNamespace(**base)
    _validate_package_inspection_insert(None, Connection(), item)
    assert item.disposition == "pending"
    with pytest.raises(ValueError, match="approved profile"):
        _validate_package_inspection_insert(
            None, Connection(), SimpleNamespace(**{**base, "inspection_item": "Unlisted"})
        )


def test_failure_analysis_case_orm_insert_requires_matching_product_scope():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor_quality import _validate_failure_analysis_case_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
        def __bool__(self): return self.row is not None
    class Connection:
        def __init__(self, rows): self.rows = list(rows)
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    base = dict(
        product_id=1, lot_id=None, source_test_run_id=None, owner_user_id=9,
        case_number="FA-ORM-001", unit_identifier="U-001",
        failure_symptom="Intermittent output current failure during test.",
        status=None, created_by=8, created_at=datetime.now(timezone.utc),
        closed_at=None, failure_mode=None, analysis_method=None, root_cause=None,
        corrective_action=None, effectiveness_verification=None, evidence_references=[],
    )
    item = SimpleNamespace(**base)
    _validate_failure_analysis_case_insert(None, Connection([{"id": 1}]), item)
    assert item.status == "open"
    with pytest.raises(ValueError, match="failure_symptom"):
        _validate_failure_analysis_case_insert(
            None, Connection([{"id": 1}]),
            SimpleNamespace(**{**base, "failure_symptom": "bad"})
        )



def test_fa_evidence_orm_insert_requires_one_matching_open_case_source():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor_quality import _validate_failure_analysis_evidence_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self, rows): self.rows = list(rows)
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    base = dict(
        case_id=4, document_version_id=None, raw_data_record_id=None,
        reliability_observation_id=None, electrical_measurement_id=12,
        package_inspection_id=None, description="Electrical measurement source.",
        linked_by=8, linked_at=datetime.now(timezone.utc),
    )
    _validate_failure_analysis_evidence_insert(
        None,
        Connection([
            {"product_id": 1, "lot_id": 2, "unit_identifier": "U-1", "status": "open"},
            {"product_id": 1, "lot_id": 2, "unit_identifier": "U-1"},
        ]),
        SimpleNamespace(**base),
    )
    with pytest.raises(ValueError, match="exactly one"):
        _validate_failure_analysis_evidence_insert(
            None, object(),
            SimpleNamespace(**{**base, "document_version_id": 5}),
        )


def test_fa_attachment_orm_insert_requires_safe_content_addressed_metadata():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor_quality import _validate_failure_analysis_attachment_insert

    class Result:
        def mappings(self): return self
        def first(self): return {"status": "open"}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        case_id=4, original_filename="micrograph.png", media_type="image/png",
        size_bytes=1024, sha256="a" * 64, storage_key="b" * 32,
        uploaded_by=8, uploaded_at=datetime.now(timezone.utc),
    )
    _validate_failure_analysis_attachment_insert(None, Connection(), SimpleNamespace(**base))
    for field, value in (
        ("original_filename", "../micrograph.png"), ("size_bytes", True),
        ("sha256", "bad"), ("storage_key", "../escape"), ("storage_key", "short"),
        ("storage_key", "B" * 32), ("uploaded_by", False),
    ):
        with pytest.raises(ValueError):
            _validate_failure_analysis_attachment_insert(
                None, Connection(), SimpleNamespace(**{**base, field: value})
            )



def test_package_profile_orm_insert_requires_draft_unique_criteria_and_independent_source():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor_quality import _validate_package_profile_insert

    base = dict(
        profile_code="DIP-4", revision="A", package_type="DIP-4",
        change_reason="Initial controlled package inspection profile.",
        inspection_items=[{
            "code": "VIS", "name": "Visual inspection", "unit": "grade",
            "acceptance_criteria": {"criterion": "No cracks or delamination."},
            "criteria_document_id": 12, "criteria_document_version": " A.1 ",
            "required": True,
        }],
        status=None, created_by=7, approved_by=None, approved_at=None,
        created_at=datetime.now(timezone.utc),
    )
    item = SimpleNamespace(**base)
    _validate_package_profile_insert(None, object(), item)
    assert item.status == "draft"
    assert item.inspection_items[0]["criteria_document_version"] == "A.1"
    for field, value in (
        ("created_by", True), ("status", "active"), ("approved_by", 8),
        ("inspection_items", []),
        ("inspection_items", [base["inspection_items"][0], base["inspection_items"][0]]),
    ):
        with pytest.raises(ValueError):
            _validate_package_profile_insert(
                None, object(), SimpleNamespace(**{**base, field: value})
            )


def test_package_profile_activation_orm_requires_independent_aware_approval():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.semiconductor_quality import (
        ICPackageInspectionProfile, _guard_package_profile_update,
    )

    item = ICPackageInspectionProfile(
        id=10, profile_code="DIP-4", revision="A", package_type="DIP-4",
        inspection_items=[{"code": "VIS"}], change_reason="Initial profile revision.",
        status="draft", created_by=7,
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.status = "active"
    item.approved_by = 7
    item.approved_at = datetime(2026, 12, 10, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="independent approver"):
        _guard_package_profile_update(None, None, item)

    item = ICPackageInspectionProfile(
        id=11, profile_code="DIP-4", revision="B", package_type="DIP-4",
        inspection_items=[{"code": "VIS"}], change_reason="Updated profile revision.",
        status="draft", created_by=7,
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.status = "active"
    item.approved_by = 8
    item.approved_at = datetime(2026, 12, 10)
    with pytest.raises(ValueError, match="timezone-aware"):
        _guard_package_profile_update(None, None, item)



def test_ic_reliability_report_final_approval_requires_third_independent_actor():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.semiconductor_quality import ICReliabilityReport, _guard_reliability_report_update

    report = ICReliabilityReport(
        id=101, report_code="REL-APPROVAL-101", version=1, study_id=3,
        status="technical_reviewed", content={"snapshot_sha256": "a" * 64},
        created_by=7, technical_reviewed_by=8,
        technical_reviewed_at=datetime(2026, 12, 10, tzinfo=timezone.utc),
    )
    for column in report.__table__.columns:
        set_committed_value(report, column.key, getattr(report, column.key))
    report.status = "approved"
    report.approved_by = 8
    report.approved_at = datetime(2026, 12, 11, tzinfo=timezone.utc)
    with pytest.raises(ValueError, match="independent"):
        _guard_reliability_report_update(None, None, report)

    report.approved_by = 9
    _guard_reliability_report_update(None, None, report)


def test_ic_package_report_technical_review_requires_aware_independent_provenance():
    from datetime import datetime
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.semiconductor_quality import ICPackageInspectionReport, _guard_package_report_update

    report = ICPackageInspectionReport(
        id=102, report_code="PKG-REVIEW-102", version=1, lot_id=2,
        status="draft", content={"snapshot_sha256": "b" * 64}, created_by=7,
    )
    for column in report.__table__.columns:
        set_committed_value(report, column.key, getattr(report, column.key))
    report.status = "technical_reviewed"
    report.technical_reviewed_by = 8
    report.technical_reviewed_at = datetime(2026, 12, 11)
    with pytest.raises(ValueError, match="timezone-aware"):
        _guard_package_report_update(None, None, report)



def _sealed_test_report_content():
    import hashlib
    import json
    content = {"report": {"product": "Optocoupler", "result_count": 10}}
    canonical = json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    content["snapshot_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return content


def test_reliability_report_orm_insert_requires_completed_study_and_valid_snapshot():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor_quality import _validate_reliability_report_insert

    class Result:
        def mappings(self): return self
        def first(self): return {"status": "completed"}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        report_code="REL-ORM-001", version=1, study_id=7, status="draft",
        content=_sealed_test_report_content(), created_by=8,
        technical_reviewed_by=None, technical_reviewed_at=None,
        approved_by=None, approved_at=None, revision_reason=None,
        supersedes_report_id=None, created_at=datetime.now(timezone.utc),
    )
    _validate_reliability_report_insert(None, Connection(), SimpleNamespace(**base))
    with pytest.raises(ValueError, match="integrity seal"):
        _validate_reliability_report_insert(
            None, Connection(),
            SimpleNamespace(**{**base, "content": {"report": {"result_count": 10}}})
        )
    with pytest.raises(ValueError, match="positive integer"):
        _validate_reliability_report_insert(
            None, Connection(), SimpleNamespace(**{**base, "version": 0})
        )


def test_package_report_orm_insert_requires_nonheld_lot_and_valid_snapshot():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.models.semiconductor_quality import _validate_package_report_insert

    class Result:
        def mappings(self): return self
        def first(self): return {"status": "tested"}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        report_code="PKG-ORM-001", version=1, lot_id=9, status="draft",
        content=_sealed_test_report_content(), created_by=8,
        technical_reviewed_by=None, technical_reviewed_at=None,
        approved_by=None, approved_at=None, revision_reason=None,
        supersedes_report_id=None, created_at=datetime.now(timezone.utc),
    )
    _validate_package_report_insert(None, Connection(), SimpleNamespace(**base))
    with pytest.raises(ValueError, match="integrity seal"):
        _validate_package_report_insert(
            None, Connection(), SimpleNamespace(**{**base, "content": {"tampered": True}})
        )


def test_fa_attachment_integrity_verification_rejects_tampering_and_symlink_escape(tmp_path):
    import hashlib
    from types import SimpleNamespace
    from app.api.semiconductor_quality import _failure_case_attachment_is_intact

    root = tmp_path / "evidence"
    root.mkdir()
    payload = b"%PDF-1.7\ncontrolled FA evidence"
    storage_key = "a" * 32
    stored = root / storage_key
    stored.write_bytes(payload)
    item = SimpleNamespace(
        storage_key=storage_key,
        size_bytes=len(payload),
        sha256=hashlib.sha256(payload).hexdigest(),
    )
    assert _failure_case_attachment_is_intact(item, root)

    stored.write_bytes(payload + b"tampered")
    assert not _failure_case_attachment_is_intact(item, root)

    outside = tmp_path / "outside"
    outside.write_bytes(payload)
    stored.unlink()
    try:
        stored.symlink_to(outside)
    except OSError:
        pytest.skip("Symlink creation is unavailable on this platform")
    assert not _failure_case_attachment_is_intact(item, root)


def test_fa_attachment_storage_metadata_rejects_noncanonical_storage_keys(tmp_path):
    from types import SimpleNamespace
    from app.api.semiconductor_quality import _failure_case_attachment_is_intact

    root = tmp_path / "evidence"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.write_bytes(b"not evidence")
    item = SimpleNamespace(
        storage_key="../outside",
        size_bytes=11,
        sha256="0" * 64,
    )
    assert not _failure_case_attachment_is_intact(item, root)

def test_electrical_measurement_locks_specification_before_method():
    from pathlib import Path

    source = (Path(__file__).parents[1] / "app" / "api" / "semiconductor_quality.py").read_text()
    start = source.index("def add_electrical_measurement(")
    end = source.index("\n\n@router.", start)
    route = source[start:end]
    spec_lock = route.index("select(ICOptocouplerSpecification)")
    method_lock = route.index("_active_method(")
    equipment_lock = route.index("_check_equipment(")
    assert spec_lock < method_lock < equipment_lock
    assert ".with_for_update()" in route[spec_lock:method_lock]

def test_package_inspection_rejects_conflicting_versions_when_criteria_and_execution_share_method():
    from pathlib import Path

    source = (Path(__file__).parents[1] / "app" / "api" / "semiconductor_quality.py").read_text()
    start = source.index("def add_package_inspection(")
    end = source.index("\n\n@router.", start)
    route = source[start:end]
    assert "execution_version = required_methods.setdefault(payload.method_document_id, payload.method_version)" in route
    assert "if execution_version != payload.method_version:" in route
    assert "The execution method version must match the profile's controlled criteria version" in route


def test_package_inspection_locks_all_controlled_methods_in_sorted_id_order():
    from pathlib import Path

    source = (Path(__file__).parents[1] / "app" / "api" / "semiconductor_quality.py").read_text()
    start = source.index("def add_package_inspection(")
    end = source.index("\n\n@router.", start)
    route = source[start:end]
    assert "for document_id in sorted(required_methods)" in route
    assert route.index("sorted(required_methods)") < route.index("select(ControlledDocument)")
    assert route.index("select(ControlledDocument)") < route.index("_check_equipment(")

