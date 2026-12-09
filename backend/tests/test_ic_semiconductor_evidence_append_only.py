"""Regression tests for append-only IC semiconductor evidence models."""

import unittest

from app.models.semiconductor_quality import (
    ICReliabilityObservation,
    ICElectricalMeasurement,
    ICPackageInspection,
    ICFailureAnalysisEvent,
    ICFailureAnalysisEvidence,
    ICFailureAnalysisAttachment,
    _block_semiconductor_evidence_mutation,
    _block_semiconductor_evidence_delete,
)


class ICSemiconductorEvidenceAppendOnlyTests(unittest.TestCase):
    def test_evidence_models_reject_orm_update_and_delete(self):
        models = (
            ICReliabilityObservation,
            ICElectricalMeasurement,
            ICPackageInspection,
            ICFailureAnalysisEvent,
            ICFailureAnalysisEvidence,
            ICFailureAnalysisAttachment,
        )
        for model in models:
            with self.subTest(model=model.__name__, operation="update"):
                with self.assertRaisesRegex(ValueError, "append-only and cannot be updated"):
                    _block_semiconductor_evidence_mutation(None, None, model())
            with self.subTest(model=model.__name__, operation="delete"):
                with self.assertRaisesRegex(ValueError, "append-only and cannot be deleted"):
                    _block_semiconductor_evidence_delete(None, None, model())


if __name__ == "__main__":
    unittest.main()
