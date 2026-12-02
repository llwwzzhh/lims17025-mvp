"""Traceability gate for linking accepted structured FA conclusions to CAPA."""
import unittest
from fastapi import HTTPException

from app.api.quality import _validate_failure_analysis_capa_link
from app.schemas_quality import FailureAnalysisCapaLinkCreate


class FailureAnalysisCapaLinkTests(unittest.TestCase):
    def validate(self, **overrides):
        values = dict(
            action_nonconformity_id=10,
            analysis_nonconformity_id=10,
            action_status="approved",
            latest_analysis=True,
            review_decision="accepted",
        )
        values.update(overrides)
        return _validate_failure_analysis_capa_link(**values)

    def test_latest_accepted_analysis_can_be_linked(self):
        self.validate()

    def test_analysis_from_another_nonconformity_is_rejected(self):
        with self.assertRaises(HTTPException) as ctx:
            self.validate(analysis_nonconformity_id=11)
        self.assertEqual(ctx.exception.status_code, 422)

    def test_only_active_capa_actions_can_receive_link(self):
        for status in ("verified", "ineffective", "rejected"):
            with self.subTest(status=status), self.assertRaises(HTTPException) as ctx:
                self.validate(action_status=status)
            self.assertEqual(ctx.exception.status_code, 409)

    def test_old_analysis_cannot_be_linked_after_newer_submission(self):
        with self.assertRaises(HTTPException) as ctx:
            self.validate(latest_analysis=False)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_unreviewed_or_rejected_analysis_cannot_be_linked(self):
        for decision in (None, "rejected", "needs_more_evidence"):
            with self.subTest(decision=decision), self.assertRaises(HTTPException) as ctx:
                self.validate(review_decision=decision)
            self.assertEqual(ctx.exception.status_code, 409)

    def test_link_note_is_trimmed_and_must_be_meaningful(self):
        payload = FailureAnalysisCapaLinkCreate(source_event_id=4, note="  FA 结论支持该 CAPA 根因判断  ")
        self.assertEqual(payload.note, "FA 结论支持该 CAPA 根因判断")
        with self.assertRaises(ValueError):
            FailureAnalysisCapaLinkCreate(source_event_id=4, note="  ")


if __name__ == "__main__":
    unittest.main()
