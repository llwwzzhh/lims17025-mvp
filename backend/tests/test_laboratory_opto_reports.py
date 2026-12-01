import unittest
from fastapi import HTTPException
from types import SimpleNamespace

from app.api.laboratory_opto_reports import build_report_pdf, check_approval, check_revision, check_technical_review, ReportDeliveryCreate


class CustomerOptocouplerReportWorkflowTests(unittest.TestCase):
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


    def test_pdf_export_requires_approved_report_and_contains_pdf_signature(self):
        draft = SimpleNamespace(status="draft")
        with self.assertRaises(HTTPException) as ctx:
            build_report_pdf(draft)
        self.assertEqual(ctx.exception.status_code, 409)

        approved = SimpleNamespace(
            status="approved", report_code="OPTO-LAB-001", version=1,
            specification_revision="A",
            content={
                "customer": {"name": "测试客户"},
                "contract": {"code": "CT-001"},
                "sample": {"code": "S-001", "model": "EL817"},
                "product": {"code": "EL817", "name": "光电耦合器"},
                "observation_count": 1, "pass_count": 1, "fail_count": 0,
                "observations": [{
                    "unit_identifier": "U001", "parameter_code": "CTR",
                    "measured_value": 125.0, "raw_readings": [124.8, 125.1, 125.0], "import_batch_id": 7, "source_filename": "CTR-2026-001.xlsx", "source_file_sha256": "a" * 64, "source_file_row": 12, "measurement_time_basis": "source_export", "source_verdict": "pass", "unit": "%",
                    "lower_limit": 100.0, "upper_limit": 200.0,
                    "verdict": "pass", "method_version": "A",
                    "equipment_code": "EQ-01",
                    "test_conditions": {"led_forward_current_ma": 10, "ambient_temperature_c": 25},
                }],
                "disclaimer": "结果仅适用于本次客户送检样品。",
            },
        )
        pdf = build_report_pdf(approved)
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 1000)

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

    def test_only_approved_report_can_be_revised(self):
        with self.assertRaises(HTTPException) as ctx:
            check_revision(status="draft", reason="Correct a clerical error")
        self.assertEqual(ctx.exception.status_code, 409)
        check_revision(status="approved", reason="Correct a clerical error")


if __name__ == "__main__":
    unittest.main()
