"""Regression tests for controlled IC test program activation evidence."""

import unittest

from app.models.semiconductor import ICTestProgram


class ICTestProgramLifecycleSchemaTests(unittest.TestCase):
    def test_program_persists_activation_actor_and_timestamp(self):
        columns = ICTestProgram.__table__.columns
        self.assertIn("activated_by", columns)
        self.assertIn("activated_at", columns)
        self.assertIsNotNone(columns["activated_by"].foreign_keys)
        self.assertTrue(
            any(
                foreign_key.target_fullname == "users.id"
                for foreign_key in columns["activated_by"].foreign_keys
            )
        )

    def test_program_revision_identity_includes_controlled_method_and_limits(self):
        columns = ICTestProgram.__table__.columns
        for name in (
            "program_code",
            "revision",
            "product_id",
            "test_stage",
            "method_document_id",
            "method_version",
            "test_conditions",
            "test_limits",
            "created_by",
            "created_at",
        ):
            with self.subTest(column=name):
                self.assertIn(name, columns)


if __name__ == "__main__":
    unittest.main()
