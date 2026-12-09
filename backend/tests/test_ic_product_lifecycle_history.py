"""Regression tests for IC product lifecycle history metadata."""

import unittest

from app.models.semiconductor import ICProduct, ICProductLifecycleEvent


class ICProductLifecycleHistoryTests(unittest.TestCase):
    def test_product_persists_lifecycle_actor_timestamp_and_reason(self):
        columns = ICProduct.__table__.columns
        for name in ("lifecycle_changed_by", "lifecycle_changed_at", "lifecycle_change_reason"):
            with self.subTest(column=name):
                self.assertIn(name, columns)

    def test_lifecycle_events_are_unique_and_attributed(self):
        columns = ICProductLifecycleEvent.__table__.columns
        for name in ("product_id", "previous_status", "new_status", "reason", "actor_user_id", "created_at"):
            with self.subTest(column=name):
                self.assertIn(name, columns)
        unique_constraints = {
            tuple(column.name for column in constraint.columns)
            for constraint in ICProductLifecycleEvent.__table__.constraints
            if constraint.__class__.__name__ == "UniqueConstraint"
        }
        self.assertIn(("product_id", "previous_status", "new_status"), unique_constraints)


if __name__ == "__main__":
    unittest.main()
