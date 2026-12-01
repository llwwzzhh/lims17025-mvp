import unittest
from types import SimpleNamespace

from fastapi import HTTPException

from app.api.laboratory_reliability import (
    IMPORT_FIELDS,
    ReliabilityStudyCreate,
    ReliabilityInterruptionRequest,
    _finite_tree,
    _parse_reliability_rows,
    ReliabilityReportDecision,
    ReliabilityReportRevisionRequest,
    _build_reliability_report_pdf,
    _build_reliability_revision_content,
    ReliabilityReportDeliveryCreate,
)


class LaboratoryReliabilityPlanTests(unittest.TestCase):
    def test_schedule_must_be_sorted_unique_and_inside_duration(self):
        payload = ReliabilityStudyCreate(
            study_number="REL-2026-001", sample_id=1, product_id=1,
            sample_quantity=3, test_standard="IEC 60749", test_type="temperature_cycle",
            stress_conditions={"low_temperature_c": -40, "high_temperature_c": 125, "cycles": 500},
            planned_duration_hours=1000, planned_observation_hours=[0, 168, 500, 1000],
            specification_revision="A", equipment_id=1, method_document_id=1, method_version="1.0",
        )
        self.assertEqual(payload.planned_observation_hours, [0, 168, 500, 1000])

    def test_schedule_outside_duration_is_rejected(self):
        with self.assertRaises(ValueError):
            ReliabilityStudyCreate(
                study_number="REL-2026-002", sample_id=1, product_id=1,
                sample_quantity=3, test_standard="IEC 60749", test_type="temperature_cycle",
                stress_conditions={"cycles": 100}, planned_duration_hours=100,
                planned_observation_hours=[0, 101], specification_revision="A",
                equipment_id=1, method_document_id=1, method_version="1.0",
            )

    def test_csv_rows_keep_physical_source_line_and_parse_json_measurements(self):
        headers = ["序列号", "观察时间(h)", "判定", "测量数据", "备注"]
        rows = [
            ["U001", 0, "PASS", '{"CTR": 85.2, "VCE": 1.1}', "初始测试"],
            [],
            ["U001", 168, "FAIL", '{"CTR": 42.1}', "中间检查"],
        ]
        parsed = _parse_reliability_rows(headers, rows, {
            "unit_identifier": "序列号",
            "observation_time_hours": "观察时间(h)",
            "result": "判定",
            "measurements": "测量数据",
            "notes": "备注",
        })
        self.assertEqual([row["source_row"] for row in parsed], [2, 4])
        self.assertEqual(parsed[0]["result"], "pass")
        self.assertEqual(parsed[0]["measurements"]["CTR"], 85.2)
        self.assertEqual(parsed[1]["result"], "fail")
        self.assertEqual(parsed[1]["notes"], "中间检查")

    def test_bad_verdict_and_non_json_measurements_are_rejected_per_row(self):
        parsed = _parse_reliability_rows(
            ["unit_identifier", "observation_time_hours", "result", "measurements"],
            [["U001", 24, "UNKNOWN", "{bad json}"]],
            {},
        )
        self.assertTrue(parsed[0]["errors"])


    def test_interruption_and_resume_require_a_meaningful_reason(self):
        payload = ReliabilityInterruptionRequest(reason="设备温度控制异常，已停止试验并隔离设备")
        self.assertIn("设备温度控制异常", payload.reason)
        with self.assertRaises(ValueError):
            ReliabilityInterruptionRequest(reason="故障")


    def test_report_review_requires_a_meaningful_decision_note(self):
        payload = ReliabilityReportDecision(decision="accepted", notes="试验数据及原始文件追溯完整")
        self.assertEqual(payload.decision, "accepted")
        with self.assertRaises(ValueError):
            ReliabilityReportDecision(decision="accepted", notes=" ")

    def test_reliability_report_revision_requires_meaningful_reason(self):
        payload = ReliabilityReportRevisionRequest(reason="更正报告中的试验条件描述并补充客户确认依据")
        self.assertIn("试验条件", payload.reason)
        with self.assertRaises(ValueError):
            ReliabilityReportRevisionRequest(reason="修订")

    def test_unapproved_reliability_report_cannot_be_exported_as_formal_pdf(self):
        report = SimpleNamespace(status="draft", content={}, snapshot_sha256="")
        with self.assertRaises(HTTPException) as context:
            _build_reliability_report_pdf(report)
        self.assertEqual(context.exception.status_code, 409)

    def test_revision_snapshot_explicitly_declares_observation_data_unchanged(self):
        original = SimpleNamespace(id=10, report_code="REL-001-RPT", version=1)
        source = {"observations": [{"unit_identifier": "U001", "result": "pass"}]}
        revised = _build_reliability_revision_content(source, original, "修正报告封面中的客户联系信息并保留原始结果", __import__("datetime").datetime(2026, 12, 1, tzinfo=__import__("datetime").timezone.utc))
        self.assertEqual(revised["observations"], source["observations"])
        self.assertFalse(revised["revision"]["observation_data_changed"])
        self.assertEqual(revised["revision"]["revision_scope"], "report_metadata_only")
        self.assertNotIn("revision", source)

    def test_tampered_reliability_report_snapshot_is_rejected(self):
        report = SimpleNamespace(status="approved", content={"observations": []}, snapshot_sha256="0" * 64)
        with self.assertRaises(HTTPException) as context:
            _build_reliability_report_pdf(report)
        self.assertEqual(context.exception.status_code, 409)

    def test_reliability_report_delivery_requires_email_for_email_channel(self):
        with self.assertRaises(ValueError):
            ReliabilityReportDeliveryCreate(channel="email", recipient_name="客户质量部", evidence_reference="MAIL-001")

    def test_reliability_report_delivery_requires_supported_channel_and_evidence(self):
        with self.assertRaises(ValueError):
            ReliabilityReportDeliveryCreate(channel="wechat", recipient_name="客户质量部", evidence_reference="DEL-001")
        with self.assertRaises(ValueError):
            ReliabilityReportDeliveryCreate(channel="portal", recipient_name="客户质量部", evidence_reference=" ")

    def test_reliability_report_delivery_normalizes_channel_and_text(self):
        payload = ReliabilityReportDeliveryCreate(channel=" PORTAL ", recipient_name=" 客户质量部 ", evidence_reference=" PORTAL-ACK-001 ")
        self.assertEqual(payload.channel, "portal")
        self.assertEqual(payload.recipient_name, "客户质量部")
        self.assertEqual(payload.evidence_reference, "PORTAL-ACK-001")

    def test_measurements_reject_non_finite_values(self):
        with self.assertRaises(ValueError):
            _finite_tree({"CTR": float("nan")})


if __name__ == "__main__":
    unittest.main()
