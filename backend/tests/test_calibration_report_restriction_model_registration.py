import unittest

from app.models import Base, EquipmentCalibrationReportRestriction


class CalibrationReportRestrictionModelRegistrationTests(unittest.TestCase):
    def test_restriction_model_is_registered_in_metadata(self):
        self.assertIs(
            Base.metadata.tables["equipment_calibration_report_restrictions"],
            EquipmentCalibrationReportRestriction.__table__,
        )


if __name__ == "__main__":
    unittest.main()
