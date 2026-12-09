"""Regression tests for controlled IC package inspection profile lifecycle."""

import unittest
from datetime import datetime, timezone

from sqlalchemy.orm.attributes import set_committed_value

from app.models.semiconductor_quality import (
    ICPackageInspectionProfile,
    _block_package_profile_delete,
    _guard_package_profile_update,
)


class ICPackageInspectionProfileGuardTests(unittest.TestCase):
    def make_profile(self, status="draft"):
        item = ICPackageInspectionProfile(
            id=12, profile_code="PKG-12", revision="A", package_type="DIP",
            inspection_items=[{"item_code": "DIM-01", "acceptance_criteria": "within drawing"}],
            change_reason="Initial controlled package profile", status=status,
            created_by=4, approved_by=5 if status in {"active", "superseded"} else None,
            approved_at=datetime(2026, 12, 2, tzinfo=timezone.utc) if status in {"active", "superseded"} else None,
            created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        return item

    def test_controlled_profile_content_is_immutable(self):
        for field, value in (
            ("profile_code", "PKG-OTHER"), ("revision", "B"),
            ("package_type", "QFN"), ("inspection_items", []),
            ("change_reason", "rewritten"), ("created_by", 99),
        ):
            with self.subTest(field=field):
                item = self.make_profile()
                setattr(item, field, value)
                with self.assertRaisesRegex(ValueError, "controlled content is immutable"):
                    _guard_package_profile_update(None, None, item)

    def test_draft_profile_requires_complete_independent_activation(self):
        item = self.make_profile()
        item.status = "active"
        item.approved_by = 5
        item.approved_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
        _guard_package_profile_update(None, None, item)

        self_owned = self.make_profile()
        self_owned.status = "active"
        self_owned.approved_by = self_owned.created_by
        self_owned.approved_at = datetime(2026, 12, 2, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "independent approver"):
            _guard_package_profile_update(None, None, self_owned)

    def test_active_profile_can_only_be_superseded_without_rewriting_approval(self):
        item = self.make_profile(status="active")
        item.status = "superseded"
        _guard_package_profile_update(None, None, item)

        tampered = self.make_profile(status="active")
        tampered.status = "superseded"
        tampered.approved_by = 8
        with self.assertRaisesRegex(ValueError, "cannot be superseded without changing its approval"):
            _guard_package_profile_update(None, None, tampered)

    def test_profile_history_cannot_be_deleted(self):
        with self.assertRaisesRegex(ValueError, "revision history cannot be deleted"):
            _block_package_profile_delete(None, None, self.make_profile())


if __name__ == "__main__":
    unittest.main()
