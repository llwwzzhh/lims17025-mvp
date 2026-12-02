import unittest

from app.models import Base, EquipmentCalibrationReportRestriction, EquipmentCalibrationReportRestrictionNotice


class CalibrationReportRestrictionModelRegistrationTests(unittest.TestCase):
    def test_restriction_model_is_registered_in_metadata(self):
        self.assertIs(
            Base.metadata.tables["equipment_calibration_report_restrictions"],
            EquipmentCalibrationReportRestriction.__table__,
        )

    def test_restriction_notice_model_is_registered_in_metadata(self):
        self.assertIs(
            Base.metadata.tables["equipment_calibration_report_restriction_notices"],
            EquipmentCalibrationReportRestrictionNotice.__table__,
        )

    def test_restriction_notice_delivery_foreign_key_targets_real_delivery_table(self):
        self.assertIn(
            "laboratory_optocoupler_report_deliveries",
            Base.metadata.tables,
        )
        foreign_keys = EquipmentCalibrationReportRestrictionNotice.__table__.c.original_delivery_id.foreign_keys
        self.assertEqual(len(foreign_keys), 1)
        self.assertEqual(
            next(iter(foreign_keys)).target_fullname,
            "laboratory_optocoupler_report_deliveries.id",
        )


if __name__ == "__main__":
    unittest.main()
