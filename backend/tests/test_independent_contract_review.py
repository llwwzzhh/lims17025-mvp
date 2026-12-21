import unittest
from pydantic import ValidationError

from app.schemas_core import CONTRACT_REVIEW_CHECKS, ContractReview


class IndependentLaboratoryContractReviewTests(unittest.TestCase):
    def test_contract_cannot_be_accepted_with_missing_review_checks(self):
        with self.assertRaises(ValidationError):
            ContractReview(status="accepted", checklist={key: True for key in CONTRACT_REVIEW_CHECKS[:-1]})

    def test_contract_acceptance_requires_all_checks_explicitly_true(self):
        checklist = {key: True for key in CONTRACT_REVIEW_CHECKS}
        checklist["personnel_authorized"] = False
        with self.assertRaises(ValidationError):
            ContractReview(status="accepted", checklist=checklist)

    def test_contract_can_be_rejected_with_incomplete_checklist(self):
        review = ContractReview(status="rejected", notes="Method outside current scope", checklist={"scope_defined": True})
        self.assertEqual(review.status, "rejected")

    def test_unknown_check_is_rejected(self):
        with self.assertRaises(ValidationError):
            ContractReview(status="needs_clarification", checklist={"factory_release": True})


if __name__ == "__main__":
    unittest.main()
