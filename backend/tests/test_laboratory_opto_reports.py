import unittest
from fastapi import HTTPException

from app.api.laboratory_opto_reports import check_approval, check_revision, check_technical_review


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

    def test_only_approved_report_can_be_revised(self):
        with self.assertRaises(HTTPException) as ctx:
            check_revision(status="draft", reason="Correct a clerical error")
        self.assertEqual(ctx.exception.status_code, 409)
        check_revision(status="approved", reason="Correct a clerical error")


if __name__ == "__main__":
    unittest.main()
