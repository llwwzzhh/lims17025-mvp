"""Safety rules for user and role administration."""
import unittest
from fastapi import HTTPException

from app.api.identity import _validate_user_admin_change


class UserAdministrationRulesTests(unittest.TestCase):
    def check(self, **overrides):
        values = dict(
            target_user_id=2, actor_user_id=1, current_is_active=True,
            next_is_active=None, current_is_admin=False,
            next_is_admin=False, active_admin_count=2,
        )
        values.update(overrides)
        return _validate_user_admin_change(**values)

    def test_non_admin_user_can_be_updated(self):
        self.check()

    def test_user_cannot_deactivate_own_account(self):
        with self.assertRaises(HTTPException) as ctx:
            self.check(target_user_id=1, next_is_active=False)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_last_active_admin_cannot_be_demoted(self):
        with self.assertRaises(HTTPException) as ctx:
            self.check(current_is_admin=True, next_is_admin=False, active_admin_count=1)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_last_active_admin_cannot_be_deactivated(self):
        with self.assertRaises(HTTPException) as ctx:
            self.check(current_is_admin=True, next_is_admin=True, next_is_active=False, active_admin_count=1)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_admin_can_be_demoted_when_another_active_admin_exists(self):
        self.check(current_is_admin=True, next_is_admin=False, active_admin_count=2)


if __name__ == "__main__":
    unittest.main()
