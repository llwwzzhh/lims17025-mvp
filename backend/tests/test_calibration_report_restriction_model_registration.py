import unittest

from app.models import Base, EquipmentCalibrationReportRestriction, EquipmentCalibrationReportRestrictionNotice, EquipmentUsageRecord
from app.api.equipment import router as equipment_router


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


    def test_equipment_usage_model_is_registered_with_task_and_equipment_foreign_keys(self):
        self.assertIs(Base.metadata.tables["equipment_usage_records"], EquipmentUsageRecord.__table__)
        self.assertEqual(
            next(iter(EquipmentUsageRecord.__table__.c.task_id.foreign_keys)).target_fullname,
            "test_tasks.id",
        )
        self.assertEqual(
            next(iter(EquipmentUsageRecord.__table__.c.equipment_id.foreign_keys)).target_fullname,
            "equipment.id",
        )

    def test_equipment_usage_history_route_is_registered(self):
        route = next(
            item for item in equipment_router.routes
            if getattr(item, "path", None) == "/api/equipment/{equipment_id}/usage"
        )
        self.assertIn("GET", route.methods)


if __name__ == "__main__":
    unittest.main()
