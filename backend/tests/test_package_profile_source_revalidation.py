import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException

from app.api.semiconductor_quality import _validate_package_profile_criteria_sources


class PackageProfileSourceRevalidationTests(unittest.IsolatedAsyncioTestCase):
    async def test_each_profile_item_rechecks_exact_controlled_source_version(self):
        profile = SimpleNamespace(inspection_items=[
            {"code": "VIS", "criteria_document_id": 12, "criteria_document_version": "B"},
            {"code": "DIM", "criteria_document_id": 18, "criteria_document_version": "A.2"},
        ])
        with patch("app.api.semiconductor_quality._active_method", new_callable=AsyncMock) as active:
            await _validate_package_profile_criteria_sources(object(), profile)
        self.assertEqual(active.await_args_list[0].args[1:], (12, "B"))
        self.assertEqual(active.await_args_list[1].args[1:], (18, "A.2"))

    async def test_stale_or_missing_source_blocks_profile_use(self):
        profile = SimpleNamespace(inspection_items=[
            {"code": "VIS", "criteria_document_id": 12, "criteria_document_version": "A"},
        ])
        with patch("app.api.semiconductor_quality._active_method", new_callable=AsyncMock) as active:
            active.side_effect = HTTPException(409, "stale controlled source")
            with self.assertRaises(HTTPException) as ctx:
                await _validate_package_profile_criteria_sources(object(), profile)
        self.assertEqual(ctx.exception.status_code, 409)

        malformed = SimpleNamespace(inspection_items=[
            {"code": "VIS", "criteria_document_id": 12},
        ])
        with self.assertRaises(HTTPException) as ctx:
            await _validate_package_profile_criteria_sources(object(), malformed)
        self.assertEqual(ctx.exception.status_code, 409)

    async def test_empty_profile_cannot_be_validated(self):
        with self.assertRaises(HTTPException) as ctx:
            await _validate_package_profile_criteria_sources(
                object(), SimpleNamespace(inspection_items=[])
            )
        self.assertEqual(ctx.exception.status_code, 409)


if __name__ == "__main__":
    unittest.main()
