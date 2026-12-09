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
    _guard_package_inspection_evidence_update,
)


class ICSemiconductorEvidenceAppendOnlyTests(unittest.TestCase):
    def test_package_inspection_allows_only_one_initial_nonconformity_link(self):
        from sqlalchemy.orm.attributes import set_committed_value

        item = ICPackageInspection(
            id=2, product_id=3, lot_id=4, unit_identifier="U-2",
            package_type="DIP", inspection_item="DIM-01", result="fail",
            defect_code="DIM_OUT", evidence_reference="photo-2",
            inspection_data={"measured_mm": 4.2}, method_document_id=5,
            method_version="A", equipment_id=6, inspected_by=7,
            inspected_at=__import__("datetime").datetime(2026, 12, 1, tzinfo=__import__("datetime").timezone.utc),
            disposition="pending", nonconformity_id=None, profile_id=8,
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        item.nonconformity_id = 9
        _guard_package_inspection_evidence_update(None, None, item)

        tampered = ICPackageInspection(
            id=2, product_id=3, lot_id=4, unit_identifier="U-2",
            package_type="DIP", inspection_item="DIM-01", result="fail",
            defect_code="DIM_OUT", evidence_reference="photo-2",
            inspection_data={"measured_mm": 4.2}, method_document_id=5,
            method_version="A", equipment_id=6, inspected_by=7,
            inspected_at=__import__("datetime").datetime(2026, 12, 1, tzinfo=__import__("datetime").timezone.utc),
            disposition="pending", nonconformity_id=None, profile_id=8,
        )
        for column in tampered.__table__.columns:
            set_committed_value(tampered, column.key, getattr(tampered, column.key))
        tampered.result = "pass"
        tampered.nonconformity_id = 9
        with self.assertRaisesRegex(ValueError, "only one initial nonconformity link"):
            _guard_package_inspection_evidence_update(None, None, tampered)

    def test_package_inspection_evidence_cannot_be_deleted(self):
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_semiconductor_evidence_delete(None, None, ICPackageInspection())


    def test_evidence_models_reject_orm_update_and_delete(self):
        models = (
            ICReliabilityObservation,
            ICElectricalMeasurement,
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
