from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock

from fastapi import HTTPException

from app.api.quality import list_audit_logs


class AuditLogQueryTests(IsolatedAsyncioTestCase):
    async def test_audit_log_filters_and_cursor_are_combined_before_limit(self):
        db = SimpleNamespace(scalars=AsyncMock(return_value=SimpleNamespace(all=lambda: [])))
        since = datetime(2026, 1, 1, tzinfo=timezone.utc)
        until = since + timedelta(days=1)

        result = await list_audit_logs(
            None,
            db,
            entity_type="report",
            entity_id="42",
            action="report.approve",
            actor_user_id=7,
            since=since,
            until=until,
            before_id=900,
            limit=25,
        )

        self.assertEqual(result, [])
        query = db.scalars.await_args.args[0]
        compiled = str(query.compile(compile_kwargs={"literal_binds": True}))
        for expected in (
            "audit_logs.entity_type = 'report'",
            "audit_logs.entity_id = '42'",
            "audit_logs.action = 'report.approve'",
            "audit_logs.actor_user_id = 7",
            "audit_logs.created_at >=",
            "audit_logs.created_at <=",
            "audit_logs.id < 900",
            "ORDER BY audit_logs.created_at DESC, audit_logs.id DESC",
            "LIMIT 25",
        ):
            with self.subTest(expected=expected):
                self.assertIn(expected, compiled)

    async def test_audit_log_rejects_inverted_time_window(self):
        db = SimpleNamespace(scalars=AsyncMock())
        now = datetime(2026, 1, 2, tzinfo=timezone.utc)

        with self.assertRaises(HTTPException) as context:
            await list_audit_logs(None, db, since=now, until=now - timedelta(days=1))

        self.assertEqual(context.exception.status_code, 422)
        db.scalars.assert_not_awaited()
