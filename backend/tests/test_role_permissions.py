"""Regression tests for default role permission coverage."""

import unittest

from app.main import DEFAULT_ROLES


class DefaultRolePermissionTests(unittest.TestCase):
    def test_quality_manager_can_reopen_complaints(self):
        roles = {key: set(permissions) for key, _name, permissions in DEFAULT_ROLES}
        self.assertIn("laboratory.complaints.reopen", roles["quality_manager"])
        self.assertIn("tasks.manage", roles["quality_manager"])
        self.assertIn("contracts.manage", roles["quality_manager"])

    def test_complaint_reopen_is_not_granted_to_technicians(self):
        roles = {key: set(permissions) for key, _name, permissions in DEFAULT_ROLES}
        self.assertNotIn("laboratory.complaints.reopen", roles["technician"])

    def test_admin_retains_wildcard_permission(self):
        roles = {key: set(permissions) for key, _name, permissions in DEFAULT_ROLES}
        self.assertEqual(roles["admin"], {"*"})
