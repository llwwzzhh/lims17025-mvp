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


if __name__ == "__main__":
    unittest.main()
