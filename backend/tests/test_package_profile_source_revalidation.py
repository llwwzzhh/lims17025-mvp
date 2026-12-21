import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app.api.semiconductor_quality import _validate_package_profile_criteria_sources


class PackageProfileSourceRevalidationTests(unittest.IsolatedAsyncioTestCase):
    async def test_profile_sources_are_locked_in_sorted_document_id_order(self):
        profile = SimpleNamespace(inspection_items=[
            {"code": "VIS", "criteria_document_id": 18, "criteria_document_version": "A.2"},
            {"code": "DIM", "criteria_document_id": 12, "criteria_document_version": "B"},
        ])
        db = SimpleNamespace(scalar=AsyncMock(side_effect=[
            SimpleNamespace(status="active", current_version="B"),
            SimpleNamespace(status="active", current_version="A.2"),
        ]))
        await _validate_package_profile_criteria_sources(db, profile)
        queries = [call.args[0] for call in db.scalar.await_args_list]
        sql = [str(query.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True})).upper() for query in queries]
        self.assertIn("CONTROLLED_DOCUMENTS.ID = 12", sql[0])
        self.assertIn("CONTROLLED_DOCUMENTS.ID = 18", sql[1])
        self.assertTrue(all("FOR UPDATE" in statement for statement in sql))

    async def test_stale_or_missing_source_blocks_profile_use(self):
        profile = SimpleNamespace(inspection_items=[
            {"code": "VIS", "criteria_document_id": 12, "criteria_document_version": "A"},
        ])
        db = SimpleNamespace(scalar=AsyncMock(return_value=None))
        with self.assertRaises(HTTPException) as ctx:
            await _validate_package_profile_criteria_sources(db, profile)
        self.assertEqual(ctx.exception.status_code, 409)

        malformed = SimpleNamespace(inspection_items=[
            {"code": "VIS", "criteria_document_id": 12},
        ])
        with self.assertRaises(HTTPException) as ctx:
            await _validate_package_profile_criteria_sources(db, malformed)
        self.assertEqual(ctx.exception.status_code, 409)

    async def test_boolean_document_id_and_blank_version_are_rejected(self):
        for source in [
            {"code": "VIS", "criteria_document_id": True, "criteria_document_version": "A"},
            {"code": "VIS", "criteria_document_id": 12, "criteria_document_version": "   "},
        ]:
            db = SimpleNamespace(scalar=AsyncMock())
            with self.assertRaises(HTTPException) as ctx:
                await _validate_package_profile_criteria_sources(
                    db, SimpleNamespace(inspection_items=[source])
                )
            self.assertEqual(ctx.exception.status_code, 409)
            db.scalar.assert_not_awaited()

    async def test_same_document_cannot_be_referenced_at_multiple_versions(self):
        profile = SimpleNamespace(inspection_items=[
            {"code": "VIS", "criteria_document_id": 12, "criteria_document_version": "A"},
            {"code": "DIM", "criteria_document_id": 12, "criteria_document_version": "B"},
        ])
        db = SimpleNamespace(scalar=AsyncMock())
        with self.assertRaises(HTTPException) as ctx:
            await _validate_package_profile_criteria_sources(db, profile)
        self.assertEqual(ctx.exception.status_code, 409)
        db.scalar.assert_not_awaited()

    async def test_empty_profile_cannot_be_validated(self):
        with self.assertRaises(HTTPException) as ctx:
            await _validate_package_profile_criteria_sources(
                object(), SimpleNamespace(inspection_items=[])
            )
        self.assertEqual(ctx.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
