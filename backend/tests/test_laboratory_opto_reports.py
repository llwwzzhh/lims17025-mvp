import unittest
import hashlib
from datetime import datetime, timezone
from fastapi import HTTPException
from types import SimpleNamespace

from app.api.laboratory_opto_reports import (_retest_report_time_label, check_report_revision_predecessor, build_report_pdf, check_approval, check_revision, check_technical_review, ReportDeliveryCreate, _validate_report_record_provenance, _report_content_digest, _verify_report_snapshot, _verify_delivery_artifact_integrity, _locked_report_query, _locked_report_snapshot_source_query, check_legacy_snapshot_verification, check_legacy_delivery_artifact_verification, check_replacement_delivery, check_supersession_notice, check_notice_recipient, check_report_business_identity, calculate_corrected_verdict, _has_pending_scope_reassessment, check_report_recall, check_report_pdf_export, ReportRecallNoticeCreate, ReportSupersessionNoticeCreate, _validate_report_calibration_quality_gate, _validate_report_calibration_candidate_scope, _assert_no_pending_report_revision, _validate_report_technical_review_snapshot, _validate_report_live_source_links, ReportCreate, RevisionCreate, ReportRecallNoticeCreate, ReportSupersessionNoticeCreate, ReportDisputeQualityLinkCreate)


class CustomerOptocouplerReportWorkflowTests(unittest.TestCase):
    def test_report_pdf_import_provenance_rows_keep_full_source_identity(self):
        from app.api.laboratory_opto_reports import _report_pdf_import_provenance_rows

        digest = "a" * 64
        rows = _report_pdf_import_provenance_rows({
            "observations": [
                {
                    "record_id": 31, "import_batch_id": 7,
                    "source_filename": "CTR-2026-001.xlsx",
                    "source_file_sha256": digest,
                    "source_template": {"name": "CTR导入模板", "version": 3},
                },
                {
                    "record_id": 32, "import_batch_id": None,
                    "source_filename": None, "source_file_sha256": None,
                },
                {
                    "record_id": 33, "import_batch_id": 8,
                    "source_filename": "FA export.csv",
                    "source_file_sha256": "b" * 64,
                    "source_template": None,
                },
            ]
        })
        self.assertEqual(rows, [
            ["31", "7", "CTR-2026-001.xlsx", digest, "CTR导入模板 v3"],
            ["33", "8", "FA export.csv", "b" * 64, "手工列映射"],
        ])
        self.assertEqual(len(rows[0][3]), 64)


    def test_report_restriction_record_ids_exclude_boolean_values(self):
        from app.api.laboratory_opto_reports import _report_observation_record_ids

        self.assertEqual(
            _report_observation_record_ids({
                "observations": [
                    {"record_id": 1},
                    {"record_id": True},
                    {"record_id": False},
                    {"record_id": "1"},
                    {"record_id": 2},
                ]
            }),
            {1, 2},
        )
        self.assertEqual(_report_observation_record_ids(None), set())

    def test_unified_customer_notice_history_route_is_registered(self):
        from app.api.laboratory_opto_reports import router
        route = next(
            item for item in router.routes
            if getattr(item, "path", None) == "/api/laboratory/optocoupler-tests/reports/{report_id}/notices"
        )
        self.assertIn("GET", route.methods)

    def test_notice_follow_up_state_uses_recorded_time_not_input_order(self):
        from app.api.laboratory_opto_reports import _notice_follow_up_state

        opened = SimpleNamespace(
            id=10, event_type="opened",
            recorded_at=datetime(2026, 12, 5, 9, tzinfo=timezone.utc),
            response_due_at=datetime(2026, 12, 6, 9, tzinfo=timezone.utc),
        )
        acknowledged = SimpleNamespace(
            id=11, event_type="acknowledged",
            recorded_at=datetime(2026, 12, 5, 10, tzinfo=timezone.utc),
            response_due_at=None,
        )
        status, deadline, response = _notice_follow_up_state(
            [acknowledged, opened],
            datetime(2026, 12, 5, 11, tzinfo=timezone.utc),
        )
        self.assertEqual(status, "acknowledged")
        self.assertIs(deadline, opened)
        self.assertIs(response, acknowledged)

    def test_notice_listing_includes_reports_on_both_sides_of_supersession(self):
        from app.api.laboratory_opto_reports import _report_notice_listing_statement
        from app.models.optocoupler import LaboratoryOptocouplerReportNotice

        all_notices = _report_notice_listing_statement(42)
        supersession_notices = _report_notice_listing_statement(42, supersession_only=True)
        all_sql = str(all_notices)
        supersession_sql = str(supersession_notices)

        self.assertIn("original_report_id", all_sql)
        self.assertIn("replacement_report_id", all_sql)
        self.assertIn("original_report_id", supersession_sql)
        self.assertIn("replacement_report_id", supersession_sql)
        self.assertIn("notice_type", supersession_sql)
        self.assertIn("superseded", supersession_notices.compile().params.values())
        self.assertIn("ORDER BY", all_sql.upper())
        self.assertIn("ORDER BY", supersession_sql.upper())

    def test_report_scope_assessment_is_per_observation_and_disclaims_accreditation(self):
        from app.api.laboratory_opto_reports import _build_report_scope_assessment
        scope = SimpleNamespace(
            id=3, status="active", product_family="Optocoupler", test_stage="final",
            parameter_code="CTR", method_document_id=9, method_version="A",
            unit="%", range_min=0.0, range_max=600.0, scope_code="OPTO-CTR",
            revision=2, test_item="Current transfer ratio", facility="Lab-1",
            measurement_uncertainty="2%", decision_rule="simple acceptance",
        )
        records = [
            SimpleNamespace(id=11, test_stage="final", parameter_code="CTR",
                method_document_id=9, method_version="A", unit="%", measured_value=120.0),
            SimpleNamespace(id=12, test_stage="reliability", parameter_code="CTR",
                method_document_id=9, method_version="A", unit="%", measured_value=120.0),
        ]
        result = _build_report_scope_assessment(
            records=records, product_family="Optocoupler", active_scopes=[scope],
        )
        self.assertEqual(result["covered_record_count"], 1)
        self.assertEqual(result["uncovered_record_count"], 1)
        self.assertFalse(result["accreditation_claim"])
        self.assertEqual(result["observations"][0]["matched_scopes"][0]["scope_id"], 3)
        self.assertFalse(result["observations"][1]["covered"])

    def test_technical_review_requires_intact_snapshot_and_completed_scope_reassessment(self):
        from app.api.laboratory_opto_reports import _seal_report_content

        content = {"observations": [], "technical_scope_assessment": {
            "assessment_type": "internal_technical_scope_match",
            "accreditation_claim": False,
            "observation_count": 1,
            "covered_record_count": 1,
            "uncovered_record_count": 0,
            "observations": [{"record_id": 7, "covered": True, "matched_scopes": [{"scope_id": 2}]}],
        }}
        _seal_report_content(content)
        report = SimpleNamespace(content=content)
        _validate_report_technical_review_snapshot(report)

        pending_content = {"technical_scope_assessment": {
            "assessment_type": "internal_technical_scope_match",
            "accreditation_claim": False,
            "observation_count": 1,
            "covered_record_count": 0,
            "uncovered_record_count": 1,
            "observations": [{"record_id": 7, "covered": False, "matched_scopes": [], "reassessment_required": True}],
        }}
        _seal_report_content(pending_content)
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_technical_review_snapshot(SimpleNamespace(content=pending_content))
        self.assertEqual(ctx.exception.status_code, 409)

        tampered = dict(content)
        tampered["observations"] = [{"record_id": 99}]
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_technical_review_snapshot(SimpleNamespace(content=tampered))
        self.assertEqual(ctx.exception.status_code, 409)

    def test_corrected_report_cannot_be_approved_until_scope_is_reassessed(self):
        pending = {"technical_scope_assessment": {
            "assessment_type": "internal_technical_scope_match",
            "accreditation_claim": False,
            "observation_count": 2,
            "covered_record_count": 1,
            "uncovered_record_count": 1,
            "observations": [
                {"record_id": 21, "covered": False, "matched_scopes": [], "reassessment_required": True},
                {"record_id": 22, "covered": True, "matched_scopes": [{"scope_id": 4}]},
            ],
        }}
        self.assertTrue(_has_pending_scope_reassessment(pending))
        pending["technical_scope_assessment"]["observations"][0]["reassessment_required"] = False
        self.assertFalse(_has_pending_scope_reassessment(pending))
        self.assertFalse(_has_pending_scope_reassessment({"observations": []}))
        self.assertFalse(_has_pending_scope_reassessment({"technical_scope_assessment": None}))
        for malformed in (
            {"technical_scope_assessment": []},
            {"technical_scope_assessment": {}},
            {"technical_scope_assessment": {"observations": []}},
            {"technical_scope_assessment": {"observations": [None]}},
            {"technical_scope_assessment": {"observations": "not-a-list"}},
            {"technical_scope_assessment": {
                "assessment_type": "internal_technical_scope_match", "accreditation_claim": False,
                "observation_count": 1, "covered_record_count": 0, "uncovered_record_count": 1,
                "observations": [{"record_id": 1, "covered": True, "matched_scopes": [{"scope_id": 9}]}],
            }},
            {"technical_scope_assessment": {
                "assessment_type": "internal_technical_scope_match", "accreditation_claim": False,
                "observation_count": 1, "covered_record_count": 1, "uncovered_record_count": 0,
                "observations": [{"record_id": 1, "covered": False, "matched_scopes": []}],
            }},
            {"technical_scope_assessment": {
                "assessment_type": "internal_technical_scope_match", "accreditation_claim": True,
                "observation_count": 1, "covered_record_count": 0, "uncovered_record_count": 1,
                "observations": [{"record_id": 1, "covered": False, "matched_scopes": []}],
            }},
        ):
            with self.subTest(malformed=malformed):
                self.assertTrue(_has_pending_scope_reassessment(malformed))

    def test_revision_approval_requires_matching_predecessor_identity_and_sequential_version(self):
        valid = dict(report_code="OPTO-001", version=2, sample_id=10, product_id=20,
                     specification_revision="R3", predecessor_report_code="OPTO-001",
                     predecessor_version=1, predecessor_sample_id=10,
                     predecessor_product_id=20, predecessor_specification_revision="R3")
        check_report_revision_predecessor(**valid)
        invalid_cases = [
            {"predecessor_report_code": "OTHER"},
            {"version": 3},
            {"predecessor_version": 0},
            {"predecessor_sample_id": 11},
            {"predecessor_product_id": 21},
            {"predecessor_specification_revision": "R2"},
            {"version": True},
        ]
        for change in invalid_cases:
            with self.subTest(change=change):
                with self.assertRaises(HTTPException) as error:
                    check_report_revision_predecessor(**(valid | change))
                self.assertEqual(error.exception.status_code, 409)

    def test_revision_preserves_all_predecessor_observations_and_traceability(self):
        from app.api.laboratory_opto_reports import check_report_revision_observation_continuity

        predecessor = {"observations": [
            {"record_id": 11, "measured_value": 1.5, "verdict": "fail",
             "retest_link": {"original_test_record_id": 10, "reason": "repeat after failure"},
             "source_file_sha256": "a" * 64},
            {"record_id": 12, "measured_value": 2.5, "verdict": "pass",
             "source_file_sha256": "b" * 64},
        ]}
        revision = {"observations": [
            {"record_id": 11, "measured_value": 1.8, "verdict": "pass",
             "retest_link": {"original_test_record_id": 10, "reason": "repeat after failure"},
             "source_file_sha256": "a" * 64,
             "correction": {"correction_request_id": 91, "original_measured_value": 1.5,
                            "corrected_measured_value": 1.8}},
            predecessor["observations"][1].copy(),
        ]}
        check_report_revision_observation_continuity(
            predecessor_content=predecessor, revision_content=revision,
        )

    def test_revision_rejects_dropped_or_modified_predecessor_evidence(self):
        from app.api.laboratory_opto_reports import check_report_revision_observation_continuity

        predecessor = {"observations": [
            {"record_id": 11, "measured_value": 1.5, "verdict": "fail",
             "retest_link": {"original_test_record_id": 10, "reason": "repeat after failure"}},
            {"record_id": 12, "measured_value": 2.5, "verdict": "pass"},
        ]}
        corrected = {
            "record_id": 11, "measured_value": 1.8, "verdict": "pass",
            "retest_link": {"original_test_record_id": 10, "reason": "repeat after failure"},
            "correction": {"correction_request_id": 91, "original_measured_value": 1.5,
                           "corrected_measured_value": 1.8},
        }
        invalid_revisions = [
            {"observations": [corrected]},
            {"observations": [corrected, predecessor["observations"][1] | {"retest_link": {"reason": "tampered"}}]},
            {"observations": [corrected, predecessor["observations"][1] | {"source_file_sha256": "x"}]},
            {"observations": [corrected, predecessor["observations"][1], predecessor["observations"][1]]},
        ]
        for revision in invalid_revisions:
            with self.subTest(revision=revision):
                with self.assertRaises(HTTPException) as error:
                    check_report_revision_observation_continuity(
                        predecessor_content=predecessor, revision_content=revision,
                    )
                self.assertEqual(error.exception.status_code, 409)


    def test_revision_snapshot_must_bind_exact_predecessor_id_and_digest(self):
        from app.api.laboratory_opto_reports import check_report_revision_snapshot_lineage

        content = {
            "predecessor_snapshot_report_id": 41,
            "predecessor_snapshot_sha256": "a" * 64,
        }
        check_report_revision_snapshot_lineage(
            content=content, predecessor_report_id=41,
            predecessor_snapshot_sha256="a" * 64,
        )
        invalid_cases = [
            (content | {"predecessor_snapshot_report_id": 42}, 41, "a" * 64),
            (content | {"predecessor_snapshot_sha256": "b" * 64}, 41, "a" * 64),
            ({"predecessor_snapshot_report_id": 41}, 41, "a" * 64),
        ]
        for snapshot, predecessor_id, digest in invalid_cases:
            with self.subTest(snapshot=snapshot):
                with self.assertRaises(HTTPException) as error:
                    check_report_revision_snapshot_lineage(
                        content=snapshot, predecessor_report_id=predecessor_id,
                        predecessor_snapshot_sha256=digest,
                    )
                self.assertEqual(error.exception.status_code, 409)

    def test_report_revision_invalidates_scope_match_for_corrected_observation(self):
        from app.api.laboratory_opto_reports import _invalidate_corrected_scope_assessment

        content = {"technical_scope_assessment": {
            "assessment_status": "completed",
            "accreditation_claim": False,
            "covered_record_count": 2,
            "uncovered_record_count": 0,
            "observations": [
                {"record_id": 11, "covered": True, "matched_scopes": [{"scope_id": 3}]},
                {"record_id": 12, "covered": True, "matched_scopes": [{"scope_id": 4}]},
            ],
        }}
        _invalidate_corrected_scope_assessment(content, 11)
        assessment = content["technical_scope_assessment"]
        self.assertEqual(assessment["assessment_status"], "reassessment_required_after_data_correction")
        self.assertEqual(assessment["covered_record_count"], 1)
        self.assertEqual(assessment["uncovered_record_count"], 1)
        self.assertFalse(assessment["observations"][0]["covered"])
        self.assertEqual(assessment["observations"][0]["matched_scopes"], [])
        self.assertTrue(assessment["observations"][0]["reassessment_required"])
        self.assertTrue(assessment["superseded_assessment"]["observations"][0]["covered"])
        self.assertFalse(assessment["accreditation_claim"])

    def test_corrected_result_missing_from_scope_assessment_blocks_approval(self):
        from app.api.laboratory_opto_reports import _invalidate_corrected_scope_assessment

        content = {"technical_scope_assessment": {
            "assessment_type": "internal_technical_scope_match",
            "assessment_status": "completed",
            "accreditation_claim": False,
            "observation_count": 1,
            "covered_record_count": 1,
            "uncovered_record_count": 0,
            "observations": [
                {"record_id": 99, "covered": True, "matched_scopes": [{"scope_id": 5}]},
            ],
        }}
        _invalidate_corrected_scope_assessment(content, 100)
        assessment = content["technical_scope_assessment"]
        self.assertEqual(
            assessment["assessment_integrity_error"],
            "corrected_record_missing_from_scope_assessment",
        )
        self.assertTrue(_has_pending_scope_reassessment(content))

    def test_scope_reassessment_rejects_malformed_or_unlinked_snapshot_rows(self):
        from app.api.laboratory_opto_reports import _scope_reassessment_rows

        valid = {
            "technical_scope_assessment": {
                "observations": [
                    {"record_id": 10, "reassessment_required": True},
                    {"record_id": 11, "reassessment_required": False},
                ],
            },
            "observations": [
                {"record_id": 10, "measured_value": 1.2},
                {"record_id": 11, "measured_value": 1.3},
            ],
        }
        self.assertEqual(_scope_reassessment_rows(valid), [
            {"record_id": 10, "reassessment_required": True},
        ])
        invalid_snapshots = (
            {"technical_scope_assessment": {"observations": [None]}, "observations": []},
            {"technical_scope_assessment": {"observations": [{"record_id": 10, "reassessment_required": True}]},
             "observations": [{"record_id": 10}, {"record_id": 10}]},
            {"technical_scope_assessment": {"observations": [{"record_id": 10, "reassessment_required": True}]},
             "observations": [{"record_id": {"bad": "id"}}]},
            {"technical_scope_assessment": {"observations": [{"record_id": 10, "reassessment_required": True}]},
             "observations": [{"record_id": 11}]},
        )
        for snapshot in invalid_snapshots:
            with self.subTest(snapshot=snapshot):
                with self.assertRaises(HTTPException) as ctx:
                    _scope_reassessment_rows(snapshot)
                self.assertEqual(ctx.exception.status_code, 409)

    def test_report_preparation_requires_accepted_sample_receipt(self):
        from app.api.laboratory_opto_reports import _validate_report_sample_receipt

        _validate_report_sample_receipt(SimpleNamespace(receipt_status="accepted"))
        for status in ("pending", "rejected", "quarantined"):
            with self.subTest(receipt_status=status):
                with self.assertRaises(HTTPException) as ctx:
                    _validate_report_sample_receipt(SimpleNamespace(receipt_status=status))
                self.assertEqual(ctx.exception.status_code, 409)

    def test_open_whole_sample_disposition_blocks_report_preparation(self):
        import asyncio
        from app.api.laboratory_opto_reports import _ensure_no_open_report_sample_disposition

        class FakeDB:
            def __init__(self, disposition_id):
                self.disposition_id = disposition_id

            async def scalar(self, query):
                return self.disposition_id

        for disposition_id in (None,):
            asyncio.run(_ensure_no_open_report_sample_disposition(FakeDB(disposition_id), 5))
        for disposition_id in (41,):
            with self.subTest(disposition_id=disposition_id):
                with self.assertRaises(HTTPException) as ctx:
                    asyncio.run(_ensure_no_open_report_sample_disposition(FakeDB(disposition_id), 5))
                self.assertEqual(ctx.exception.status_code, 409)

    def test_report_disposition_query_targets_open_whole_sample_records(self):
        from sqlalchemy.dialects import postgresql
        from app.models.core import SampleDisposition
        from app.api.laboratory_opto_reports import select

        statement = select(SampleDisposition.id).where(
            SampleDisposition.sample_id == 5,
            SampleDisposition.aliquot_id.is_(None),
            SampleDisposition.status.in_(["requested", "approved"]),
        )
        sql = str(statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).lower()
        self.assertIn("sample_dispositions", sql)
        self.assertIn("aliquot_id is null", sql)
        self.assertIn("requested", sql)
        self.assertIn("approved", sql)

    def test_report_snapshot_provenance_sources_use_row_locks(self):
        from sqlalchemy.dialects import postgresql
        from app.models.core import ControlledDocument
        from app.models.optocoupler import LaboratoryOptocouplerImportBatch

        method_sql = str(_locked_report_snapshot_source_query(
            ControlledDocument, 7
        ).compile(dialect=postgresql.dialect())).upper()
        batch_sql = str(_locked_report_snapshot_source_query(
            LaboratoryOptocouplerImportBatch, 8
        ).compile(dialect=postgresql.dialect())).upper()
        self.assertIn("FOR UPDATE", method_sql)
        self.assertIn("CONTROLLED_DOCUMENTS", method_sql)
        self.assertIn("FOR UPDATE", batch_sql)
        self.assertIn("LABORATORY_OPTOCOUPLER_IMPORT_BATCHES", batch_sql)

    def test_report_lifecycle_query_uses_database_row_lock(self):
        from sqlalchemy.dialects import postgresql

        statement = _locked_report_query(42)
        sql = str(statement.compile(dialect=postgresql.dialect())).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("LABORATORY_OPTOCOUPLER_REPORTS", sql)

    def test_manual_report_record_requires_method_equipment_and_consistent_source_basis(self):
        record = SimpleNamespace(
            id=31, sample_id=4, product_id=8, equipment_id=12,
            method_document_id=15, method_version="B", specification_revision="C",
            measurement_time_basis="manual_entry", source_file_row=None, import_batch_id=None,
        )
        approved_method_version = SimpleNamespace(
            document_id=15, version="B", status="approved", approved_by=99,
            approved_at=datetime.now(timezone.utc),
        )
        _validate_report_record_provenance(
            record=record, sample_id=4, product_id=8,
            method=SimpleNamespace(id=15), method_version_record=approved_method_version,
            equipment=SimpleNamespace(id=12), import_batch=None,
        )
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_record_provenance(
                record=record, sample_id=4, product_id=8,
                method=SimpleNamespace(id=15),
                method_version_record=SimpleNamespace(
                    document_id=15, version="B", status="draft", approved_by=None, approved_at=None,
                ), equipment=SimpleNamespace(id=12), import_batch=None,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_record_provenance(
                record=record, sample_id=4, product_id=8,
                method=None, method_version_record=approved_method_version, equipment=SimpleNamespace(id=12), import_batch=None,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        # A missing referenced batch must never be silently downgraded to manual entry.
        record.import_batch_id = 21
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_record_provenance(
                record=record, sample_id=4, product_id=8,
                method=SimpleNamespace(id=15), method_version_record=approved_method_version,
                equipment=SimpleNamespace(id=12), import_batch=None,
            )
        self.assertEqual(ctx.exception.status_code, 409)

    def test_imported_report_record_requires_matching_committed_batch_and_file_digest(self):
        raw_file = b"original test-system export"
        digest = hashlib.sha256(raw_file).hexdigest()
        record = SimpleNamespace(
            id=32, sample_id=4, product_id=8, equipment_id=12,
            method_document_id=15, method_version="B", specification_revision="C",
            measurement_time_basis="source_export", source_file_row=7, import_batch_id=21,
            measured_at=datetime.fromisoformat("2026-12-01T14:30:00+08:00"),
        )
        batch = SimpleNamespace(
            id=21, status="committed", committed_by=99,
            committed_at=datetime.fromisoformat("2026-12-01T15:00:00+08:00"),
            sample_id=4, product_id=8, equipment_id=12,
            method_document_id=15, method_version="B",
            specification_revision="C", raw_file_data=raw_file, sha256=digest,
            parsed_rows=[{
                "source_row": 7, "valid": True, "unit_identifier": "U1",
                "measured_at": "2026-12-01T14:30:00+08:00",
                "parameter_code": "CTR", "measured_value": 125.0, "unit": "%",
                "raw_readings": [124.8, 125.1], "test_conditions": {"ambient_temperature_c": 25},
                "source_verdict": "pass", "measurement_time_basis": "source_export",
            }],
        )
        approved_method_version = SimpleNamespace(
            document_id=15, version="B", status="approved", approved_by=99,
            approved_at=datetime.now(timezone.utc),
        )
        record.unit_identifier = "U1"
        record.parameter_code = "CTR"
        record.measured_value = 125.0
        record.unit = "%"
        record.raw_readings = [124.8, 125.1]
        record.test_conditions = {"ambient_temperature_c": 25}
        record.source_verdict = "pass"
        _validate_report_record_provenance(
            record=record, sample_id=4, product_id=8,
            method=SimpleNamespace(id=15), method_version_record=approved_method_version, equipment=SimpleNamespace(id=12), import_batch=batch,
        )
        batch.product_id = 9
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_record_provenance(
                record=record, sample_id=4, product_id=8,
                method=SimpleNamespace(id=15), method_version_record=approved_method_version, equipment=SimpleNamespace(id=12), import_batch=batch,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        batch.product_id = 8
        batch.committed_by = None
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_record_provenance(
                record=record, sample_id=4, product_id=8,
                method=SimpleNamespace(id=15), method_version_record=approved_method_version, equipment=SimpleNamespace(id=12), import_batch=batch,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        batch.committed_by = 99
        batch.parsed_rows[0]["measured_value"] = 126.0
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_record_provenance(
                record=record, sample_id=4, product_id=8,
                method=SimpleNamespace(id=15), method_version_record=approved_method_version, equipment=SimpleNamespace(id=12), import_batch=batch,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        batch.parsed_rows[0]["measured_value"] = 125.0
        batch.parsed_rows[0]["measured_at"] = "2026-12-01T14:31:00+08:00"
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_record_provenance(
                record=record, sample_id=4, product_id=8,
                method=SimpleNamespace(id=15), method_version_record=approved_method_version, equipment=SimpleNamespace(id=12), import_batch=batch,
            )
        self.assertEqual(ctx.exception.status_code, 409)
        batch.parsed_rows[0]["measured_at"] = "2026-12-01T14:30:00+08:00"
        batch.raw_file_data = b"tampered export"
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_record_provenance(
                record=record, sample_id=4, product_id=8,
                method=SimpleNamespace(id=15), method_version_record=approved_method_version, equipment=SimpleNamespace(id=12), import_batch=batch,
            )
        self.assertEqual(ctx.exception.status_code, 409)

        # Missing source timestamps are explicitly based on the immutable batch commit instant.
        batch.raw_file_data = raw_file
        batch.parsed_rows[0]["measured_at"] = None
        batch.parsed_rows[0]["measurement_time_basis"] = "import_time_fallback"
        record.measurement_time_basis = "import_time_fallback"
        record.measured_at = batch.committed_at
        _validate_report_record_provenance(
            record=record, sample_id=4, product_id=8,
            method=SimpleNamespace(id=15), method_version_record=approved_method_version,
            equipment=SimpleNamespace(id=12), import_batch=batch,
        )
        record.measured_at = record.measured_at.replace(second=1)
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_record_provenance(
                record=record, sample_id=4, product_id=8,
                method=SimpleNamespace(id=15), method_version_record=approved_method_version,
                equipment=SimpleNamespace(id=12), import_batch=batch,
            )
        self.assertEqual(ctx.exception.status_code, 409)

    def test_report_retest_link_must_match_import_batch_target_and_reason(self):
        from app.api.laboratory_opto_reports import _validate_report_retest_import_provenance

        link = SimpleNamespace(original_test_record_id=10, reason="复测原因及批准依据")
        batch = SimpleNamespace(retest_of_record_id=10, retest_reason="复测原因及批准依据")
        _validate_report_retest_import_provenance(retest_link=link, import_batch=batch)

        batch.retest_of_record_id = 9
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_retest_import_provenance(retest_link=link, import_batch=batch)
        self.assertEqual(ctx.exception.status_code, 409)

        batch.retest_of_record_id = 10
        batch.retest_reason = "其他复测原因"
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_retest_import_provenance(retest_link=link, import_batch=batch)
        self.assertEqual(ctx.exception.status_code, 409)

        batch.retest_reason = link.reason
        with self.assertRaises(HTTPException) as ctx:
            _validate_report_retest_import_provenance(retest_link=None, import_batch=batch)
        self.assertEqual(ctx.exception.status_code, 409)

        ordinary_batch = SimpleNamespace(retest_of_record_id=None, retest_reason=None)
        _validate_report_retest_import_provenance(retest_link=None, import_batch=ordinary_batch)

    def test_report_reparses_import_batch_before_using_source_provenance(self):
        from unittest.mock import patch
        from app.api.laboratory_opto_reports import _verify_report_import_batch_integrity

        batch = SimpleNamespace(id=21)
        with patch(
            "app.api.laboratory_opto_imports._verify_import_batch_integrity"
        ) as verify:
            _verify_report_import_batch_integrity(batch)
        verify.assert_called_once_with(batch)

    def test_retest_report_displays_measurement_time_not_link_creation_time(self):
        link = {
            "created_at": "2026-12-01T11:05:00+08:00",
            "measured_at": "2026-12-01T11:00:00+08:00",
        }
        self.assertEqual(_retest_report_time_label(link), "2026-12-01T11:00:00+08:00")
        # Existing immutable report snapshots without the newer field remain readable.
        self.assertEqual(
            _retest_report_time_label({"created_at": "2026-12-01T11:05:00+08:00"}),
            "2026-12-01T11:05:00+08:00",
        )

    def test_report_retest_link_requires_exact_failed_original_and_chronology(self):
        from app.api.laboratory_opto_reports import _validate_report_retest_link

        original = SimpleNamespace(
            id=10, sample_id=4, product_id=8, unit_identifier="U001",
            parameter_code="CTR", specification_revision="R2",
            verdict="fail", measured_at=datetime.fromisoformat("2026-12-01T10:00:00+08:00"),
        )
        retest = SimpleNamespace(
            id=11, sample_id=4, product_id=8, unit_identifier="U001",
            parameter_code="CTR", specification_revision="R2",
            verdict="pass", measured_at=datetime.fromisoformat("2026-12-01T11:00:00+08:00"),
        )
        link = SimpleNamespace(
            original_test_record_id=10, retest_test_record_id=11,
            reason="复测原因及实验室批准依据",
        )
        _validate_report_retest_link(
            retest_record=retest, original_record=original, retest_link=link,
        )

        with self.assertRaises(HTTPException):
            _validate_report_retest_link(
                retest_record=retest, original_record=None, retest_link=link,
            )
        original.verdict = "pass"
        with self.assertRaises(HTTPException):
            _validate_report_retest_link(
                retest_record=retest, original_record=original, retest_link=link,
            )
        original.verdict = "fail"
        retest.parameter_code = "VCE"
        with self.assertRaises(HTTPException):
            _validate_report_retest_link(
                retest_record=retest, original_record=original, retest_link=link,
            )
        retest.parameter_code = "CTR"
        retest.measured_at = datetime.fromisoformat("2026-12-01T09:00:00+08:00")
        with self.assertRaises(HTTPException):
            _validate_report_retest_link(
                retest_record=retest, original_record=original, retest_link=link,
            )

    def test_fresh_pdf_export_requires_approved_current_report(self):
        check_report_pdf_export(status="approved")
        for status in ("draft", "technical_review", "technically_reviewed", "superseded", "recalled"):
            with self.subTest(status=status):
                with self.assertRaises(HTTPException) as ctx:
                    check_report_pdf_export(status=status)
                self.assertEqual(ctx.exception.status_code, 409)

    def test_report_snapshot_digest_detects_nested_content_tampering(self):
        report = SimpleNamespace(content={"observations": [{"measured_value": 125.0}], "metadata": {"method": "A"}})
        report.content["snapshot_sha256"] = _report_content_digest(report.content)
        self.assertEqual(_verify_report_snapshot(report), report.content["snapshot_sha256"])
        report.content["observations"][0]["measured_value"] = 126.0
        with self.assertRaises(HTTPException) as ctx:
            _verify_report_snapshot(report)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_report_snapshot_rejects_non_object_content(self):
        report = SimpleNamespace(content=["unexpected", "array"])
        with self.assertRaises(HTTPException) as ctx:
            _verify_report_snapshot(report)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_report_snapshot_rejects_non_finite_json_values_as_conflict(self):
        report = SimpleNamespace(content={"observations": [{"measured_value": float("nan")}], "snapshot_sha256": "0" * 64})
        with self.assertRaises(HTTPException) as ctx:
            _verify_report_snapshot(report)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_report_snapshot_rejects_malformed_digest_encoding(self):
        report = SimpleNamespace(content={"observations": [], "snapshot_sha256": "not-a-sha256"})
        with self.assertRaises(HTTPException) as ctx:
            _verify_report_snapshot(report)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_author_cannot_technically_review(self):
        with self.assertRaises(HTTPException) as ctx:
            check_technical_review(status="technical_review", created_by=10, actor_id=10)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_only_draft_can_enter_review(self):
        with self.assertRaises(HTTPException) as ctx:
            check_technical_review(status="draft", created_by=10, actor_id=11)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_author_and_reviewer_cannot_approve(self):
        for actor in (10, 11):
            with self.assertRaises(HTTPException) as ctx:
                check_approval(status="technically_reviewed", created_by=10, technical_reviewer_id=11, actor_id=actor)
            self.assertEqual(ctx.exception.status_code, 403)
        check_approval(status="technically_reviewed", created_by=10, technical_reviewer_id=11, actor_id=12)

    def test_approval_requires_technical_review(self):
        with self.assertRaises(HTTPException) as ctx:
            check_approval(status="draft", created_by=10, technical_reviewer_id=None, actor_id=12)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_approval_fails_closed_when_technical_reviewer_record_is_missing_or_invalid(self):
        for reviewer_id in (None, 0, -1, True, "11"):
            with self.subTest(reviewer_id=reviewer_id):
                with self.assertRaises(HTTPException) as ctx:
                    check_approval(
                        status="technically_reviewed", created_by=10,
                        technical_reviewer_id=reviewer_id, actor_id=12,
                    )
                self.assertEqual(ctx.exception.status_code, 409)


    def test_pdf_export_requires_approved_report_and_contains_pdf_signature(self):
        draft = SimpleNamespace(status="draft")
        with self.assertRaises(HTTPException) as ctx:
            build_report_pdf(draft)
        self.assertEqual(ctx.exception.status_code, 409)

        approved = SimpleNamespace(
            status="approved", report_code="OPTO-LAB-001", version=1,
            specification_revision="A",
            technical_reviewed_by=11,
            technical_reviewed_at=datetime(2026, 12, 15, 9, tzinfo=timezone.utc),
            approved_by=12,
            approved_at=datetime(2026, 12, 15, 10, tzinfo=timezone.utc),
            content={
                "customer": {"name": "测试客户"},
                "contract": {"code": "CT-001"},
                "sample": {"code": "S-001", "model": "EL817"},
                "product": {"code": "EL817", "name": "光电耦合器"},
                "observation_count": 1, "pass_count": 1, "fail_count": 0,
                "observations": [{
                    "unit_identifier": "U001", "parameter_code": "CTR",
                    "measured_value": 125.0, "raw_readings": [124.8, 125.1, 125.0],
                    "data_quality_warnings": [], "import_batch_id": 7, "source_filename": "CTR-2026-001.xlsx", "source_file_sha256": "a" * 64, "source_file_row": 12, "measurement_time_basis": "source_export", "source_verdict": "pass", "unit": "%",
                    "lower_limit": 100.0, "upper_limit": 200.0,
                    "verdict": "pass", "method_version": "A",
                    "equipment_code": "EQ-01",
                    "test_conditions": {"led_forward_current_ma": 10, "ambient_temperature_c": 25},
                }],
                "disclaimer": "结果仅适用于本次客户送检样品。",
            },
        )
        approved.content["snapshot_sha256"] = _report_content_digest(approved.content)
        pdf = build_report_pdf(approved)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 1000)

        # Exercise result/provenance tables across multiple PDF pages.
        first_observation = approved.content["observations"][0]
        approved.content["observations"] = [
            {
                **first_observation,
                "record_id": index,
                "unit_identifier": f"U{index:03d}",
                "source_file_row": index + 1,
                "source_filename": f"CTR-export-{index:03d}-with-a-long-source-file-name.xlsx",
                "equipment_calibration": {"status": "pass"},
            }
            for index in range(1, 61)
        ]
        approved.content["observation_count"] = 60
        approved.content["snapshot_sha256"] = _report_content_digest(approved.content)
        multi_page_pdf = build_report_pdf(approved)
        self.assertTrue(multi_page_pdf.startswith(b"%PDF"))
        self.assertGreater(len(multi_page_pdf), len(pdf))

    def test_legacy_snapshot_verification_requires_independent_approved_report_review(self):
        args = dict(
            status="approved", snapshot_sha256=None, created_by=10,
            technical_reviewer_id=11, approved_by=12, actor_id=13,
            evidence_reference="ARCHIVE-PDF-2025-001",
            verification_notes="Compared archived issued report and controlled source records.",
        )
        check_legacy_snapshot_verification(**args)
        for actor in (10, 11, 12):
            with self.subTest(actor=actor):
                with self.assertRaises(HTTPException) as ctx:
                    check_legacy_snapshot_verification(**{**args, "actor_id": actor})
                self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(HTTPException) as ctx:
            check_legacy_snapshot_verification(**{**args, "snapshot_sha256":"a" * 64})
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            check_legacy_snapshot_verification(**{**args, "status":"draft"})
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            check_legacy_snapshot_verification(**{**args, "verification_notes":"too short"})
        self.assertEqual(ctx.exception.status_code, 422)

    def test_legacy_delivery_pdf_requires_valid_pdf_and_independent_verifier(self):
        pdf = b"%PDF-1.7\\narchived customer copy\\n%%EOF"
        args = dict(delivery_report_id=7, report_id=7, delivered_by=20, report_created_by=21,
            technical_reviewer_id=22, approved_by=23, actor_id=24, content_type="application/pdf",
            filename="issued.pdf", pdf_content=pdf, evidence_reference="EMAIL-ARCHIVE-2025-09",
            verification_notes="Compared archived issued PDF against original email and controlled report evidence.")
        self.assertEqual(check_legacy_delivery_artifact_verification(**args), hashlib.sha256(pdf).hexdigest())
        for actor in (20, 21, 22, 23):
            with self.subTest(actor=actor):
                with self.assertRaises(HTTPException) as ctx:
                    check_legacy_delivery_artifact_verification(**{**args, "actor_id": actor})
                self.assertEqual(ctx.exception.status_code, 403)
        for changes, expected in (({"pdf_content": b"not a PDF"}, 422), ({"content_type": "text/plain"}, 415),
            ({"delivery_report_id": 8}, 422), ({"pdf_content": b"%PDF-1.7"}, 422)):
            with self.subTest(changes=changes):
                with self.assertRaises(HTTPException) as ctx:
                    check_legacy_delivery_artifact_verification(**{**args, **changes})
                self.assertEqual(ctx.exception.status_code, expected)

    def test_delivery_archive_and_legacy_attestations_are_append_only(self):
        from app.models.optocoupler import (
            LaboratoryOptocouplerReportArtifact,
            LaboratoryOptocouplerLegacyDeliveryArtifact,
            LaboratoryOptocouplerLegacySnapshotVerification,
            _block_opto_history_mutation,
            _block_opto_history_delete,
        )
        for model in (
            LaboratoryOptocouplerReportArtifact,
            LaboratoryOptocouplerLegacyDeliveryArtifact,
            LaboratoryOptocouplerLegacySnapshotVerification,
        ):
            with self.subTest(model=model.__name__):
                item = model()
                with self.assertRaisesRegex(ValueError, "append-only"):
                    _block_opto_history_mutation(None, None, item)
                with self.assertRaisesRegex(ValueError, "cannot be deleted"):
                    _block_opto_history_delete(None, None, item)

    def test_delivery_and_legacy_verification_queries_lock_parent_report(self):
        from app.api.laboratory_opto_reports import _locked_report_query
        statement = _locked_report_query(41)
        self.assertTrue(statement._for_update_arg is not None)
        self.assertIn("laboratory_optocoupler_reports.id", str(statement))

    def test_legacy_attestations_and_replacement_links_are_database_unique_and_restricted(self):
        from sqlalchemy import UniqueConstraint
        from app.models.optocoupler import (
            LaboratoryOptocouplerReportDelivery,
            LaboratoryOptocouplerLegacySnapshotVerification,
            LaboratoryOptocouplerLegacyDeliveryArtifact,
            LaboratoryOptocouplerReportArtifact,
        )

        unique_columns = lambda model: {
            tuple(column.name for column in constraint.columns)
            for constraint in model.__table__.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        self.assertIn(("report_id",), unique_columns(LaboratoryOptocouplerLegacySnapshotVerification))
        self.assertIn(("delivery_id",), unique_columns(LaboratoryOptocouplerLegacyDeliveryArtifact))
        self.assertIn(("delivery_id",), unique_columns(LaboratoryOptocouplerReportArtifact))
        self.assertIn(("replaces_delivery_id",), unique_columns(LaboratoryOptocouplerReportDelivery))

        expected = (
            (LaboratoryOptocouplerLegacySnapshotVerification, "report_id"),
            (LaboratoryOptocouplerLegacySnapshotVerification, "verified_by"),
            (LaboratoryOptocouplerLegacyDeliveryArtifact, "delivery_id"),
            (LaboratoryOptocouplerLegacyDeliveryArtifact, "report_id"),
            (LaboratoryOptocouplerLegacyDeliveryArtifact, "verified_by"),
            (LaboratoryOptocouplerReportDelivery, "replaces_delivery_id"),
        )
        for model, column_name in expected:
            with self.subTest(model=model.__name__, column=column_name):
                foreign_key = next(
                    fk for fk in model.__table__.foreign_keys
                    if fk.parent.name == column_name
                )
                self.assertEqual(foreign_key.ondelete, "RESTRICT")

    def test_delivery_artifacts_enforce_matching_delivery_and_report_foreign_keys(self):
        from sqlalchemy import ForeignKeyConstraint, UniqueConstraint
        from app.models.optocoupler import (
            LaboratoryOptocouplerReportDelivery,
            LaboratoryOptocouplerReportArtifact,
            LaboratoryOptocouplerLegacyDeliveryArtifact,
        )
        parent_unique = {
            tuple(c.name for c in constraint.columns)
            for constraint in LaboratoryOptocouplerReportDelivery.__table__.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        self.assertIn(("id", "report_id"), parent_unique)
        for model in (LaboratoryOptocouplerReportArtifact, LaboratoryOptocouplerLegacyDeliveryArtifact):
            composite = [fk for fk in model.__table__.constraints if isinstance(fk, ForeignKeyConstraint)
                         and list(fk.column_keys) == ["delivery_id", "report_id"]]
            self.assertEqual(len(composite), 1, model.__name__)
            self.assertEqual([element.column.name for element in composite[0].elements], ["id", "report_id"])
            self.assertEqual(composite[0].ondelete, "RESTRICT")




    def test_report_and_delivery_chains_reject_self_references(self):
        from sqlalchemy import CheckConstraint
        from app.models.optocoupler import (
            LaboratoryOptocouplerReport,
            LaboratoryOptocouplerReportDelivery,
        )
        expected = (
            (LaboratoryOptocouplerReport, "ck_lab_opto_report_not_own_predecessor",
             "supersedes_report_id IS NULL OR supersedes_report_id != id"),
            (LaboratoryOptocouplerReportDelivery, "ck_lab_opto_delivery_not_own_replacement",
             "replaces_delivery_id IS NULL OR replaces_delivery_id != id"),
        )
        for model, name, expression in expected:
            with self.subTest(model=model.__name__):
                checks = [
                    constraint for constraint in model.__table__.constraints
                    if isinstance(constraint, CheckConstraint)
                ]
                self.assertTrue(any(
                    constraint.name == name and str(constraint.sqltext) == expression
                    for constraint in checks
                ))

    def test_report_revision_predecessor_must_share_report_code_in_database(self):
        from sqlalchemy import ForeignKeyConstraint, UniqueConstraint
        from app.models.optocoupler import LaboratoryOptocouplerReport
        unique = {
            tuple(column.name for column in constraint.columns)
            for constraint in LaboratoryOptocouplerReport.__table__.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        self.assertIn(("id", "report_code"), unique)
        composite = [
            constraint for constraint in LaboratoryOptocouplerReport.__table__.constraints
            if isinstance(constraint, ForeignKeyConstraint)
            and tuple(constraint.column_keys) == ("supersedes_report_id", "report_code")
        ]
        self.assertEqual(len(composite), 1)
        self.assertEqual(composite[0].name, "fk_lab_opto_report_predecessor_code")
        self.assertEqual(
            [element.column.name for element in composite[0].elements],
            ["id", "report_code"],
        )
        self.assertEqual(composite[0].ondelete, "RESTRICT")

    def test_customer_notice_enforces_delivery_report_identity_and_replacement_pair(self):
        from sqlalchemy import CheckConstraint, ForeignKeyConstraint
        from app.models.optocoupler import (
            LaboratoryOptocouplerReportNotice,
            LaboratoryOptocouplerReportDelivery,
        )
        parent_unique = {
            tuple(column.name for column in constraint.columns)
            for constraint in LaboratoryOptocouplerReportDelivery.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("id", "report_id"), parent_unique)

        foreign_keys = [
            constraint for constraint in LaboratoryOptocouplerReportNotice.__table__.constraints
            if isinstance(constraint, ForeignKeyConstraint)
        ]
        expected = {
            ("original_delivery_id", "original_report_id"): (
                "fk_lab_opto_notice_original_delivery_report", ["id", "report_id"]
            ),
            ("replacement_delivery_id", "replacement_report_id"): (
                "fk_lab_opto_notice_replacement_delivery_report", ["id", "report_id"]
            ),
        }
        for columns, (name, referred_columns) in expected.items():
            matches = [fk for fk in foreign_keys if tuple(fk.column_keys) == columns]
            self.assertEqual(len(matches), 1, columns)
            self.assertEqual(matches[0].name, name)
            self.assertEqual([element.column.name for element in matches[0].elements], referred_columns)
            self.assertEqual(matches[0].ondelete, "RESTRICT")

        checks = [
            constraint for constraint in LaboratoryOptocouplerReportNotice.__table__.constraints
            if isinstance(constraint, CheckConstraint)
        ]
        self.assertTrue(any(
            constraint.name == "ck_lab_opto_notice_replacement_pair"
            and "recalled" in str(constraint.sqltext)
            and "superseded" in str(constraint.sqltext)
            for constraint in checks
        ))

    def test_retained_delivery_pdf_must_match_report_snapshot_and_file_digest(self):
        report = SimpleNamespace(id=17, content={"observations": [{"measured_value": 12.5}]})
        report.content["snapshot_sha256"] = _report_content_digest(report.content)
        pdf_bytes = b"%PDF-1.7 exact issued bytes"
        artifact = SimpleNamespace(
            id=3, report_id=17, snapshot_sha256=report.content["snapshot_sha256"],
            pdf_sha256=hashlib.sha256(pdf_bytes).hexdigest(), pdf_content=pdf_bytes,
        )
        self.assertIs(_verify_delivery_artifact_integrity(artifact, report), artifact)
        artifact.pdf_content = b"%PDF-1.7 altered bytes"
        with self.assertRaises(HTTPException) as ctx:
            _verify_delivery_artifact_integrity(artifact, report)
        self.assertEqual(ctx.exception.status_code, 409)
        artifact.pdf_content = pdf_bytes
        artifact.report_id = 18
        with self.assertRaises(HTTPException) as ctx:
            _verify_delivery_artifact_integrity(artifact, report)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_retained_delivery_pdf_rejects_malformed_integrity_metadata(self):
        report = SimpleNamespace(content={"observations": []})
        report.content["snapshot_sha256"] = _report_content_digest(report.content)
        artifact = SimpleNamespace(
            id=4, report_id=17, snapshot_sha256=None,
            pdf_sha256="0" * 64, pdf_content=b"%PDF-1.7 retained bytes",
        )
        with self.assertRaises(HTTPException) as ctx:
            _verify_delivery_artifact_integrity(artifact, report)
        self.assertEqual(ctx.exception.status_code, 409)

        artifact.snapshot_sha256 = report.content["snapshot_sha256"]
        artifact.pdf_content = "not-bytes"
        with self.assertRaises(HTTPException) as ctx:
            _verify_delivery_artifact_integrity(artifact, report)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_delivery_requires_recipient_and_evidence(self):
        payload = ReportDeliveryCreate(
            channel="email", recipient_name="客户质量部",
            recipient_email="qa@example.com", evidence_reference="MAIL-2026-001",
        )
        self.assertEqual(payload.channel, "email")
        self.assertEqual(payload.recipient_name, "客户质量部")
        with self.assertRaises(Exception):
            ReportDeliveryCreate(channel="fax", recipient_name="客户", evidence_reference="REF-1")
        with self.assertRaises(Exception):
            ReportDeliveryCreate(channel="email", recipient_name="客户", evidence_reference="REF-1")

    def test_delivery_channel_is_normalized(self):
        payload = ReportDeliveryCreate(
            channel=" PORTAL ", recipient_name="客户质量部",
            evidence_reference="PORTAL-ACK-001",
        )
        self.assertEqual(payload.channel, "portal")

    def test_delivery_email_must_have_valid_address_syntax(self):
        payload = ReportDeliveryCreate(
            channel="email", recipient_name="客户质量部",
            recipient_email=" qa@example.com ", evidence_reference="MAIL-ACK-001",
        )
        self.assertEqual(payload.recipient_email, "qa@example.com")
        for invalid in ("not-an-email", "qa@", "@example.com", "qa @example.com"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(Exception):
                    ReportDeliveryCreate(
                        channel="email", recipient_name="客户质量部",
                        recipient_email=invalid, evidence_reference="MAIL-ACK-001",
                    )

    def test_corrected_verdict_requires_valid_snapshot_acceptance_limits(self):
        self.assertEqual(calculate_corrected_verdict(measured_value=5, lower_limit=5, upper_limit=10), "pass")
        self.assertEqual(calculate_corrected_verdict(measured_value=10, lower_limit=5, upper_limit=10), "pass")
        self.assertEqual(calculate_corrected_verdict(measured_value=4.9, lower_limit=5, upper_limit=10), "fail")
        self.assertEqual(calculate_corrected_verdict(measured_value=10.1, lower_limit=5, upper_limit=10), "fail")
        self.assertEqual(calculate_corrected_verdict(measured_value=5, lower_limit=5, upper_limit=None), "pass")
        for measured, lower, upper in (
            (5, None, None), (5, 10, 5), (5, float("nan"), 10),
            (5, 1, float("inf")), (float("nan"), 1, 10), (True, 1, 10),
        ):
            with self.subTest(measured=measured, lower=lower, upper=upper):
                with self.assertRaises(HTTPException):
                    calculate_corrected_verdict(measured_value=measured, lower_limit=lower, upper_limit=upper)

    def test_replacement_delivery_must_match_exact_predecessor_and_recipient(self):
        valid = dict(
            report_status="approved", supersedes_report_id=10, replaces_delivery_id=20,
            predecessor_delivery_report_id=10, old_recipient_name="Customer QA",
            new_recipient_name="customer qa", old_recipient_email="qa@example.com",
            new_recipient_email="QA@example.com", already_replaced=False,
        )
        check_replacement_delivery(**valid)
        for changed, expected in (
            ({"replaces_delivery_id": None}, 422),
            ({"predecessor_delivery_report_id": 11}, 422),
            ({"new_recipient_name": "Other recipient"}, 422),
            ({"new_recipient_email": "other@example.com"}, 422),
            ({"already_replaced": True}, 409),
            ({"report_status": "draft"}, 409),
        ):
            with self.subTest(changed=changed):
                with self.assertRaises(HTTPException) as ctx:
                    check_replacement_delivery(**(valid | changed))
                self.assertEqual(ctx.exception.status_code, expected)

    def test_supersession_notice_requires_approved_replacement_and_customer_delivery(self):
        valid = dict(
            original_status="superseded", replacement_status="approved",
            original_report_id=10, replacement_predecessor_id=10,
            original_report_code="R-001", replacement_report_code="R-001",
            original_delivery_report_id=10, replacement_delivery_exists=True,
            replacement_delivery_predecessor_id=20, original_delivery_id=20,
            notice_exists=False,
        )
        check_supersession_notice(**valid)
        for changed, expected in (
            ({"replacement_status": "draft"}, 409),
            ({"replacement_predecessor_id": 11}, 422),
            ({"replacement_report_code": "R-002"}, 422),
            ({"original_delivery_report_id": 11}, 422),
            ({"replacement_delivery_exists": False}, 409),
            ({"replacement_delivery_predecessor_id": 21}, 422),
            ({"replacement_delivery_predecessor_id": None}, 422),
            ({"notice_exists": True}, 409),
        ):
            with self.subTest(changed=changed):
                with self.assertRaises(HTTPException) as ctx:
                    check_supersession_notice(**(valid | changed))
                self.assertEqual(ctx.exception.status_code, expected)

    def test_customer_notice_payloads_reject_invalid_types_channels_and_blank_evidence(self):
        valid_recall = dict(original_delivery_id=1, channel="email", evidence_reference="MAIL-123")
        self.assertEqual(ReportRecallNoticeCreate(**valid_recall).channel, "email")
        for changed in (
            {"channel": "phone"},
            {"evidence_reference": "   "},
            {"original_delivery_id": 0},
        ):
            with self.subTest(recall=changed):
                with self.assertRaises(ValueError):
                    ReportRecallNoticeCreate(**(valid_recall | changed))

        valid_supersession = dict(
            replacement_report_id=2, original_delivery_id=1,
            replacement_delivery_id=3,
            notice_type="superseded", channel="portal",
            evidence_reference="PORTAL-123",
        )
        self.assertEqual(
            ReportSupersessionNoticeCreate(**valid_supersession).notice_type,
            "superseded",
        )
        for changed in (
            {"notice_type": "recalled"},
            {"notice_type": "unknown"},
            {"channel": "phone"},
            {"evidence_reference": "   "},
            {"replacement_report_id": 0},
            {"original_delivery_id": 0},
            {"replacement_delivery_id": 0},
            {"replacement_delivery_id": True},
        ):
            with self.subTest(supersession=changed):
                with self.assertRaises(ValueError):
                    ReportSupersessionNoticeCreate(**(valid_supersession | changed))

    def test_customer_notice_must_preserve_original_recipient_identity(self):
        check_notice_recipient(
            original_recipient_name="Customer QA", original_recipient_email="qa@example.com",
            replacement_recipient_name="customer qa", replacement_recipient_email="QA@example.com",
        )
        with self.assertRaises(HTTPException) as ctx:
            check_notice_recipient(
                original_recipient_name="Customer QA", original_recipient_email="qa@example.com",
                replacement_recipient_name="Other QA", replacement_recipient_email="qa@example.com",
            )
        self.assertEqual(ctx.exception.status_code, 422)

    def test_replacement_report_must_preserve_customer_sample_and_product(self):
        original = {
            "customer": {"id": 1}, "sample": {"id": 2}, "product": {"id": 3},
        }
        check_report_business_identity(original_content=original, replacement_content=original)
        for section in ("customer", "sample", "product"):
            replacement = {key: dict(value) for key, value in original.items()}
            replacement[section]["id"] += 100
            with self.subTest(section=section):
                with self.assertRaises(HTTPException) as ctx:
                    check_report_business_identity(original_content=original, replacement_content=replacement)
                self.assertEqual(ctx.exception.status_code, 422)

    def test_only_approved_report_can_be_revised(self):
        with self.assertRaises(HTTPException) as ctx:
            check_revision(status="draft", reason="Correct a clerical error")
        self.assertEqual(ctx.exception.status_code, 409)
        check_revision(status="approved", reason="Correct a clerical error")


    def test_report_recall_requires_issued_report_delivery_independent_actor_and_reason(self):
        valid = dict(
            status="approved", created_by=10, technical_reviewer_id=11,
            approver_id=12, actor_id=13, reason="客户发现报告存在重大数据错误",
            has_delivery=True,
        )
        check_report_recall(**valid)
        check_report_recall(**(valid | {"status": "superseded"}))
        for changed, expected in (
            ({"status": "draft"}, 409),
            ({"status": "recalled"}, 409),
            ({"has_delivery": False}, 409),
            ({"actor_id": 10}, 403),
            ({"actor_id": 11}, 403),
            ({"actor_id": 12}, 403),
            ({"reason": "原因"}, 422),
        ):
            with self.subTest(changed=changed):
                with self.assertRaises(HTTPException) as ctx:
                    check_report_recall(**(valid | changed))
                self.assertEqual(ctx.exception.status_code, expected)


    def test_customer_notice_is_unique_per_original_delivery_in_database(self):
        from app.models.optocoupler import LaboratoryOptocouplerReportNotice

        unique_constraints = {
            tuple(constraint.columns.keys())
            for constraint in LaboratoryOptocouplerReportNotice.__table__.constraints
            if getattr(constraint, "unique", False) or constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("original_delivery_id", "notice_type"), unique_constraints)
        self.assertNotIn(("original_delivery_id",), unique_constraints)


def test_report_task_evidence_requires_completed_matching_controlled_task():
    from app.api.laboratory_opto_reports import _validate_report_task_link

    record = SimpleNamespace(
        id=90, task_id=12, sample_id=5, equipment_id=7, recorded_by=22,
        method_document_id=31, method_version="V2", test_stage="reliability",
        measured_at=datetime(2026, 12, 4, 9, 30, tzinfo=timezone.utc),
    )
    task = SimpleNamespace(
        id=12, sample_id=5, equipment_id=7, assigned_to=22, created_by=19,
        status="completed", completed_at=datetime(2026, 12, 4, 10, tzinfo=timezone.utc),
        started_at=datetime(2026, 12, 4, 9, tzinfo=timezone.utc),
        external_provider_id=None, template_id=44, task_code="TASK-12",
        method_version="V2",
    )
    template = SimpleNamespace(
        id=44, is_active=True, method_document_id=31, method_version="V2",
        test_type="reliability", template_code="OPTO-REL",
    )
    evidence = _validate_report_task_link(
        record=record, task=task, template=template, sample_id=5,
    )
    assert evidence["task_id"] == 12
    assert evidence["task_code"] == "TASK-12"
    assert evidence["task_completed_at"] == task.completed_at.isoformat()
    assert evidence["task_template_code"] == "OPTO-REL"


def test_report_task_evidence_rejects_incomplete_or_mismatched_task_links():
    from app.api.laboratory_opto_reports import _validate_report_task_link

    record = SimpleNamespace(
        id=90, task_id=12, sample_id=5, equipment_id=7, recorded_by=22,
        method_document_id=31, method_version="V2", test_stage="reliability",
        measured_at=datetime(2026, 12, 4, 9, 30, tzinfo=timezone.utc),
    )
    task = SimpleNamespace(
        id=12, sample_id=5, equipment_id=7, assigned_to=22, created_by=19,
        status="completed", completed_at=datetime(2026, 12, 4, 10, tzinfo=timezone.utc),
        started_at=datetime(2026, 12, 4, 9, tzinfo=timezone.utc),
        external_provider_id=None, template_id=44, task_code="TASK-12",
        method_version="V2",
    )
    template = SimpleNamespace(
        id=44, is_active=True, method_document_id=31, method_version="V2",
        test_type="reliability", template_code="OPTO-REL",
    )
    invalid = [
        (task, template, 6),
        (task, template, 5, {"status": "in_progress"}),
        (task, template, 5, {"equipment_id": 8}),
        (task, template, 5, {"assigned_to": 23}),
        (task, template, 5, {"external_provider_id": 3}),
        (task, template, 5, {"method_version": "V1"}),
        (task, template, 5, {"template_id": 45}),
        (task, template, 5, {"started_at": datetime(2026, 12, 4, 9, 45, tzinfo=timezone.utc)}),
        (task, template, 5, {"completed_at": datetime(2026, 12, 4, 9, 15, tzinfo=timezone.utc)}),
    ]
    for case in invalid:
        candidate_task, candidate_template, sample_id, *changes = case
        if changes:
            candidate_task = SimpleNamespace(**(vars(candidate_task) | changes[0]))
        with unittest.TestCase().subTest(sample_id=sample_id, changes=changes):
            with unittest.TestCase().assertRaises(HTTPException):
                _validate_report_task_link(
                    record=record, task=candidate_task,
                    template=candidate_template, sample_id=sample_id,
                )


def test_report_task_evidence_keeps_legacy_unlinked_records_explicitly_unlinked():
    from app.api.laboratory_opto_reports import _validate_report_task_link

    record = SimpleNamespace(task_id=None)
    assert _validate_report_task_link(
        record=record, task=None, template=None, sample_id=5,
    ) is None


def test_report_task_evidence_rejects_missing_or_out_of_window_measurement_time():
    from app.api.laboratory_opto_reports import _validate_report_task_link

    record = SimpleNamespace(
        id=90, task_id=12, sample_id=5, equipment_id=7, recorded_by=22,
        method_document_id=31, method_version="V2", test_stage="reliability",
        measured_at=None,
    )
    task = SimpleNamespace(
        id=12, sample_id=5, equipment_id=7, assigned_to=22, created_by=19,
        status="completed", completed_at=datetime(2026, 12, 4, 10, tzinfo=timezone.utc),
        started_at=datetime(2026, 12, 4, 9, tzinfo=timezone.utc),
        external_provider_id=None, template_id=44, task_code="TASK-12",
        method_version="V2",
    )
    template = SimpleNamespace(
        id=44, is_active=True, method_document_id=31, method_version="V2",
        test_type="reliability", template_code="OPTO-REL",
    )
    for measured_at in (
        None,
        datetime(2026, 12, 4, 8, 59, tzinfo=timezone.utc),
        datetime(2026, 12, 4, 10, 1, tzinfo=timezone.utc),
    ):
        record.measured_at = measured_at
        with unittest.TestCase().subTest(measured_at=measured_at):
            with unittest.TestCase().assertRaises(HTTPException):
                _validate_report_task_link(
                    record=record, task=task, template=template, sample_id=5,
                )


if __name__ == "__main__":
    unittest.main()


def test_report_code_and_version_are_protected_by_database_unique_constraint():
    from app.models.optocoupler import LaboratoryOptocouplerReport

    unique_constraints = {
        tuple(constraint.columns.keys())
        for constraint in LaboratoryOptocouplerReport.__table__.constraints
        if getattr(constraint, "unique", False) or constraint.__class__.__name__ == "UniqueConstraint"
    }
    assert ("report_code", "version") in unique_constraints
    assert ("supersedes_report_id",) in unique_constraints


    def test_report_requires_approved_no_impact_for_superseded_method_revision(self):
        from app.api.laboratory_opto_reports import _validate_report_method_change

        _validate_report_method_change(
            record_method_version="B", current_method_version="B",
            assessment_status=None, disposition=None,
        )
        valid_review = dict(
            assessment_created_by=1, assessment_reviewed_by=2,
            assessment_reviewed_at=datetime.now(timezone.utc),
            assessment_review_conclusion="Independent review confirms no impact.",
            assessment_application_recorded=True,
        )
        _validate_report_method_change(
            record_method_version="A", current_method_version="B",
            assessment_status="approved", disposition="no_impact", **valid_review,
        )
        invalid_cases = (
            (None, None),
            ("pending", None),
            ("approved", "revalidation_required"),
            ("approved", "retest_required"),
            ("approved", "withdraw_method"),
            ("rejected", "no_impact"),
        )
        for status, disposition in invalid_cases:
            with self.subTest(status=status, disposition=disposition):
                with self.assertRaises(HTTPException) as error:
                    _validate_report_method_change(
                        record_method_version="A", current_method_version="B",
                        assessment_status=status, disposition=disposition,
                        **(valid_review if status == "approved" and disposition == "no_impact" else {}),
                    )
                self.assertEqual(error.exception.status_code, 409)


    def test_method_change_application_event_must_match_assessment_snapshot(self):
        from types import SimpleNamespace
        from app.api.laboratory_opto_reports import _method_change_application_event_matches

        assessment = SimpleNamespace(
            id=21, method_document_id=7, from_version="A", to_version="B",
            proposed_disposition="no_impact",
        )
        event = SimpleNamespace(
            assessment_id=21, event_type="impact_assessment_applied", actor_id=4,
            details={
                "method_document_id": 7, "from_version": "A", "to_version": "B",
                "disposition": "no_impact", "applied_by": 4,
                "applied_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        self.assertTrue(_method_change_application_event_matches(
            assessment=assessment, event=event,
        ))
        event.details["to_version"] = "C"
        self.assertFalse(_method_change_application_event_matches(
            assessment=assessment, event=event,
        ))

    def test_report_method_locks_are_deduplicated_and_sorted_independent_of_observation_order(self):
        import asyncio
        from types import SimpleNamespace
        from app.api.laboratory_opto_reports import _validate_report_current_method_impacts

        class FakeResult:
            def __init__(self, rows):
                self.rows = rows
            def all(self):
                return self.rows

        class FakeDB:
            def __init__(self):
                self.queries = []
            async def scalars(self, query):
                self.queries.append(query)
                if len(self.queries) == 1:
                    return FakeResult([
                        SimpleNamespace(id=3, current_version="A", status="active"),
                        SimpleNamespace(id=9, current_version="B", status="active"),
                    ])
                return FakeResult([])

        observations = [
            {"method_document_id": 9, "method_version": "B"},
            {"method_document_id": 3, "method_version": "A"},
            {"method_document_id": 9, "method_version": "B"},
        ]
        db = FakeDB()
        asyncio.run(_validate_report_current_method_impacts(db, {"observations": observations}))
        self.assertEqual(len(db.queries), 1)
        method_query = db.queries[0]
        self.assertEqual(
            [column.name for column in method_query._order_by_clauses],
            ["id"],
        )
        self.assertTrue(method_query._for_update_arg)

    def test_report_preparation_locks_all_methods_in_stable_id_order(self):
        from sqlalchemy.dialects import postgresql
        from app.api.laboratory_opto_reports import _locked_report_methods_query

        statement = _locked_report_methods_query([9, 3, 9, 5])
        sql = str(statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )).lower()
        self.assertIn("controlled_documents.id in (3, 5, 9)", sql)
        self.assertEqual(
            [column.name for column in statement._order_by_clauses],
            ["id"],
        )
        self.assertTrue(statement._for_update_arg)

    def test_report_preparation_locks_equipment_in_stable_id_order(self):
        from sqlalchemy.dialects import postgresql
        from app.api.laboratory_opto_reports import _locked_report_equipments_query

        statement = _locked_report_equipments_query([9, 3, 9, 5])
        sql = str(statement.compile(
            dialect=postgresql.dialect(),
            compile_kwargs={"literal_binds": True},
        )).lower()
        self.assertIn("equipment.id in (3, 5, 9)", sql)
        self.assertEqual(
            [column.name for column in statement._order_by_clauses],
            ["id"],
        )
        self.assertTrue(statement._for_update_arg)

    def test_report_method_impact_is_rechecked_before_approval_and_delivery(self):
        import asyncio
        from types import SimpleNamespace
        from app.api.laboratory_opto_reports import _validate_report_current_method_impacts

        class FakeResult:
            def __init__(self, rows):
                self.rows = rows

            def all(self):
                return self.rows

        class FakeDB:
            def __init__(self, method, assessment, events=None):
                self.results = [
                    [method],
                    [] if assessment is None else [assessment],
                    list(events or []),
                ]

            async def scalars(self, query):
                return FakeResult(self.results.pop(0))

        content = {"observations": [{
            "method_document_id": 7, "method_version": "A",
        }]}
        current = SimpleNamespace(id=7, current_version="A", status="active")
        asyncio.run(_validate_report_current_method_impacts(FakeDB(current, None), content))
        superseded = SimpleNamespace(id=7, current_version="B", status="active")
        no_impact = SimpleNamespace(
            id=21, method_document_id=7, from_version="A", to_version="B",
            status="approved", proposed_disposition="no_impact",
            created_by=1, reviewed_by=2, reviewed_at=datetime.now(timezone.utc),
            review_conclusion="Independent review confirms no impact.",
        )
        applied_event = SimpleNamespace(
            assessment_id=21, event_type="impact_assessment_applied", actor_id=4,
            details={
                "method_document_id": 7, "from_version": "A", "to_version": "B",
                "disposition": "no_impact", "applied_by": 4,
                "applied_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        asyncio.run(_validate_report_current_method_impacts(
            FakeDB(superseded, no_impact, [applied_event]), content,
        ))
        with self.assertRaises(HTTPException) as unapplied_error:
            asyncio.run(_validate_report_current_method_impacts(
                FakeDB(superseded, no_impact, []), content,
            ))
        self.assertEqual(unapplied_error.exception.status_code, 409)

        tampered_event = SimpleNamespace(
            assessment_id=21, event_type="impact_assessment_applied", actor_id=4,
            details={
                "method_document_id": 7, "from_version": "A", "to_version": "C",
                "disposition": "no_impact", "applied_by": 4,
                "applied_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        with self.assertRaises(HTTPException) as tampered_error:
            asyncio.run(_validate_report_current_method_impacts(
                FakeDB(superseded, no_impact, [tampered_event]), content,
            ))
        self.assertEqual(tampered_error.exception.status_code, 409)

        invalid_assessments = (
            None,
            SimpleNamespace(status="pending", proposed_disposition=None),
            SimpleNamespace(status="approved", proposed_disposition="retest_required"),
            SimpleNamespace(status="approved", proposed_disposition="revalidation_required"),
            SimpleNamespace(status="approved", proposed_disposition="withdraw_method"),
            SimpleNamespace(
                status="approved", proposed_disposition="no_impact",
                created_by=1, reviewed_by=None, reviewed_at=None, review_conclusion=None,
            ),
            SimpleNamespace(
                status="approved", proposed_disposition="no_impact",
                created_by=1, reviewed_by=1, reviewed_at=datetime.now(timezone.utc),
                review_conclusion="Same-person review must not pass.",
            ),
        )
        for assessment in invalid_assessments:
            with self.subTest(assessment=assessment):
                with self.assertRaises(HTTPException) as error:
                    asyncio.run(_validate_report_current_method_impacts(
                        FakeDB(superseded, assessment), content,
                    ))
                self.assertEqual(error.exception.status_code, 409)


def test_method_change_follow_up_actions_match_approved_disposition():
    from app.api.laboratory_opto_reports import _method_change_report_follow_up

    cases = [
        ({"assessment_status": "pending", "disposition": None, "report_status": "approved",
          "delivery_count": 1, "missing_notice_count": 1},
         "hold_customer_delivery_pending_method_impact_resolution"),
        ({"assessment_status": "approved", "disposition": "no_impact", "report_status": "approved",
          "delivery_count": 1, "missing_notice_count": 1},
         "none_required_by_method_impact"),
        ({"assessment_status": "approved", "disposition": "withdraw_method", "report_status": "approved",
          "delivery_count": 1, "missing_notice_count": 1},
         "recall_report_required_before_customer_notice"),
        ({"assessment_status": "approved", "disposition": "retest_required", "report_status": "approved",
          "delivery_count": 0, "missing_notice_count": 0},
         "retest_required_hold_report"),
        ({"assessment_status": "approved", "disposition": "revalidation_required", "report_status": "recalled",
          "delivery_count": 1, "missing_notice_count": 0},
         "method_revalidation_customer_notice_recorded_verify_closure"),
    ]
    for kwargs, expected in cases:
        assert _method_change_report_follow_up(**kwargs) == expected


def test_adverse_method_follow_up_requires_report_recall_before_customer_notice():
    from app.api.laboratory_opto_reports import _method_change_report_follow_up

    for disposition, expected in (
        ("withdraw_method", "recall_report_required_before_customer_notice"),
        ("retest_required", "recall_report_required_before_retest_and_customer_notice"),
        ("revalidation_required", "recall_report_required_before_method_revalidation_and_notice"),
    ):
        assert _method_change_report_follow_up(
            assessment_status="approved", disposition=disposition,
            report_status="approved", delivery_count=1, missing_notice_count=1,
        ) == expected
        assert _method_change_report_follow_up(
            assessment_status="approved", disposition=disposition,
            report_status="recalled", delivery_count=1, missing_notice_count=1,
        ) in {
            "customer_recall_notice_required",
            "retest_and_customer_recall_notice_required",
            "method_revalidation_and_customer_notice_review_required",
        }


def test_revised_method_report_requires_exact_approved_validation_evidence():
    from app.api.laboratory_opto_reports import _validate_method_revalidation_evidence
    from datetime import datetime, timezone

    validation = SimpleNamespace(
        id=71, validation_code="VAL-OPTO-V2", method_document_id=8,
        method_version="V2", activity_type="validation",
        product_family="Optocoupler", test_stage="reliability",
        status="approved", evidence_references=["protocol.pdf", "raw-data.csv"],
        reviewed_by=19, reviewed_at=datetime(2026, 12, 5, tzinfo=timezone.utc),
        conclusion="The revised method is validated for the intended use.",
    )
    evidence = _validate_method_revalidation_evidence(
        validation=validation, method_document_id=8, method_version="V2",
        product_family="Optocoupler", test_stage="reliability",
    )
    assert evidence["validation_id"] == 71
    assert evidence["method_version"] == "V2"
    assert evidence["evidence_references"] == ["protocol.pdf", "raw-data.csv"]

    invalid = [
        {"method_version": "V1"},
        {"method_document_id": 9},
        {"product_family": "Power IC"},
        {"test_stage": "final"},
        {"activity_type": "verification"},
        {"status": "draft"},
        {"evidence_references": []},
        {"reviewed_by": None},
        {"reviewed_at": None},
    ]
    for changes in invalid:
        candidate = SimpleNamespace(**(vars(validation) | changes))
        with unittest.TestCase().subTest(changes=changes):
            with unittest.TestCase().assertRaises(HTTPException) as error:
                _validate_method_revalidation_evidence(
                    validation=candidate, method_document_id=8, method_version="V2",
                    product_family="Optocoupler", test_stage="reliability",
                )
            assert error.exception.status_code == 409

    with unittest.TestCase().assertRaises(HTTPException) as missing:
        _validate_method_revalidation_evidence(
            validation=None, method_document_id=8, method_version="V2",
            product_family="Optocoupler", test_stage="reliability",
        )
    assert missing.exception.status_code == 409


    def test_retest_snapshot_freezes_original_failed_observation_and_retest_edge(self):
        from app.api.laboratory_opto_reports import _build_report_retest_snapshot

        original = SimpleNamespace(
            id=10, sample_id=4, product_id=8, unit_identifier="U001",
            parameter_code="CTR", specification_revision="R2", verdict="fail",
            measured_at=datetime.fromisoformat("2026-12-01T10:00:00+08:00"),
            method_document_id=15, method_version="V1", equipment_id=22,
            measured_value=35.0, unit="%", lower_limit=50.0, upper_limit=600.0,
        )
        retest = SimpleNamespace(
            id=11, sample_id=4, product_id=8, unit_identifier="U001",
            parameter_code="CTR", specification_revision="R2", verdict="pass",
            measured_at=datetime.fromisoformat("2026-12-01T11:00:00+08:00"),
        )
        link = SimpleNamespace(
            original_test_record_id=10, retest_test_record_id=11,
            reason="复测原因及实验室批准依据", initiated_by=7,
            created_at=datetime.fromisoformat("2026-12-01T10:30:00+08:00"),
        )
        snapshot = _build_report_retest_snapshot(
            retest_record=retest, original_record=original, retest_link=link,
        )
        self.assertEqual(snapshot["original_test_record_id"], 10)
        self.assertEqual(snapshot["original_verdict"], "fail")
        self.assertEqual(snapshot["original_method_version"], "V1")
        self.assertEqual(snapshot["original_measured_value"], 35.0)
        self.assertEqual(snapshot["retest_test_record_id"], 11)
        self.assertEqual(snapshot["measured_at"], "2026-12-01T11:00:00+08:00")
        self.assertIsNone(_build_report_retest_snapshot(
            retest_record=retest, original_record=None, retest_link=None,
        ))


def test_report_notice_integrity_validates_report_and_delivery_edges():
    from app.api.laboratory_opto_reports import _report_notice_integrity

    reports = [SimpleNamespace(id=1), SimpleNamespace(id=2)]
    deliveries = [
        SimpleNamespace(id=10, report_id=1),
        SimpleNamespace(id=20, report_id=2),
    ]
    notices = [
        SimpleNamespace(
            id=100, notice_type="superseded", original_report_id=1,
            original_delivery_id=10, replacement_report_id=2,
            replacement_delivery_id=20,
        ),
        SimpleNamespace(
            id=101, notice_type="recalled", original_report_id=2,
            original_delivery_id=20, replacement_report_id=None,
            replacement_delivery_id=None,
        ),
    ]
    assert _report_notice_integrity(
        notices=notices, reports=reports, deliveries=deliveries,
    ) == []


def test_report_notice_integrity_detects_duplicate_notices_for_same_delivery():
    from app.api.laboratory_opto_reports import _report_notice_integrity

    notices = [
        SimpleNamespace(
            id=101, notice_type="recalled", original_report_id=1,
            original_delivery_id=10, replacement_report_id=None,
            replacement_delivery_id=None,
        ),
        SimpleNamespace(
            id=102, notice_type="recalled", original_report_id=1,
            original_delivery_id=10, replacement_report_id=None,
            replacement_delivery_id=None,
        ),
    ]
    warnings = _report_notice_integrity(
        notices=notices,
        reports=[SimpleNamespace(id=1, status="recalled")],
        deliveries=[SimpleNamespace(id=10, report_id=1)],
    )
    duplicates = [item for item in warnings if item["code"] == "duplicate_customer_report_notice"]
    assert duplicates == [{
        "code": "duplicate_customer_report_notice",
        "notice_id": 101,
        "delivery_id": 10,
        "notice_type": "recalled",
        "notice_ids": [101, 102],
    }]


def test_report_notice_integrity_detects_unnotified_recalled_delivery():
    from app.api.laboratory_opto_reports import _report_notice_integrity

    reports = [SimpleNamespace(id=1, status="recalled")]
    deliveries = [
        SimpleNamespace(id=10, report_id=1),
        SimpleNamespace(id=11, report_id=1),
    ]
    notices = [
        SimpleNamespace(
            id=100, notice_type="recalled", original_report_id=1,
            original_delivery_id=10, replacement_report_id=None,
            replacement_delivery_id=None,
        ),
    ]
    warnings = _report_notice_integrity(
        notices=notices, reports=reports, deliveries=deliveries,
    )
    missing = [item for item in warnings if item["code"] == "missing_customer_report_notice"]
    assert missing == [{
        "code": "missing_customer_report_notice",
        "report_id": 1,
        "delivery_id": 11,
        "notice_type": "recalled",
    }]


def test_report_notice_integrity_detects_unnotified_superseded_delivery():
    from app.api.laboratory_opto_reports import _report_notice_integrity

    reports = [SimpleNamespace(id=1, status="superseded")]
    deliveries = [SimpleNamespace(id=10, report_id=1)]
    warnings = _report_notice_integrity(
        notices=[], reports=reports, deliveries=deliveries,
    )
    assert any(
        item["code"] == "missing_customer_report_notice"
        and item["delivery_id"] == 10
        and item["notice_type"] == "superseded"
        for item in warnings
    )


def test_report_notice_integrity_detects_missing_and_mismatched_references():
    from app.api.laboratory_opto_reports import _report_notice_integrity

    reports = [SimpleNamespace(id=1), SimpleNamespace(id=2)]
    deliveries = [
        SimpleNamespace(id=10, report_id=2),
        SimpleNamespace(id=20, report_id=1),
    ]
    notices = [
        SimpleNamespace(
            id=100, notice_type="superseded", original_report_id=1,
            original_delivery_id=10, replacement_report_id=99,
            replacement_delivery_id=20,
        ),
        SimpleNamespace(
            id=101, notice_type="recalled", original_report_id=1,
            original_delivery_id=404, replacement_report_id=2,
            replacement_delivery_id=20,
        ),
        SimpleNamespace(
            id=102, notice_type="superseded", original_report_id=1,
            original_delivery_id=10, replacement_report_id=2,
            replacement_delivery_id=None,
        ),
    ]
    warnings = _report_notice_integrity(
        notices=notices, reports=reports, deliveries=deliveries,
    )
    codes = {(item["notice_id"], item["code"]) for item in warnings}
    assert (100, "notice_original_delivery_report_mismatch") in codes
    assert (100, "notice_replacement_report_outside_report_series") in codes
    assert (100, "notice_replacement_delivery_report_mismatch") in codes
    assert (101, "notice_original_delivery_missing") in codes
    assert (101, "recall_notice_has_replacement_reference") in codes
    assert (102, "supersession_notice_replacement_pair_incomplete") in codes


def test_notice_follow_up_history_accepts_open_then_single_customer_response():
    from app.api.laboratory_opto_reports import _notice_follow_up_history_integrity

    notice = SimpleNamespace(id=7)
    events = [
        SimpleNamespace(
            id=1, notice_id=7, event_type="opened",
            response_due_at=datetime(2026, 12, 6, 9, tzinfo=timezone.utc),
            evidence_reference=None,
            recorded_at=datetime(2026, 12, 5, 9, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=2, notice_id=7, event_type="acknowledged",
            response_due_at=None, evidence_reference="CUSTOMER-ACK-001",
            recorded_at=datetime(2026, 12, 5, 10, tzinfo=timezone.utc),
        ),
    ]
    assert _notice_follow_up_history_integrity(
        notices=[notice], events=events,
    ) == []


def test_notice_follow_up_history_detects_broken_response_sequence():
    from app.api.laboratory_opto_reports import _notice_follow_up_history_integrity

    notice = SimpleNamespace(id=8)
    events = [
        SimpleNamespace(
            id=11, notice_id=8, event_type="disputed",
            response_due_at=None, evidence_reference="DISPUTE-001",
            recorded_at=datetime(2026, 12, 5, 10, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=12, notice_id=8, event_type="acknowledged",
            response_due_at=None, evidence_reference="ACK-002",
            recorded_at=datetime(2026, 12, 5, 11, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=13, notice_id=8, event_type="opened",
            response_due_at=datetime(2026, 12, 6, 9, tzinfo=timezone.utc),
            evidence_reference=None,
            recorded_at=datetime(2026, 12, 5, 12, tzinfo=timezone.utc),
        ),
    ]
    warnings = _notice_follow_up_history_integrity(
        notices=[notice], events=events,
    )
    codes = {item["code"] for item in warnings}
    assert "follow_up_multiple_customer_responses" in codes
    assert "follow_up_response_precedes_open" in codes
    assert "follow_up_event_after_customer_response" in codes



def test_report_notice_integrity_checks_recipient_identity_and_delivery_timing():
    from app.api.laboratory_opto_reports import _report_notice_integrity

    delivered_at = datetime(2026, 12, 5, 10, tzinfo=timezone.utc)
    notice = SimpleNamespace(
        id=201, notice_type="superseded", original_report_id=1,
        original_delivery_id=10, replacement_report_id=2,
        replacement_delivery_id=20, recipient_name="Different Contact",
        recipient_email="wrong@example.com",
        notified_at=datetime(2026, 12, 5, 9, tzinfo=timezone.utc),
    )
    deliveries = [
        SimpleNamespace(
            id=10, report_id=1, recipient_name="Quality Contact",
            recipient_email="quality@example.com", delivered_at=delivered_at,
        ),
        SimpleNamespace(
            id=20, report_id=2, recipient_name="Quality Contact",
            recipient_email="quality@example.com",
            delivered_at=datetime(2026, 12, 5, 11, tzinfo=timezone.utc),
        ),
    ]
    warnings = _report_notice_integrity(
        notices=[notice],
        reports=[SimpleNamespace(id=1), SimpleNamespace(id=2)],
        deliveries=deliveries,
    )
    codes = {item["code"] for item in warnings}
    assert "notice_original_delivery_recipient_mismatch" in codes
    assert "notice_precedes_original_delivery" in codes
    assert "notice_precedes_replacement_delivery" in codes

def test_pending_report_restriction_blocks_delivery_even_before_future_effective_date():
    import asyncio
    from sqlalchemy.dialects import postgresql
    from app.api.laboratory_opto_reports import _assert_report_not_restricted

    class CaptureDB:
        statement = None
        async def scalar(self, statement):
            self.statement = statement
            return 1

    db = CaptureDB()
    try:
        asyncio.run(_assert_report_not_restricted(db, 42))
    except HTTPException as error:
        assert error.status_code == 423
    sql = str(db.statement.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    pending_clause = "equipment_calibration_report_restrictions.status = 'pending'"
    active_clause = "equipment_calibration_report_restrictions.status = 'active'"
    assert pending_clause in sql
    assert active_clause in sql
    assert "effective_at" in sql
    assert "expires_at" in sql


def test_pending_report_use_restriction_blocks_pdf_export_and_customer_delivery():
    import asyncio
    import pytest
    from fastapi import HTTPException
    from app.api.laboratory_opto_reports import _assert_report_not_restricted

    class FakeDB:
        async def scalar(self, statement):
            return 23

    with pytest.raises(HTTPException) as raised:
        asyncio.run(_assert_report_not_restricted(FakeDB(), 42))
    assert raised.value.status_code == 423
    assert "pending or active use restriction" in raised.value.detail


def test_restricted_report_blocks_download_of_historical_delivery_pdf():
    import asyncio
    import pytest
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch
    from fastapi import HTTPException
    from app.api.laboratory_opto_reports import download_issued_delivery_pdf

    report = SimpleNamespace(id=10, report_code="OPTO-010", version=1, content={})
    delivery = SimpleNamespace(id=20, report_id=10)

    class FakeDB:
        def __init__(self):
            self.results = [report, delivery, 99]

        async def get(self, model, identity):
            return report

        async def scalar(self, statement):
            return self.results.pop(0)

    with patch(
        "app.api.laboratory_opto_reports._validate_report_calibration_quality_gate",
        new=AsyncMock(),
    ) as quality_gate, patch(
        "app.api.laboratory_opto_reports._verified_delivery_artifact",
        new=AsyncMock(),
    ) as verify_artifact:
        with pytest.raises(HTTPException) as error:
            asyncio.run(download_issued_delivery_pdf(
                report_id=10, delivery_id=20,
                actor=SimpleNamespace(id=7), db=FakeDB(),
            ))

    assert error.value.status_code == 423
    quality_gate.assert_awaited_once()
    verify_artifact.assert_not_awaited()


def test_dispute_quality_link_locks_ncr_before_capa_in_stable_id_order():
    from sqlalchemy.dialects import postgresql
    from app.api.laboratory_opto_reports import (
        _locked_dispute_nonconformity_query,
        _locked_dispute_capa_action_query,
    )

    nc_sql = str(_locked_dispute_nonconformity_query(31).compile(
        dialect=postgresql.dialect()
    )).lower()
    capa_sql = str(_locked_dispute_capa_action_query(41).compile(
        dialect=postgresql.dialect()
    )).lower()
    assert "for update" in nc_sql
    assert "order by nonconformities.id" in nc_sql
    assert "for update" in capa_sql
    assert "order by capa_actions.id" in capa_sql


class ReportQualityChecklistTests(unittest.TestCase):
    def test_final_report_checklist_flags_missing_required_package_inspection_and_links_it(self):
        from app.api.laboratory_opto_reports import _build_report_quality_checklist

        base = {
            "record_id": 301, "parameter_code": "VCE", "test_stage": "electrical",
            "verdict": "pass", "method_document_id": 8, "method_code": "WI-ELEC",
            "method_version": "A", "equipment_id": 9, "equipment_code": "EQ-009",
            "import_batch_id": None, "raw_readings": [], "data_quality_warnings": [],
        }
        checklist = _build_report_quality_checklist(
            sample={"id": 7, "code": "S-007", "model": "OPTO-X"},
            specification_revision="R2",
            observations=[base],
            technical_scope_assessment=None,
            required_test_parameters=["VCE", "PACKAGE_DIMENSION"],
        )
        by_code = {item["code"]: item for item in checklist["checks"]}
        self.assertEqual(by_code["required_test_parameter_coverage"]["status"], "warning")
        self.assertEqual(by_code["package_inspection_coverage"]["status"], "warning")
        self.assertIn("PACKAGE_DIMENSION", by_code["package_inspection_coverage"]["message"])

        package_record = {
            **base, "record_id": 302, "parameter_code": "PACKAGE_DIMENSION",
            "test_stage": "package",
        }
        complete = _build_report_quality_checklist(
            sample={"id": 7, "code": "S-007", "model": "OPTO-X"},
            specification_revision="R2",
            observations=[base, package_record],
            technical_scope_assessment=None,
            required_test_parameters=["VCE", "PACKAGE_DIMENSION"],
        )
        complete_checks = {item["code"]: item for item in complete["checks"]}
        self.assertEqual(complete_checks["required_test_parameter_coverage"]["status"], "pass")
        self.assertEqual(complete_checks["package_inspection_coverage"]["status"], "pass")
        self.assertEqual(complete_checks["package_inspection_coverage"]["source_record_ids"], [302])

    def test_quality_checklist_reports_traceability_gaps_without_changing_verdicts(self):
        from app.api.laboratory_opto_reports import _build_report_quality_checklist

        observations = [
            {
                "record_id": 101, "verdict": "fail", "method_document_id": 8,
                "method_code": "WI-CTR", "method_version": "A", "equipment_id": 9,
                "equipment_code": "EQ-009", "import_batch_id": 5,
                "source_filename": "ctr.csv", "source_file_sha256": "a" * 64,
                "source_file_row": 3, "raw_readings": [10.0, 11.0],
                "data_quality_warnings": ["summary outside raw range"],
            },
            {
                "record_id": 102, "verdict": "pass", "method_document_id": 8,
                "method_code": "WI-CTR", "method_version": "A", "equipment_id": None,
                "equipment_code": None, "import_batch_id": None, "raw_readings": [],
                "data_quality_warnings": [],
            },
        ]
        checklist = _build_report_quality_checklist(
            sample={"id": 7, "code": "S-007", "model": "OPTO-X", "lot_number": None, "serial_number": None},
            specification_revision="R2",
            observations=observations,
            technical_scope_assessment={
                "observations": [
                    {"record_id": 101, "covered": True},
                    {"record_id": 102, "covered": False},
                ],
            },
        )
        by_code = {item["code"]: item for item in checklist["checks"]}
        self.assertEqual(by_code["sample_traceability"]["status"], "pass")
        self.assertEqual(by_code["controlled_method_traceability"]["status"], "pass")
        self.assertEqual(by_code["equipment_traceability"]["status"], "warning")
        self.assertEqual(by_code["import_source_evidence"]["status"], "pass")
        self.assertEqual(by_code["raw_reading_consistency"]["status"], "warning")
        self.assertEqual(by_code["internal_technical_scope_match"]["status"], "warning")
        self.assertEqual(checklist["overall_status"], "attention_required")
        self.assertEqual([row["verdict"] for row in observations], ["fail", "pass"])

    def test_quality_checklist_rejects_malformed_import_source_provenance(self):
        from app.api.laboratory_opto_reports import _build_report_quality_checklist

        base = {
            "record_id": 201, "method_document_id": 8, "method_code": "WI-1",
            "method_version": "A", "equipment_id": 9, "equipment_code": "EQ-9",
            "import_batch_id": 5, "source_filename": "export.csv",
            "source_file_sha256": "a" * 64, "source_file_row": 2,
            "raw_readings": [], "data_quality_warnings": [],
        }
        invalid_overrides = (
            {"import_batch_id": True},
            {"import_batch_id": 0},
            {"source_filename": "   "},
            {"source_file_sha256": "a" * 63},
            {"source_file_sha256": "g" * 64},
            {"source_file_row": True},
            {"source_file_row": 1},
            {"source_file_row": "2"},
        )
        for override in invalid_overrides:
            with self.subTest(override=override):
                observation = {**base, **override}
                checklist = _build_report_quality_checklist(
                    sample={"id": 7, "code": "S-7", "model": "OPTO"},
                    specification_revision="R1",
                    observations=[observation],
                    technical_scope_assessment=None,
                )
                check = next(
                    row for row in checklist["checks"]
                    if row["code"] == "import_source_evidence"
                )
                self.assertEqual(check["status"], "warning")

        valid = _build_report_quality_checklist(
            sample={"id": 7, "code": "S-7", "model": "OPTO"},
            specification_revision="R1",
            observations=[base],
            technical_scope_assessment=None,
        )
        valid_check = next(
            row for row in valid["checks"] if row["code"] == "import_source_evidence"
        )
        self.assertEqual(valid_check["status"], "pass")

    def test_quality_checklist_marks_manual_import_evidence_not_applicable(self):
        from app.api.laboratory_opto_reports import _build_report_quality_checklist

        checklist = _build_report_quality_checklist(
            sample={"id": 1, "code": "S-1", "model": None, "lot_number": None, "serial_number": None},
            specification_revision="R1",
            observations=[{
                "record_id": 1, "method_document_id": 2, "method_code": "WI-1",
                "method_version": "B", "equipment_id": 3, "equipment_code": "EQ-3",
                "import_batch_id": None, "raw_readings": [], "data_quality_warnings": [],
            }],
            technical_scope_assessment=None,
        )
        by_code = {item["code"]: item for item in checklist["checks"]}
        self.assertEqual(by_code["sample_traceability"]["status"], "warning")
        self.assertEqual(by_code["import_source_evidence"]["status"], "not_applicable")
        self.assertEqual(by_code["raw_reading_consistency"]["status"], "not_applicable")
        self.assertEqual(checklist["overall_status"], "attention_required")



class EquipmentCalibrationAtMeasurementTests(unittest.TestCase):
    def setUp(self):
        from app.api.laboratory_opto_reports import _assess_equipment_calibration_at_measurement
        self.assess = _assess_equipment_calibration_at_measurement

    def test_uses_latest_passing_calibration_valid_at_measurement_time(self):
        result = self.assess(
            calibrations=[
                {"id": 1, "certificate_number": "CAL-OLD", "calibrated_at": "2026-01-01T00:00:00+00:00", "valid_until": "2026-06-01T00:00:00+00:00", "result": "pass", "certificate_archive": {"file_id": 21, "file_name": "CAL-OLD.pdf", "sha256": "a" * 64, "integrity_verified": True}},
                {"id": 2, "certificate_number": "CAL-NEW", "calibrated_at": "2026-06-02T00:00:00+00:00", "valid_until": "2027-06-02T00:00:00+00:00", "result": "pass", "certificate_archive": {"file_id": 22, "file_name": "CAL-NEW.pdf", "sha256": "b" * 64, "integrity_verified": True}},
            ],
            measured_at="2026-12-01T12:00:00+00:00",
        )
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["calibration_id"], 2)

    def test_report_calibration_assessment_preserves_certificate_archive_digest(self):
        result = self.assess(
            calibrations=[{
                "id": 12, "certificate_number": "CAL-ARCHIVE-12",
                "calibrated_at": "2026-11-01T00:00:00+00:00",
                "valid_until": "2027-11-01T00:00:00+00:00", "result": "pass",
                "certificate_archive": {
                    "file_id": 33, "file_name": "CAL-ARCHIVE-12.pdf",
                    "content_type": "application/pdf", "size_bytes": 4096,
                    "sha256": "b" * 64, "uploaded_at": "2026-11-02T00:00:00+00:00",
                    "integrity_verified": True,
                },
            }],
            measured_at="2026-12-01T00:00:00+00:00",
        )
        self.assertEqual(result["status"], "pass")
        self.assertEqual(result["certificate_archive"]["file_id"], 33)
        self.assertEqual(result["certificate_archive"]["sha256"], "b" * 64)

    def test_archive_metadata_without_verified_pdf_bytes_never_counts_as_calibration_pass(self):
        result = self.assess(
            calibrations=[{
                "id": 14, "certificate_number": "CAL-UNVERIFIED",
                "calibrated_at": "2026-11-01T00:00:00+00:00",
                "valid_until": "2027-11-01T00:00:00+00:00", "result": "pass",
                "certificate_archive": {
                    "file_id": 34, "file_name": "CAL-UNVERIFIED.pdf",
                    "sha256": "d" * 64, "integrity_verified": False,
                },
            }],
            measured_at="2026-12-01T00:00:00+00:00",
        )
        self.assertEqual(result["status"], "warning")
        self.assertEqual(result["reason"], "calibration_certificate_archive_missing_or_invalid")

    def test_missing_or_malformed_certificate_archive_never_counts_as_calibration_pass(self):
        base = {
            "id": 15, "certificate_number": "CAL-NO-ARCHIVE",
            "calibrated_at": "2026-11-01T00:00:00+00:00",
            "valid_until": "2027-11-01T00:00:00+00:00", "result": "pass",
        }
        for archive in (
            None,
            {},
            {"file_id": 0, "file_name": "certificate.pdf", "sha256": "c" * 64},
            {"file_id": 15, "file_name": "certificate.pdf", "sha256": "not-a-digest"},
            {"file_id": True, "file_name": "certificate.pdf", "sha256": "c" * 64},
        ):
            with self.subTest(archive=archive):
                result = self.assess(
                    calibrations=[base | {"certificate_archive": archive}],
                    measured_at="2026-12-01T00:00:00+00:00",
                )
                self.assertEqual(result["status"], "warning")
                self.assertEqual(result["reason"], "calibration_certificate_archive_missing_or_invalid")

    def test_does_not_fall_back_to_older_pass_when_latest_calibration_failed(self):
        result = self.assess(
            calibrations=[
                {"id": 1, "calibrated_at": "2026-01-01T00:00:00+00:00", "valid_until": "2027-01-01T00:00:00+00:00", "result": "pass"},
                {"id": 2, "calibrated_at": "2026-10-01T00:00:00+00:00", "valid_until": "2027-10-01T00:00:00+00:00", "result": "fail"},
            ],
            measured_at="2026-11-01T00:00:00+00:00",
        )
        self.assertEqual(result["status"], "warning")
        self.assertEqual(result["reason"], "latest_calibration_not_pass")
        self.assertEqual(result["calibration_id"], 2)

    def test_calibration_after_measurement_is_not_used(self):
        result = self.assess(
            calibrations=[
                {"id": 9, "calibrated_at": "2026-12-02T00:00:00+00:00", "valid_until": "2027-12-02T00:00:00+00:00", "result": "pass"},
            ],
            measured_at="2026-12-01T00:00:00+00:00",
        )
        self.assertEqual(result["status"], "warning")
        self.assertEqual(result["reason"], "no_calibration_before_measurement")

    def test_expired_calibration_and_missing_measurement_time_warn(self):
        expired = self.assess(
            calibrations=[
                {"id": 3, "calibrated_at": "2026-01-01T00:00:00+00:00", "valid_until": "2026-06-01T00:00:00+00:00", "result": "pass"},
            ],
            measured_at="2026-07-01T00:00:00+00:00",
        )
        missing = self.assess(calibrations=[], measured_at=None)
        self.assertEqual(expired["reason"], "calibration_expired_at_measurement")
        self.assertEqual(missing["reason"], "measurement_time_missing")





class CalibrationReportApprovalGateTests(unittest.IsolatedAsyncioTestCase):
    class FakeDB:
        def __init__(self, responses):
            self.responses = iter(responses)
        async def scalars(self, _statement):
            rows = next(self.responses)
            return SimpleNamespace(all=lambda: rows)

    async def test_pending_calibration_impact_assessment_blocks_approval(self):
        db = self.FakeDB([
            [SimpleNamespace(id=17, affected_report_ids=[42])],
        ])
        with self.assertRaises(HTTPException) as raised:
            await _validate_report_calibration_quality_gate(db, 42)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("17", raised.exception.detail)

    async def test_pending_report_restriction_blocks_approval(self):
        db = self.FakeDB([
            [],
            [SimpleNamespace(id=23, status="pending")],
        ])
        with self.assertRaises(HTTPException) as raised:
            await _validate_report_calibration_quality_gate(db, 42)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("23", raised.exception.detail)

    async def test_active_report_restriction_blocks_approval(self):
        db = self.FakeDB([
            [],
            [SimpleNamespace(id=24, status="active")],
        ])
        with self.assertRaises(HTTPException) as raised:
            await _validate_report_calibration_quality_gate(db, 42)
        self.assertEqual(raised.exception.status_code, 409)

    async def test_approval_gate_allows_report_without_unresolved_calibration_actions(self):
        db = self.FakeDB([[], []])
        await _validate_report_calibration_quality_gate(db, 42)



class CalibrationCandidateReportApprovalTests(unittest.TestCase):
    def test_boolean_candidate_ids_do_not_match_integer_report_ids(self):
        assessment = SimpleNamespace(
            id=35, status="pending", disposition=None,
            candidate_test_record_ids=[True, False],
        )
        _validate_report_calibration_candidate_scope(
            observation_record_ids={1, 0},
            assessments=[assessment],
        )

    def test_pending_assessment_blocks_report_using_candidate_measurements(self):
        assessment = SimpleNamespace(
            id=31, status="pending", disposition=None,
            candidate_test_record_ids=[101, 102],
        )
        with self.assertRaises(HTTPException) as raised:
            _validate_report_calibration_candidate_scope(
                observation_record_ids={102, 999},
                assessments=[assessment],
            )
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("102", raised.exception.detail)
        self.assertIn("31", raised.exception.detail)

    def test_reviewed_adverse_disposition_blocks_original_candidate_measurements(self):
        assessment = SimpleNamespace(
            id=32, status="reviewed", disposition="retest_required",
            candidate_test_record_ids=[201],
        )
        with self.assertRaises(HTTPException) as raised:
            _validate_report_calibration_candidate_scope(
                observation_record_ids={201},
                assessments=[assessment],
            )
        self.assertEqual(raised.exception.status_code, 409)

    def test_reviewed_no_impact_allows_report_and_unrelated_observations(self):
        no_impact = SimpleNamespace(
            id=33, status="reviewed", disposition="no_impact",
            candidate_test_record_ids=[301],
        )
        other = SimpleNamespace(
            id=34, status="pending", disposition=None,
            candidate_test_record_ids=[401],
        )
        _validate_report_calibration_candidate_scope(
            observation_record_ids={301, 999},
            assessments=[no_impact, other],
        )


class PendingRevisionUseBlockTests(unittest.IsolatedAsyncioTestCase):
    class FakeDB:
        def __init__(self, successor_id):
            self.successor_id = successor_id
        async def scalar(self, _statement):
            return self.successor_id

    async def test_pending_revision_blocks_predecessor_use(self):
        db = self.FakeDB(81)
        with self.assertRaises(HTTPException) as raised:
            await _assert_no_pending_report_revision(db, 42)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("81", raised.exception.detail)

    async def test_no_pending_revision_allows_predecessor_check(self):
        await _assert_no_pending_report_revision(self.FakeDB(None), 42)


def test_recalled_report_notice_can_open_customer_follow_up():
    import asyncio
    from datetime import datetime, timedelta, timezone
    from types import SimpleNamespace
    from unittest.mock import AsyncMock, patch
    from app.api.laboratory_opto_reports import record_report_notice_follow_up_event

    notice = SimpleNamespace(
        id=71, notice_type="recalled", recipient_name="Customer QA",
        original_report_id=22, replacement_report_id=None,
        original_delivery_id=31, replacement_delivery_id=None,
        recipient_email="qa@example.com",
    )

    class FakeScalars:
        def all(self):
            return []

    class FakeResult:
        def all(self):
            return []
        def scalars(self):
            return FakeScalars()

    class FakeDB:
        def __init__(self):
            self.added = None
        async def get(self, model, record_id, **kwargs):
            return notice if record_id == 71 else None
        async def scalars(self, statement):
            return FakeResult()
        def add(self, item):
            self.added = item
        async def flush(self):
            pass
        async def commit(self):
            pass
        async def refresh(self, item):
            pass

    db = FakeDB()
    payload = SimpleNamespace(
        event_type="opened",
        response_due_at=datetime.now(timezone.utc) + timedelta(days=2),
        evidence_reference=None,
        notes="Recall receipt confirmation requested from customer QA",
    )
    audit = AsyncMock()
    with patch("app.api.laboratory_opto_reports.write_audit", new=audit):
        result = asyncio.run(record_report_notice_follow_up_event(
            notice_id=71, payload=payload, actor=SimpleNamespace(id=9), db=db,
        ))
    assert result is db.added
    assert result.notice_id == 71
    assert result.event_type == "opened"
    details = audit.await_args.kwargs["details"]
    assert details["notes"] == payload.notes
    assert details["recorded_at"] == result.recorded_at.isoformat()


def test_customer_notice_follow_up_summary_flags_overdue_and_unopened():
    from app.api.laboratory_opto_reports import _customer_notice_follow_up_summary

    now = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
    notices = [
        SimpleNamespace(
            id=1, notice_type="recalled", recipient_name="Customer A",
            recipient_email="qa@example.com",
            original_report_id=22, replacement_report_id=None,
            original_delivery_id=31, replacement_delivery_id=None,
            channel="email", notified_at=datetime(2026, 12, 3, 8, tzinfo=timezone.utc),
            evidence_reference="RECALL-DELIVERY-31",
        ),
        SimpleNamespace(id=2, notice_type="superseded", recipient_name="Customer B"),
        SimpleNamespace(id=3, notice_type="recalled", recipient_name="Customer C"),
    ]
    events = [
        SimpleNamespace(
            id=10, notice_id=1, event_type="opened",
            recorded_at=datetime(2026, 12, 4, 8, tzinfo=timezone.utc),
            response_due_at=datetime(2026, 12, 5, 9, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=11, notice_id=3, event_type="opened",
            recorded_at=datetime(2026, 12, 5, 8, tzinfo=timezone.utc),
            response_due_at=datetime(2026, 12, 6, 9, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=12, notice_id=3, event_type="acknowledged",
            recorded_at=datetime(2026, 12, 5, 10, tzinfo=timezone.utc),
            response_due_at=None, evidence_reference="email-confirmation-123",
        ),
    ]
    summaries, warnings = _customer_notice_follow_up_summary(
        notices=notices, events=events, now=now,
    )
    assert [item["status"] for item in summaries] == ["overdue", "not_opened", "acknowledged"]
    assert summaries[0]["original_report_id"] == 22
    assert summaries[0]["original_delivery_id"] == 31
    assert summaries[0]["recipient_email"] == "qa@example.com"
    assert summaries[0]["channel"] == "email"
    assert summaries[0]["notice_evidence_reference"] == "RECALL-DELIVERY-31"
    assert summaries[0]["notified_at"] == notices[0].notified_at
    assert {item["code"] for item in warnings} == {
        "customer_notice_response_overdue",
        "customer_notice_follow_up_not_opened",
    }


class ApprovedCorrectionReportUseBlockTests(unittest.IsolatedAsyncioTestCase):
    class FakeDB:
        def __init__(self, correction_id):
            self.correction_id = correction_id
        async def scalar(self, _statement):
            return self.correction_id

    async def test_approved_correction_blocks_report_use_until_reissued(self):
        from app.api.laboratory_opto_reports import _assert_no_unapplied_approved_correction

        with self.assertRaises(HTTPException) as raised:
            await _assert_no_unapplied_approved_correction(self.FakeDB(93), 42)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("93", raised.exception.detail)

    async def test_report_use_allowed_when_no_approved_correction_is_waiting(self):
        from app.api.laboratory_opto_reports import _assert_no_unapplied_approved_correction

        await _assert_no_unapplied_approved_correction(self.FakeDB(None), 42)


def test_customer_notice_escalation_is_only_allowed_after_deadline_and_can_be_acknowledged():
    import pytest
    from app.api.laboratory_opto_reports import check_notice_follow_up_transition

    check_notice_follow_up_transition(
        current_status="overdue", event_type="escalated",
        response_due_at=None, evidence_reference="internal-escalation-2026-004",
        notes="Escalated to laboratory quality manager for customer follow-up",
    )
    with pytest.raises(HTTPException) as error:
        check_notice_follow_up_transition(
            current_status="pending", event_type="escalated",
            response_due_at=None, evidence_reference="internal-escalation-2026-004",
            notes="Escalated before the customer response deadline",
        )
    assert error.value.status_code == 409
    check_notice_follow_up_transition(
        current_status="escalated", event_type="acknowledged",
        response_due_at=None, evidence_reference="customer-email-2026-004",
        notes="Customer confirmed receipt of the recall notice",
    )


def test_customer_notice_follow_up_state_preserves_escalation_until_customer_response():
    from app.api.laboratory_opto_reports import _notice_follow_up_state

    opened = SimpleNamespace(
        id=1, event_type="opened",
        recorded_at=datetime(2026, 12, 1, 8, tzinfo=timezone.utc),
        response_due_at=datetime(2026, 12, 2, 8, tzinfo=timezone.utc),
    )
    escalated = SimpleNamespace(
        id=2, event_type="escalated",
        recorded_at=datetime(2026, 12, 3, 8, tzinfo=timezone.utc),
        response_due_at=None, evidence_reference="internal-ticket-88",
    )
    status, deadline, event = _notice_follow_up_state(
        [opened, escalated], datetime(2026, 12, 4, 8, tzinfo=timezone.utc),
    )
    assert status == "escalated"
    assert deadline is opened
    assert event is escalated


def test_customer_notice_follow_up_summary_surfaces_escalated_notices():
    from app.api.laboratory_opto_reports import _customer_notice_follow_up_summary

    notice = SimpleNamespace(id=8, notice_type="recalled", recipient_name="Customer QA")
    events = [
        SimpleNamespace(
            id=80, notice_id=8, event_type="opened",
            recorded_at=datetime(2026, 12, 1, 8, tzinfo=timezone.utc),
            response_due_at=datetime(2026, 12, 2, 8, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=81, notice_id=8, event_type="escalated",
            recorded_at=datetime(2026, 12, 3, 8, tzinfo=timezone.utc),
            response_due_at=None, evidence_reference="internal-ticket-88",
        ),
    ]
    summaries, warnings = _customer_notice_follow_up_summary(
        notices=[notice], events=events,
        now=datetime(2026, 12, 4, 8, tzinfo=timezone.utc),
    )
    assert summaries[0]["status"] == "escalated"
    assert summaries[0]["escalation_event_id"] == 81
    assert warnings[0]["code"] == "customer_notice_response_escalated"


def test_notice_follow_up_history_accepts_valid_escalation_after_deadline():
    from app.api.laboratory_opto_reports import _notice_follow_up_history_integrity

    notice = SimpleNamespace(id=901)
    events = [
        SimpleNamespace(
            id=1, notice_id=901, event_type="opened",
            response_due_at=datetime(2026, 12, 6, 9, tzinfo=timezone.utc),
            evidence_reference=None,
            recorded_at=datetime(2026, 12, 5, 9, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=2, notice_id=901, event_type="escalated",
            response_due_at=None, evidence_reference="QUALITY-TICKET-901",
            recorded_at=datetime(2026, 12, 7, 9, tzinfo=timezone.utc),
        ),
    ]
    assert _notice_follow_up_history_integrity(
        notices=[notice], events=events,
    ) == []


def test_notice_follow_up_history_flags_escalation_before_deadline_and_duplicates():
    from app.api.laboratory_opto_reports import _notice_follow_up_history_integrity

    notice = SimpleNamespace(id=902)
    events = [
        SimpleNamespace(
            id=1, notice_id=902, event_type="opened",
            response_due_at=datetime(2026, 12, 6, 9, tzinfo=timezone.utc),
            evidence_reference=None,
            recorded_at=datetime(2026, 12, 5, 9, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=2, notice_id=902, event_type="escalated",
            response_due_at=None, evidence_reference="QUALITY-TICKET-902-A",
            recorded_at=datetime(2026, 12, 5, 12, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=3, notice_id=902, event_type="escalated",
            response_due_at=None, evidence_reference="QUALITY-TICKET-902-B",
            recorded_at=datetime(2026, 12, 7, 9, tzinfo=timezone.utc),
        ),
    ]
    codes = {
        item["code"] for item in _notice_follow_up_history_integrity(
            notices=[notice], events=events,
        )
    }
    assert "follow_up_escalation_before_deadline" in codes
    assert "follow_up_multiple_escalations" in codes


def test_notice_follow_up_integrity_handles_missing_deadline_on_malformed_open_event():
    from app.api.laboratory_opto_reports import _notice_follow_up_history_integrity

    notice = SimpleNamespace(id=904)
    events = [
        SimpleNamespace(
            id=1, notice_id=904, event_type="opened",
            response_due_at=None, evidence_reference=None,
            recorded_at=datetime(2026, 12, 5, 9, tzinfo=timezone.utc),
        ),
        SimpleNamespace(
            id=2, notice_id=904, event_type="escalated",
            response_due_at=None, evidence_reference="QUALITY-TICKET-904",
            recorded_at=datetime(2026, 12, 6, 9, tzinfo=timezone.utc),
        ),
    ]
    warnings = _notice_follow_up_history_integrity(notices=[notice], events=events)
    codes = {item["code"] for item in warnings}
    assert "follow_up_event_payload_invalid" in codes
    assert "follow_up_escalation_before_deadline" not in codes


def test_notice_follow_up_payload_accepts_escalation_reference():
    from app.api.laboratory_opto_reports import ReportNoticeFollowUpEventCreate

    item = ReportNoticeFollowUpEventCreate(
        event_type="escalated", response_due_at=None,
        evidence_reference="QUALITY-TICKET-903",
        notes="Escalated to laboratory quality manager after deadline",
    )
    assert item.event_type == "escalated"
    assert item.evidence_reference == "QUALITY-TICKET-903"


def test_customer_notice_follow_up_history_route_is_registered():
    from app.api.laboratory_opto_reports import router

    route = next(
        item for item in router.routes
        if getattr(item, "path", None) == "/api/laboratory/optocoupler-tests/reports/notices/{notice_id}/follow-up-events"
    )
    assert "GET" in route.methods

def test_notice_follow_up_audit_details_capture_customer_source_and_actor():
    from app.api.laboratory_opto_reports import _notice_follow_up_event_audit_details

    recorded_at = datetime(2026, 12, 6, 8, 30, tzinfo=timezone.utc)
    due_at = datetime(2026, 12, 8, 8, 30, tzinfo=timezone.utc)
    notice = SimpleNamespace(
        id=71, notice_type="recalled", original_report_id=22,
        replacement_report_id=None, original_delivery_id=31,
        replacement_delivery_id=None, recipient_name="Customer QA",
        recipient_email="qa@example.com",
    )
    event = SimpleNamespace(
        id=72, event_type="acknowledged", recorded_by=9,
        recorded_at=recorded_at, response_due_at=due_at,
        evidence_reference="CUSTOMER-EMAIL-72",
        notes="Customer confirmed receipt of the report recall notice",
    )
    details = _notice_follow_up_event_audit_details(notice, event)
    assert details["notice_id"] == 71
    assert details["original_report_id"] == 22
    assert details["original_delivery_id"] == 31
    assert details["recipient_email"] == "qa@example.com"
    assert details["event_id"] == 72
    assert details["recorded_by"] == 9
    assert details["recorded_at"] == recorded_at.isoformat()
    assert details["response_due_at"] == due_at.isoformat()
    assert details["evidence_reference"] == "CUSTOMER-EMAIL-72"


def test_report_notice_follow_up_query_includes_recalls_and_supersessions():
    from app.api.laboratory_opto_reports import _report_notice_follow_up_statement

    statement = _report_notice_follow_up_statement([11, 12])
    sql = str(statement.compile(compile_kwargs={"literal_binds": True}))
    assert "laboratory_optocoupler_report_notices.original_report_id IN (11, 12)" in sql
    assert "laboratory_optocoupler_report_notices.notice_type IN ('superseded', 'recalled')" in sql


def test_customer_replacement_follow_up_label_handles_escalated_and_unknown_states():
    from app.api.laboratory_opto_reports import _customer_replacement_follow_up_label

    assert _customer_replacement_follow_up_label("not_opened") == "customer_response_deadline_not_set"
    assert _customer_replacement_follow_up_label("pending") == "customer_acknowledgement_pending"
    assert _customer_replacement_follow_up_label("overdue") == "customer_acknowledgement_overdue"
    assert _customer_replacement_follow_up_label("acknowledged") == "replacement_delivery_acknowledged"
    assert _customer_replacement_follow_up_label("disputed") == "customer_dispute_requires_quality_review"
    assert _customer_replacement_follow_up_label("escalated") == "customer_response_escalated"
    assert _customer_replacement_follow_up_label("unexpected") == "customer_response_status_requires_review"


def test_notice_dispute_summary_requires_every_dispute_to_be_resolved():
    from app.api.laboratory_opto_reports import _aggregate_dispute_resolution_status

    assert _aggregate_dispute_resolution_status([]) is None
    assert _aggregate_dispute_resolution_status([None, "resolved"]) == "resolved"
    assert _aggregate_dispute_resolution_status(["resolved", "quality_workflow_open"]) == "quality_workflow_open"
    assert _aggregate_dispute_resolution_status(["resolved", "quality_verification_incomplete"]) == "quality_verification_incomplete"
    assert _aggregate_dispute_resolution_status(["resolved", "resolved"]) == "resolved"


def test_recall_notice_follow_up_audit_details_include_notice_identity():
    from app.api.laboratory_opto_reports import _notice_follow_up_event_audit_details

    notice = SimpleNamespace(
        id=91, notice_type="recalled", original_report_id=22,
        replacement_report_id=None, original_delivery_id=31,
        replacement_delivery_id=None, recipient_name="Customer QA",
        recipient_email="qa@example.com",
    )
    event = SimpleNamespace(
        id=92, event_type="acknowledged", recorded_by=9,
        recorded_at=datetime(2026, 12, 6, 8, 30, tzinfo=timezone.utc),
        response_due_at=None, evidence_reference="CUSTOMER-ACK-92",
        notes="Customer confirmed receipt of the recall notice",
    )
    details = _notice_follow_up_event_audit_details(notice, event)
    assert details["notice_type"] == "recalled"
    assert details["original_report_id"] == 22
    assert details["original_delivery_id"] == 31
    assert details["event_id"] == 92


class ReportLiveSourceProvenanceTests(unittest.TestCase):
    def _report(self, observation):
        return SimpleNamespace(
            id=77, sample_id=5, product_id=9,
            content={"observations": [observation]},
        )

    def _record(self, **overrides):
        values = dict(
            id=101, sample_id=5, product_id=9, import_batch_id=None,
            source_file_row=None, measurement_time_basis="manual_entry",
            unit_identifier="U1", parameter_code="VF", test_stage="final",
            raw_readings=[1.1, 1.2], unit="V", lower_limit=1.0,
            upper_limit=1.5, test_conditions={"temperature": 25},
            equipment_id=3, method_document_id=4, method_version="2",
            specification_revision="A", source_verdict="pass",
            measured_value=1.15, verdict="pass",
        )
        values.update(overrides)
        return SimpleNamespace(**values)

    def _observation(self, **overrides):
        values = dict(
            record_id=101, import_batch_id=None, source_file_row=None,
            source_file_sha256=None, source_filename=None,
            measurement_time_basis="manual_entry",
            unit_identifier="U1", parameter_code="VF", test_stage="final",
            raw_readings=[1.1, 1.2], unit="V", lower_limit=1.0,
            upper_limit=1.5, test_conditions={"temperature": 25},
            equipment_id=3, method_document_id=4, method_version="2",
            specification_revision="A", source_verdict="pass",
            measured_value=1.15, verdict="pass",
        )
        values.update(overrides)
        return values

    def test_live_manual_record_must_match_report_snapshot(self):
        _validate_report_live_source_links(
            report=self._report(self._observation()),
            records=[self._record()], batches=[],
        )
        changed = self._record(measured_value=1.3)
        with self.assertRaises(HTTPException) as raised:
            _validate_report_live_source_links(
                report=self._report(self._observation()),
                records=[changed], batches=[],
            )
        self.assertEqual(raised.exception.status_code, 409)

    def test_missing_import_batch_blocks_report_decision(self):
        observation = self._observation(
            import_batch_id=22, source_file_row=4,
            source_file_sha256="a" * 64, source_filename="export.csv",
            measurement_time_basis="source_export",
        )
        record = self._record(
            import_batch_id=22, source_file_row=4,
            measurement_time_basis="source_export",
        )
        with self.assertRaises(HTTPException) as raised:
            _validate_report_live_source_links(
                report=self._report(observation), records=[record], batches=[],
            )
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("missing", raised.exception.detail)

    def test_live_imported_record_must_match_retained_source_row(self):
        from unittest.mock import patch

        measured_at = datetime(2026, 12, 8, 9, 30, tzinfo=timezone.utc)
        observation = self._observation(
            import_batch_id=22, source_file_row=4,
            source_file_sha256="a" * 64, source_filename="export.csv",
            measurement_time_basis="source_export",
            measured_at=measured_at.isoformat(),
        )
        record = self._record(
            import_batch_id=22, source_file_row=4,
            measurement_time_basis="source_export", measured_at=measured_at,
        )
        source_row = {
            "source_row": 4, "valid": True, "unit_identifier": "U1",
            "parameter_code": "VF", "measured_value": 1.15, "unit": "V",
            "raw_readings": [1.1, 1.2], "test_conditions": {"temperature": 25},
            "source_verdict": "pass", "measurement_time_basis": "source_export",
            "measured_at": measured_at.isoformat(),
        }
        batch = SimpleNamespace(
            id=22, status="committed", sample_id=5, product_id=9,
            sha256="a" * 64, original_filename="export.csv",
            parsed_rows=[source_row], committed_at=measured_at,
        )
        with patch("app.api.laboratory_opto_reports._verify_report_import_batch_integrity"):
            _validate_report_live_source_links(
                report=self._report(observation), records=[record], batches=[batch],
            )
            source_row["measured_value"] = 1.16
            with self.assertRaises(HTTPException) as changed_value:
                _validate_report_live_source_links(
                    report=self._report(observation), records=[record], batches=[batch],
                )
            self.assertEqual(changed_value.exception.status_code, 409)
            source_row["measured_value"] = 1.15
            source_row["measured_at"] = "2026-12-08T09:31:00+00:00"
            with self.assertRaises(HTTPException) as changed_time:
                _validate_report_live_source_links(
                    report=self._report(observation), records=[record], batches=[batch],
                )
            self.assertEqual(changed_time.exception.status_code, 409)
            source_row["measured_at"] = "2026-12-08T09:30:00"
            with self.assertRaises(HTTPException) as naive_time:
                _validate_report_live_source_links(
                    report=self._report(observation), records=[record], batches=[batch],
                )
            self.assertEqual(naive_time.exception.status_code, 409)
            source_row["measured_at"] = measured_at.isoformat()
            record.measurement_time_basis = "unexpected_basis"
            observation["measurement_time_basis"] = "unexpected_basis"
            with self.assertRaises(HTTPException) as invalid_basis:
                _validate_report_live_source_links(
                    report=self._report(observation), records=[record], batches=[batch],
                )
            self.assertEqual(invalid_basis.exception.status_code, 409)
            record.measurement_time_basis = "source_export"
            observation["measurement_time_basis"] = "source_export"
            observation["source_file_sha256"] = "b" * 64
            with self.assertRaises(HTTPException) as changed_digest:
                _validate_report_live_source_links(
                    report=self._report(observation), records=[record], batches=[batch],
                )
            self.assertEqual(changed_digest.exception.status_code, 409)
            observation["source_file_sha256"] = "a" * 64
            observation["source_filename"] = "different-export.csv"
            with self.assertRaises(HTTPException) as changed_filename:
                _validate_report_live_source_links(
                    report=self._report(observation), records=[record], batches=[batch],
                )
            self.assertEqual(changed_filename.exception.status_code, 409)

    def test_corrected_measurement_uses_retained_correction_evidence(self):
        observation = self._observation(
            correction={"correction_request_id": 12},
            measured_value=1.4, verdict="pass",
        )
        record = self._record(measured_value=1.4, verdict="pass")
        _validate_report_live_source_links(
            report=self._report(observation), records=[record], batches=[],
        )

    def test_corrected_imported_measurement_keeps_original_export_value_traceable(self):
        from unittest.mock import patch

        measured_at = datetime(2026, 12, 8, 9, 30, tzinfo=timezone.utc)
        observation = self._observation(
            import_batch_id=22, source_file_row=4,
            source_file_sha256="a" * 64, source_filename="export.csv",
            measurement_time_basis="source_export",
            measured_at=measured_at.isoformat(),
            measured_value=1.4, verdict="pass",
            correction={"correction_request_id": 12, "original_measured_value": 1.15},
        )
        record = self._record(
            import_batch_id=22, source_file_row=4,
            measurement_time_basis="source_export", measured_at=measured_at,
            measured_value=1.4, verdict="pass",
        )
        source_row = {
            "source_row": 4, "valid": True, "unit_identifier": "U1",
            "parameter_code": "VF", "measured_value": 1.15, "unit": "V",
            "raw_readings": [1.1, 1.2], "test_conditions": {"temperature": 25},
            "source_verdict": "pass", "measurement_time_basis": "source_export",
            "measured_at": measured_at.isoformat(),
        }
        batch = SimpleNamespace(
            id=22, status="committed", sample_id=5, product_id=9,
            sha256="a" * 64, original_filename="export.csv",
            parsed_rows=[source_row], committed_at=measured_at,
        )
        with patch("app.api.laboratory_opto_reports._verify_report_import_batch_integrity"):
            _validate_report_live_source_links(
                report=self._report(observation), records=[record], batches=[batch],
            )
            source_row["measured_value"] = 1.16
            with self.assertRaises(HTTPException) as raised:
                _validate_report_live_source_links(
                    report=self._report(observation), records=[record], batches=[batch],
                )
            self.assertEqual(raised.exception.status_code, 409)

    def test_report_record_set_must_match_live_record_set(self):
        with self.assertRaises(HTTPException) as raised:
            _validate_report_live_source_links(
                report=self._report(self._observation()), records=[], batches=[],
            )
        self.assertEqual(raised.exception.status_code, 409)


class ReportLiveMeasurementTimestampTests(unittest.TestCase):
    def test_live_measurement_timestamp_must_match_report_snapshot(self):
        from app.api.laboratory_opto_reports import _validate_report_live_source_links
        measured_at = datetime(2026, 12, 8, 9, 30, tzinfo=timezone.utc)
        observation = {
            "record_id": 501, "import_batch_id": None, "source_file_row": None,
            "source_file_sha256": None, "source_filename": None,
            "measurement_time_basis": "manual_entry",
            "unit_identifier": "U-501", "parameter_code": "VF",
            "test_stage": "final", "raw_readings": [], "unit": "V",
            "lower_limit": 1.0, "upper_limit": 1.5, "test_conditions": {},
            "equipment_id": 8, "method_document_id": 9, "method_version": "3",
            "specification_revision": "B", "source_verdict": "pass",
            "task_id": None, "measured_at": measured_at.isoformat(),
            "measured_value": 1.2, "verdict": "pass",
        }
        record = SimpleNamespace(
            id=501, sample_id=5, product_id=9, import_batch_id=None,
            source_file_row=None, measurement_time_basis="manual_entry",
            unit_identifier="U-501", parameter_code="VF", test_stage="final",
            raw_readings=[], unit="V", lower_limit=1.0, upper_limit=1.5,
            test_conditions={}, equipment_id=8, method_document_id=9,
            method_version="3", specification_revision="B", source_verdict="pass",
            task_id=None, measured_at=measured_at, measured_value=1.2, verdict="pass",
        )
        report = SimpleNamespace(id=78, sample_id=5, product_id=9, content={"observations": [observation]})
        _validate_report_live_source_links(report=report, records=[record], batches=[])
        record.measured_at = datetime(2026, 12, 8, 9, 31, tzinfo=timezone.utc)
        with self.assertRaises(HTTPException) as raised:
            _validate_report_live_source_links(report=report, records=[record], batches=[])
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("timestamp", raised.exception.detail)


class ReportCorrectionSnapshotLinkTests(unittest.TestCase):
    def test_corrected_observation_must_match_approved_correction_record(self):
        from app.api.laboratory_opto_reports import _validate_report_correction_snapshot_links, _seal_report_content
        correction = SimpleNamespace(
            id=12, status="approved", report_id=77, test_record_id=501,
            complaint_id=31, previous_values={"measured_value": 1.1, "verdict": "fail"},
            corrected_values={"measured_value": 1.3}, reason="Verified transcription error",
            evidence_reference="SOURCE-LOG-501", review_notes="Independently checked against source log",
            reviewed_by=9, reviewed_at=datetime(2026, 12, 8, 10, tzinfo=timezone.utc),
        )
        evidence = {
            "correction_request_id": 12, "complaint_id": 31,
            "original_measured_value": 1.1, "corrected_measured_value": 1.3,
            "reason": correction.reason, "evidence_reference": correction.evidence_reference,
            "review_notes": correction.review_notes, "approved_by": 9,
            "approved_at": correction.reviewed_at.isoformat(),
        }
        observation = {"record_id": 501, "measured_value": 1.3, "verdict": "pass",
                       "lower_limit": 1.0, "upper_limit": 1.5, "correction": evidence}
        report = SimpleNamespace(content={"predecessor_snapshot_report_id": 77,
                                           "observations": [observation]})
        predecessor_content = {"observations": [{"record_id": 501, "measured_value": 1.1, "verdict": "fail"}]}
        _seal_report_content(predecessor_content)
        predecessor = SimpleNamespace(id=77, status="approved", content=predecessor_content)
        report.content["predecessor_snapshot_sha256"] = predecessor_content["snapshot_sha256"]
        _validate_report_correction_snapshot_links(
            report=report, corrections=[correction], predecessor=predecessor,
        )

    def test_missing_or_modified_correction_evidence_blocks_report_decision(self):
        from app.api.laboratory_opto_reports import _validate_report_correction_snapshot_links
        correction = SimpleNamespace(
            id=12, status="approved", report_id=77, test_record_id=501,
            complaint_id=31, previous_values={"measured_value": 1.1, "verdict": "fail"},
            corrected_values={"measured_value": 1.3}, reason="Verified transcription error",
            evidence_reference="SOURCE-LOG-501", review_notes="Independently checked against source log",
            reviewed_by=9, reviewed_at=datetime(2026, 12, 8, 10, tzinfo=timezone.utc),
        )
        observation = {"record_id": 501, "measured_value": 1.4, "verdict": "pass",
                       "lower_limit": 1.0, "upper_limit": 1.5,
                       "correction": {"correction_request_id": 12, "complaint_id": 31}}
        report = SimpleNamespace(content={"predecessor_snapshot_report_id": 77,
                                           "observations": [observation]})
        with self.assertRaises(HTTPException) as raised:
            _validate_report_correction_snapshot_links(report=report, corrections=[correction], predecessor=SimpleNamespace(id=77, status="approved", content={"observations": [{"record_id": 501, "measured_value": 1.1, "verdict": "fail"}], "snapshot_sha256": "0" * 64}))
        self.assertEqual(raised.exception.status_code, 409)
        with self.assertRaises(HTTPException) as missing:
            _validate_report_correction_snapshot_links(report=report, corrections=[])
        self.assertEqual(missing.exception.status_code, 409)


class ReportLiveRetestProvenanceTests(unittest.TestCase):
    def _fixtures(self):
        from app.api.laboratory_opto_reports import _build_report_retest_snapshot
        original = SimpleNamespace(
            id=10, sample_id=4, product_id=8, unit_identifier="U001",
            parameter_code="CTR", specification_revision="R2", verdict="fail",
            measured_at=datetime.fromisoformat("2026-12-01T10:00:00+08:00"),
            method_document_id=15, method_version="V1", equipment_id=22,
            measured_value=35.0, unit="%", lower_limit=50.0, upper_limit=600.0,
        )
        retest = SimpleNamespace(
            id=11, sample_id=4, product_id=8, unit_identifier="U001",
            parameter_code="CTR", specification_revision="R2", verdict="pass",
            measured_at=datetime.fromisoformat("2026-12-01T11:00:00+08:00"),
        )
        link = SimpleNamespace(
            id=3, original_test_record_id=10, retest_test_record_id=11,
            reason="复测原因及实验室批准依据", initiated_by=7,
            created_at=datetime.fromisoformat("2026-12-01T10:30:00+08:00"),
        )
        snapshot = _build_report_retest_snapshot(
            retest_record=retest, original_record=original, retest_link=link,
        )
        report = SimpleNamespace(content={"observations": [
            {"record_id": 10, "retest_link": None},
            {"record_id": 11, "retest_link": snapshot},
        ]})
        return report, [original, retest], link

    def test_live_retest_edge_must_match_report_snapshot(self):
        from app.api.laboratory_opto_reports import _validate_report_retest_live_links
        report, records, link = self._fixtures()
        _validate_report_retest_live_links(report=report, records=records, retest_links=[link])

    def test_removed_retest_edge_blocks_report_decision(self):
        from app.api.laboratory_opto_reports import _validate_report_retest_live_links
        report, records, _ = self._fixtures()
        with self.assertRaises(HTTPException) as raised:
            _validate_report_retest_live_links(report=report, records=records, retest_links=[])
        self.assertEqual(raised.exception.status_code, 409)

    def test_retargeted_retest_edge_blocks_report_decision(self):
        from app.api.laboratory_opto_reports import _validate_report_retest_live_links
        report, records, link = self._fixtures()
        link.original_test_record_id = 10
        link.reason = "被篡改后的复测理由"
        with self.assertRaises(HTTPException) as raised:
            _validate_report_retest_live_links(report=report, records=records, retest_links=[link])
        self.assertEqual(raised.exception.status_code, 409)

    def test_report_request_linked_identifiers_reject_booleans(self):
        from pydantic import ValidationError
        for value in (True, False):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):
                    ReportCreate(report_code="RPT-001", sample_id=value)
        with self.assertRaises(ValidationError):
            ReportDeliveryCreate(
                channel="physical", recipient_name="Quality Contact",
                evidence_reference="DELIVERY-001", replaces_delivery_id=True,
            )
        with self.assertRaises(ValidationError):
            RevisionCreate(reason="Verified correction", correction_request_id=True)

    def test_report_notice_and_dispute_link_ids_reject_booleans(self):
        from pydantic import ValidationError
        with self.assertRaises(ValidationError):
            ReportRecallNoticeCreate(
                original_delivery_id=True, channel="email",
                evidence_reference="RECALL-001",
            )
        with self.assertRaises(ValidationError):
            ReportSupersessionNoticeCreate(
                replacement_report_id=10, original_delivery_id=20,
                replacement_delivery_id=False, channel="portal",
                evidence_reference="SUPERSEDE-001",
            )
        for field in ("complaint_id", "nonconformity_id", "capa_action_id"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    ReportDisputeQualityLinkCreate(**({
                        "complaint_id": 20,
                        "linkage_reason": "Linked customer dispute to controlled quality records",
                    } | {field: True}))


class ReportSignerSnapshotTests(unittest.TestCase):
    def test_signer_snapshot_captures_identity_roles_and_effective_permissions(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace
        from app.api.laboratory_opto_reports import _report_signer_snapshot

        actor = SimpleNamespace(
            id=42, username="reviewer", full_name="Technical Reviewer", is_active=True,
            roles=[
                SimpleNamespace(id=3, key="report_reviewer", name="报告技术审核", permissions=["reports.review", "reports.read"]),
                SimpleNamespace(id=1, key="laboratory", name="实验室", permissions=["reports.read", "laboratory.opto_tests.read"]),
            ],
        )
        captured_at = datetime(2026, 12, 14, 9, 30, tzinfo=timezone.utc)
        snapshot = _report_signer_snapshot(actor, decision="technical_review:accepted", captured_at=captured_at)

        self.assertEqual(snapshot["user_id"], 42)
        self.assertEqual(snapshot["username"], "reviewer")
        self.assertEqual(snapshot["full_name"], "Technical Reviewer")
        self.assertTrue(snapshot["is_active"])
        self.assertEqual(snapshot["decision"], "technical_review:accepted")
        self.assertEqual(snapshot["captured_at"], captured_at.isoformat())
        self.assertEqual([role["key"] for role in snapshot["roles"]], ["laboratory", "report_reviewer"])
        self.assertEqual(snapshot["effective_role_permissions"], ["laboratory.opto_tests.read", "reports.read", "reports.review"])

    def test_signer_snapshot_handles_actor_without_roles(self):
        from types import SimpleNamespace
        from app.api.laboratory_opto_reports import _report_signer_snapshot

        actor = SimpleNamespace(id=8, username="approver", full_name="Approver", is_active=True, roles=[])
        snapshot = _report_signer_snapshot(actor, decision="report_approval")
        self.assertEqual(snapshot["roles"], [])
        self.assertEqual(snapshot["effective_role_permissions"], [])

    def test_report_signer_traceability_reconciles_review_and_approval_audit_snapshots(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace
        from app.api.laboratory_opto_reports import _report_signer_traceability

        report = SimpleNamespace(id=17, created_by=20, technical_reviewed_by=21, approved_by=22)
        logs = [
            SimpleNamespace(
                entity_type="laboratory_optocoupler_report", entity_id="17",
                action="laboratory.optocoupler_report.technical_review",
                actor_user_id=21, created_at=datetime(2026, 12, 14, tzinfo=timezone.utc),
                details={"decision": "accepted", "notes": "Reviewed",
                         "signer_snapshot": {"user_id": 21, "decision": "technical_review:accepted", "is_active": True, "effective_role_permissions": ["reports.review"]}},
            ),
            SimpleNamespace(
                entity_type="laboratory_optocoupler_report", entity_id="17",
                action="laboratory.optocoupler_report.approve",
                actor_user_id=22, created_at=datetime(2026, 12, 15, tzinfo=timezone.utc),
                details={"signer_snapshot": {"user_id": 22, "decision": "report_approval", "is_active": True, "effective_role_permissions": ["reports.approve"]}},
            ),
        ]
        result = _report_signer_traceability(report, logs)
        self.assertEqual(result["integrity_status"], "consistent")
        self.assertEqual(result["warnings"], [])
        self.assertEqual(result["technical_review_events"][0]["signer_snapshot"]["user_id"], 21)
        self.assertEqual(result["approval_events"][0]["signer_snapshot"]["user_id"], 22)

    def test_report_signer_traceability_flags_missing_or_mismatched_snapshots(self):
        from types import SimpleNamespace
        from app.api.laboratory_opto_reports import _report_signer_traceability

        report = SimpleNamespace(id=18, technical_reviewed_by=31, approved_by=32)
        logs = [
            SimpleNamespace(
                entity_type="laboratory_optocoupler_report", entity_id="18",
                action="laboratory.optocoupler_report.technical_review",
                actor_user_id=31, created_at=None,
                details={"decision": "accepted", "signer_snapshot": {"user_id": 99}},
            ),
            SimpleNamespace(
                entity_type="laboratory_optocoupler_report", entity_id="18",
                action="laboratory.optocoupler_report.approve",
                actor_user_id=32, created_at=None, details={},
            ),
        ]
        result = _report_signer_traceability(report, logs)
        self.assertEqual(result["integrity_status"], "attention_required")
        self.assertEqual(
            {warning["code"] for warning in result["warnings"]},
            {"technical_reviewer_signer_snapshot_missing_or_mismatched",
             "approver_signer_snapshot_missing_or_mismatched"},
        )

    def test_report_signer_traceability_flags_missing_permissions_and_non_independent_decisions(self):
        from types import SimpleNamespace
        from app.api.laboratory_opto_reports import _report_signer_traceability

        report = SimpleNamespace(id=19, created_by=41, technical_reviewed_by=41, approved_by=41)
        logs = [
            SimpleNamespace(
                entity_type="laboratory_optocoupler_report", entity_id="19",
                action="laboratory.optocoupler_report.technical_review",
                actor_user_id=41, created_at=None,
                details={"decision": "accepted", "signer_snapshot": {
                    "user_id": 41, "decision": "technical_review:accepted",
                    "is_active": True, "effective_role_permissions": [],
                }},
            ),
            SimpleNamespace(
                entity_type="laboratory_optocoupler_report", entity_id="19",
                action="laboratory.optocoupler_report.approve",
                actor_user_id=41, created_at=None,
                details={"signer_snapshot": {
                    "user_id": 41, "decision": "report_approval",
                    "is_active": True, "effective_role_permissions": [],
                }},
            ),
        ]
        result = _report_signer_traceability(report, logs)
        codes = {warning["code"] for warning in result["warnings"]}
        self.assertIn("technical_reviewer_permission_snapshot_missing", codes)
        self.assertIn("approver_permission_snapshot_missing", codes)
        self.assertIn("report_reviewer_and_approver_not_independent", codes)
        self.assertIn("report_author_is_technical_reviewer", codes)
        self.assertIn("report_author_is_approver", codes)
        self.assertEqual(result["integrity_status"], "attention_required")


class ReportPersonnelQualificationLinkTests(unittest.TestCase):
    def test_personnel_evidence_is_joined_by_record_id_not_list_order(self):
        from app.api.laboratory_opto_reports import _validate_report_personnel_qualification_links

        first = SimpleNamespace(id=10, recorded_by=7)
        second = SimpleNamespace(id=20, recorded_by=8)
        observations = [
            {"record_id": 20, "personnel_qualification_snapshot": {"user_id": 8, "qualification": "Q2"}},
            {"record_id": 10, "personnel_qualification_snapshot": {"user_id": 7, "qualification": "Q1"}},
        ]
        audit_logs = [
            SimpleNamespace(entity_id="10", details={"personnel_qualification_snapshot": {"user_id": 7, "qualification": "Q1"}}),
            SimpleNamespace(entity_id="20", details={"personnel_qualification_snapshot": {"user_id": 8, "qualification": "Q2"}}),
        ]

        # Database records are returned in ID order, while snapshot observations
        # are intentionally reversed. Identity-based reconciliation must still pass.
        _validate_report_personnel_qualification_links(
            observations=observations, records=[first, second], audit_logs=audit_logs,
        )

    def test_personnel_evidence_rejects_missing_or_mismatched_audit_snapshot(self):
        from app.api.laboratory_opto_reports import _validate_report_personnel_qualification_links

        record = SimpleNamespace(id=10, recorded_by=7)
        observation = {"record_id": 10, "personnel_qualification_snapshot": {"user_id": 7, "qualification": "Q1"}}
        with self.assertRaises(HTTPException) as missing:
            _validate_report_personnel_qualification_links(
                observations=[observation], records=[record], audit_logs=[],
            )
        self.assertEqual(missing.exception.status_code, 409)

        mismatched = SimpleNamespace(
            entity_id="10",
            details={"personnel_qualification_snapshot": {"user_id": 99, "qualification": "Q1"}},
        )
        with self.assertRaises(HTTPException) as changed:
            _validate_report_personnel_qualification_links(
                observations=[observation], records=[record], audit_logs=[mismatched],
            )
        self.assertEqual(changed.exception.status_code, 409)

class ReportSpecificationSnapshotTests(unittest.TestCase):
    def _specification(self, **overrides):
        from datetime import datetime, timezone
        values = {
            "id": 61, "product_id": 9, "specification_revision": "R7",
            "status": "approved", "approved_by": 12,
            "approved_at": datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc),
            "acceptance_limits": {"CTR": {"lower": 50, "upper": 600}},
            "required_test_parameters": ["CTR", "VF"],
            "required_sample_quantity": 5,
            "channel_count": 2, "output_topology": "phototransistor",
            "isolation_voltage_vrms": 3750, "ctr_min_percent": 50,
            "ctr_max_percent": 600, "led_forward_current_ma": 10,
            "led_forward_voltage_max_v": 1.5, "collector_emitter_voltage_max_v": 80,
            "collector_current_max_ma": 50,
            "collector_emitter_saturation_voltage_max_v": 0.4,
            "dark_current_max_ua": 0.1, "rise_time_max_us": 10,
            "fall_time_max_us": 10, "propagation_delay_max_us": 20,
            "cmti_min_kv_per_us": 10, "isolation_resistance_min_gohm": 7,
            "input_output_capacitance_max_pf": 1,
            "led_reverse_voltage_max_v": 6,
            "collector_emitter_breakdown_min_v": 80,
            "operating_temperature_min_c": -40,
            "operating_temperature_max_c": 125,
            "creepage_distance_min_mm": 5, "clearance_distance_min_mm": 5,
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_snapshot_captures_approved_revision_and_acceptance_criteria(self):
        from app.api.laboratory_opto_reports import _build_report_specification_snapshot
        snapshot = _build_report_specification_snapshot(self._specification())
        self.assertEqual(snapshot["specification_id"], 61)
        self.assertEqual(snapshot["product_id"], 9)
        self.assertEqual(snapshot["revision"], "R7")
        self.assertEqual(snapshot["approved_by"], 12)
        self.assertEqual(snapshot["status_at_report_creation"], "approved")
        self.assertEqual(snapshot["acceptance_limits"]["CTR"]["upper"], 600)
        self.assertEqual(snapshot["required_test_parameters"], ["CTR", "VF"])
        self.assertEqual(snapshot["technical_limits"]["isolation_voltage_vrms"], 3750)

    def test_snapshot_rejects_missing_unapproved_or_undocumented_approval(self):
        from app.api.laboratory_opto_reports import _build_report_specification_snapshot
        from fastapi import HTTPException
        from datetime import datetime
        invalid = (
            None,
            self._specification(status="draft"),
            self._specification(approved_by=None),
            self._specification(approved_at=None),
            self._specification(approved_at=datetime(2026, 12, 15, 8, 0)),
        )
        for specification in invalid:
            with self.subTest(specification=specification):
                with self.assertRaises(HTTPException) as raised:
                    _build_report_specification_snapshot(specification)
                self.assertEqual(raised.exception.status_code, 409)



class ReportPdfApprovalProvenanceTests(unittest.TestCase):
    def test_pdf_approval_rows_capture_report_and_specification_approvers(self):
        from app.api.laboratory_opto_reports import _report_pdf_approval_rows
        report = SimpleNamespace(
            technical_reviewed_by=21,
            technical_reviewed_at=datetime(2026, 12, 15, 9, tzinfo=timezone.utc),
            approved_by=22,
            approved_at=datetime(2026, 12, 15, 10, tzinfo=timezone.utc),
            content={"specification": {
                "approved_by": 23,
                "approved_at": "2026-12-14T08:00:00+00:00",
                "status_at_report_creation": "approved",
            }},
        )
        rows = _report_pdf_approval_rows(report)
        self.assertEqual(rows[0][0:2], ["技术审核人", "21"])
        self.assertEqual(rows[1][0:2], ["报告批准人", "22"])
        self.assertEqual(rows[2][0:2], ["规格批准人", "23"])
        self.assertIn("2026-12-14T08:00:00", rows[2][3])

    def test_pdf_approval_rows_fail_closed_on_missing_or_naive_approval_time(self):
        from app.api.laboratory_opto_reports import _report_pdf_approval_rows
        invalid_reports = (
            SimpleNamespace(technical_reviewed_by=21, technical_reviewed_at=None,
                approved_by=22, approved_at=datetime(2026, 12, 15, 10, tzinfo=timezone.utc),
                content={}),
            SimpleNamespace(technical_reviewed_by=True,
                technical_reviewed_at=datetime(2026, 12, 15, 9, tzinfo=timezone.utc),
                approved_by=22, approved_at=datetime(2026, 12, 15, 10, tzinfo=timezone.utc),
                content={}),
            SimpleNamespace(technical_reviewed_by=21,
                technical_reviewed_at=datetime(2026, 12, 15, 9),
                approved_by=22, approved_at=datetime(2026, 12, 15, 10, tzinfo=timezone.utc),
                content={}),
        )
        for report in invalid_reports:
            with self.subTest(report=report):
                with self.assertRaises(HTTPException) as error:
                    _report_pdf_approval_rows(report)
                self.assertEqual(error.exception.status_code, 409)

    def test_pdf_approval_rows_reject_invalid_specification_approval_snapshot(self):
        from app.api.laboratory_opto_reports import _report_pdf_approval_rows
        base = {
            "technical_reviewed_by": 21,
            "technical_reviewed_at": datetime(2026, 12, 15, 9, tzinfo=timezone.utc),
            "approved_by": 22,
            "approved_at": datetime(2026, 12, 15, 10, tzinfo=timezone.utc),
        }
        invalid_specs = (
            {"approved_by": True, "approved_at": "2026-12-14T08:00:00+00:00", "status_at_report_creation": "approved"},
            {"approved_by": 23, "approved_at": "2026-12-14T08:00:00", "status_at_report_creation": "approved"},
            {"approved_by": 23, "approved_at": "2026-12-14T08:00:00+00:00", "status_at_report_creation": "draft"},
        )
        for specification in invalid_specs:
            with self.subTest(specification=specification):
                report = SimpleNamespace(**base, content={"specification": specification})
                with self.assertRaises(HTTPException) as error:
                    _report_pdf_approval_rows(report)
                self.assertEqual(error.exception.status_code, 409)


    def test_report_lineage_integrity_reports_broken_predecessor_graphs(self):
        from app.api.laboratory_opto_reports import _report_lineage_integrity

        def row(report_id, version, status, parent_id=None, code="R-001"):
            return SimpleNamespace(
                id=report_id, report_code=code, version=version, status=status,
                supersedes_report_id=parent_id,
                created_at=datetime(2026, 12, 17, tzinfo=timezone.utc),
            )

        consistent = _report_lineage_integrity([
            row(1, 1, "superseded"),
            row(2, 2, "issued", 1),
        ])
        self.assertEqual(consistent["integrity_status"], "consistent")
        self.assertEqual(consistent["warnings"], [])
        self.assertEqual(
            [item["report_id"] for item in consistent["reports"]], [1, 2]
        )

        result = _report_lineage_integrity([
            row(1, 1, "superseded"),
            row(2, 2, "issued", 1),
            row(3, 3, "issued", 1),
            row(4, 2, "issued", 99),
            row(5, 2, "issued", 1, code="R-OTHER"),
            row(6, 2, "issued", 7, code="R-THIRD"),
            row(7, 1, "issued", code="R-THIRD"),
            row(8, 1, "superseded", 9, code="R-CYCLE"),
            row(9, 2, "superseded", 8, code="R-CYCLE"),
        ])
        warning_codes = {item["code"] for item in result["warnings"]}
        self.assertEqual(result["integrity_status"], "attention_required")
        self.assertTrue({
            "missing_predecessor",
            "cross_series_predecessor",
            "non_consecutive_version",
            "predecessor_not_retired",
            "branching_replacement_lineage",
            "replacement_cycle",
        }.issubset(warning_codes))
