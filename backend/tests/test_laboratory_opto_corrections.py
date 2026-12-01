import unittest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.laboratory_opto_corrections import CorrectionCreate, CorrectionReview, check_correction_review


class OptocouplerDataCorrectionTests(unittest.TestCase):
    def test_correction_requires_source_ids_finite_value_and_reason(self):
        item = CorrectionCreate(
            report_id=1, complaint_id=2, test_record_id=3,
            corrected_measured_value=128.5, reason="Transcription error confirmed from raw instrument log", evidence_reference="RAWLOG-2026-001",
        )
        self.assertEqual(item.corrected_measured_value, 128.5)
        with self.assertRaises(ValidationError):
            CorrectionCreate(
                report_id=1, complaint_id=2, test_record_id=3,
                corrected_measured_value=float("nan"), reason="Invalid numeric result", evidence_reference="RAWLOG-001",
            )
        with self.assertRaises(ValidationError):
            CorrectionCreate(
                report_id=1, complaint_id=2, test_record_id=3,
                corrected_measured_value=1.0, reason="   ", evidence_reference="RAWLOG-001",
            )

    def test_correction_review_requires_independent_reviewer(self):
        args = dict(status="pending", requested_by=10, complaint_created_by=11,
                    assigned_to=12, response_reviewed_by=13)
        for actor in (10, 11, 12, 13):
            with self.assertRaises(HTTPException) as ctx:
                check_correction_review(**args, actor_id=actor)
            self.assertEqual(ctx.exception.status_code, 403)
        check_correction_review(**args, actor_id=14)

    def test_only_pending_correction_can_be_reviewed(self):
        with self.assertRaises(HTTPException) as ctx:
            check_correction_review(status="approved", requested_by=10,
                complaint_created_by=11, assigned_to=12,
                response_reviewed_by=13, actor_id=14)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_review_decision_is_limited(self):
        self.assertEqual(CorrectionReview(decision="approved", notes="Verified original instrument log").decision, "approved")
        with self.assertRaises(ValidationError):
            CorrectionReview(decision="approve", notes="Verified")


if __name__ == "__main__":
    unittest.main()
