import unittest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.models.optocoupler import LaboratoryOptocouplerReportDisputeQualityLink, LaboratoryOptocouplerReportNotice
from app.api.laboratory_opto_reports import (
    ReportDeliveryCreate, ReportRecallNoticeCreate, ReportSupersessionNoticeCreate, ReportNoticeFollowUpEventCreate,
    check_notice_contact, check_notice_recipient, check_report_business_identity, check_replacement_delivery, check_supersession_notice, check_supersession_report_series, check_revision, check_notice_follow_up_transition, _notice_follow_up_state, _customer_dispute_quality_resolution_status, _dispute_traceability_resolution_status, check_dispute_quality_link, _require_latest_approved_report, _locked_report_series_query, _report_lineage_integrity, _delivery_lineage_integrity, _complaint_quality_link_integrity, _complaint_event_history_integrity, _complaint_event_audit_integrity, _notice_follow_up_history_integrity, _report_notice_integrity, _aggregate_dispute_resolution_status,
)


class OptocouplerReportReplacementTests(unittest.TestCase):
    def test_dispute_quality_link_database_constraints_prevent_duplicate_events_and_orphan_capa(self):
        constraints = {
            constraint.name: constraint
            for constraint in LaboratoryOptocouplerReportDisputeQualityLink.__table__.constraints
        }
        unique = constraints["uq_lab_opto_dispute_quality_event"]
        self.assertEqual(
            [column.name for column in unique.columns],
            ["follow_up_event_id"],
        )
        capa_guard = constraints["ck_lab_opto_dispute_capa_requires_nc"]
        self.assertIn(
            "capa_action_id IS NULL OR nonconformity_id IS NOT NULL",
            str(capa_guard.sqltext),
        )

    def test_report_notice_database_constraints_enforce_one_notice_per_delivery_and_valid_pair(self):
        constraints = {
            constraint.name: constraint
            for constraint in LaboratoryOptocouplerReportNotice.__table__.constraints
        }
        unique = constraints["uq_lab_opto_notice_delivery_type"]
        self.assertEqual(
            [column.name for column in unique.columns],
            ["original_delivery_id", "notice_type"],
        )
        pair_guard = constraints["ck_lab_opto_notice_replacement_pair"]
        expression = str(pair_guard.sqltext)
        self.assertIn("notice_type = 'recalled'", expression)
        self.assertIn("notice_type = 'superseded'", expression)
        self.assertIn("replacement_report_id IS NOT NULL", expression)
        self.assertIn("replacement_delivery_id IS NOT NULL", expression)

    def test_dispute_resolution_aggregate_never_hides_an_unresolved_dispute(self):
        self.assertEqual(
            _aggregate_dispute_resolution_status(["quality_link_required", "resolved"]),
            "quality_link_required",
        )
        self.assertEqual(
            _aggregate_dispute_resolution_status(["resolved", "capa_verification_incomplete"]),
            "capa_verification_incomplete",
        )
        self.assertEqual(
            _aggregate_dispute_resolution_status(["resolved", "resolved"]),
            "resolved",
        )
        self.assertIsNone(_aggregate_dispute_resolution_status([None, None]))

    def test_notice_follow_up_history_integrity_uses_recorded_timeline(self):
        from datetime import datetime, timezone, timedelta
        from types import SimpleNamespace

        base = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)
        notice = SimpleNamespace(id=71)
        # IDs deliberately disagree with the business timeline.
        events = [
            SimpleNamespace(
                id=30, notice_id=71, event_type="acknowledged",
                recorded_at=base + timedelta(hours=1),
                response_due_at=None, evidence_reference="ACK-EMAIL-71",
            ),
            SimpleNamespace(
                id=20, notice_id=71, event_type="opened",
                recorded_at=base, response_due_at=base + timedelta(days=2),
                evidence_reference=None,
            ),
            SimpleNamespace(
                id=10, notice_id=71, event_type="opened",
                recorded_at=base + timedelta(hours=2),
                response_due_at=base + timedelta(days=3), evidence_reference=None,
            ),
            SimpleNamespace(
                id=40, notice_id=71, event_type="disputed",
                recorded_at=base + timedelta(hours=3),
                response_due_at=None, evidence_reference="DISPUTE-71",
            ),
        ]

        warnings = _notice_follow_up_history_integrity(
            notices=[notice], events=events,
        )
        codes = [item["code"] for item in warnings]
        self.assertIn("follow_up_open_event_duplicate", codes)
        self.assertIn("follow_up_multiple_customer_responses", codes)
        after_response = [
            item for item in warnings
            if item["code"] == "follow_up_event_after_customer_response"
        ]
        self.assertEqual(
            [item["event_id"] for item in after_response], [10, 40],
        )


    def test_complaint_event_audit_integrity_accepts_matching_audit_record(self):
        from types import SimpleNamespace
        complaint = SimpleNamespace(id=31)
        event = SimpleNamespace(
            id=41, complaint_id=31, action="investigating",
            actor_user_id=8, from_status="received", to_status="investigating",
        )
        audit = SimpleNamespace(
            id=51, entity_type="laboratory_complaint", entity_id="31",
            action="laboratory.complaint.investigating", actor_user_id=8,
            details={"from_status": "received", "to_status": "investigating"},
        )
        self.assertEqual(_complaint_event_audit_integrity(
            complaints=[complaint], events=[event], audit_logs=[audit],
        ), [])

    def test_complaint_event_audit_integrity_detects_missing_and_mismatched_records(self):
        from types import SimpleNamespace
        complaint = SimpleNamespace(id=32)
        event = SimpleNamespace(
            id=42, complaint_id=32, action="closed",
            actor_user_id=9, from_status="investigating", to_status="closed",
        )
        missing = _complaint_event_audit_integrity(
            complaints=[complaint], events=[event], audit_logs=[],
        )
        self.assertEqual(missing[0]["code"], "complaint_event_audit_record_missing")
        audit = SimpleNamespace(
            id=52, entity_type="laboratory_complaint", entity_id="32",
            action="laboratory.complaint.closed", actor_user_id=10,
            details={"from_status": "received", "to_status": "closed"},
        )
        mismatch = _complaint_event_audit_integrity(
            complaints=[complaint], events=[event], audit_logs=[audit],
        )
        self.assertEqual(mismatch[0]["code"], "complaint_event_audit_record_mismatch")
        self.assertEqual(set(mismatch[0]["mismatched_fields"]), {"actor_user_id", "from_status"})

    def test_complaint_event_audit_integrity_matches_repeated_actions_by_details(self):
        from types import SimpleNamespace
        complaint = SimpleNamespace(id=33)
        first_event = SimpleNamespace(
            id=43, complaint_id=33, action="response_sent",
            actor_user_id=7, from_status="investigating", to_status="responded",
        )
        second_event = SimpleNamespace(
            id=44, complaint_id=33, action="response_sent",
            actor_user_id=8, from_status="responded", to_status="closed",
        )
        first_audit = SimpleNamespace(
            id=53, entity_type="laboratory_complaint", entity_id="33",
            action="laboratory.complaint.response_sent", actor_user_id=7,
            details={"from_status": "investigating", "to_status": "responded"},
        )
        second_audit = SimpleNamespace(
            id=54, entity_type="laboratory_complaint", entity_id="33",
            action="laboratory.complaint.response_sent", actor_user_id=8,
            details={"from_status": "responded", "to_status": "closed"},
        )
        warnings = _complaint_event_audit_integrity(
            complaints=[complaint], events=[second_event, first_event],
            audit_logs=[first_audit, second_audit],
        )
        self.assertEqual(warnings, [])

    def test_complaint_event_audit_integrity_pairs_mismatches_by_recorded_timeline(self):
        from datetime import datetime, timezone, timedelta
        from types import SimpleNamespace

        base = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)
        complaint = SimpleNamespace(id=37)
        # Event IDs and audit IDs intentionally run opposite to business time.
        later_event = SimpleNamespace(
            id=10, complaint_id=37, action="response_sent",
            actor_user_id=9, from_status="responded", to_status="closed",
            occurred_at=base + timedelta(hours=1),
        )
        earlier_event = SimpleNamespace(
            id=90, complaint_id=37, action="response_sent",
            actor_user_id=8, from_status="investigating", to_status="responded",
            occurred_at=base,
        )
        later_audit = SimpleNamespace(
            id=10, entity_type="laboratory_complaint", entity_id="37",
            action="laboratory.complaint.response_sent", actor_user_id=7,
            details={"from_status": "other", "to_status": "closed"},
            created_at=base + timedelta(hours=1),
        )
        earlier_audit = SimpleNamespace(
            id=90, entity_type="laboratory_complaint", entity_id="37",
            action="laboratory.complaint.response_sent", actor_user_id=6,
            details={"from_status": "other", "to_status": "responded"},
            created_at=base,
        )

        warnings = _complaint_event_audit_integrity(
            complaints=[complaint],
            events=[later_event, earlier_event],
            audit_logs=[later_audit, earlier_audit],
        )
        self.assertEqual(
            [(item["event_id"], item["audit_log_id"]) for item in warnings],
            [(90, 90), (10, 10)],
        )
        self.assertTrue(all(
            item["code"] == "complaint_event_audit_record_mismatch"
            for item in warnings
        ))

    def test_complaint_event_audit_integrity_reserves_later_exact_match(self):
        from types import SimpleNamespace
        complaint = SimpleNamespace(id=35)
        unmatched_event = SimpleNamespace(
            id=45, complaint_id=35, action="response_sent",
            actor_user_id=99, from_status="investigating", to_status="responded",
        )
        exact_event = SimpleNamespace(
            id=46, complaint_id=35, action="response_sent",
            actor_user_id=8, from_status="responded", to_status="closed",
        )
        exact_audit = SimpleNamespace(
            id=56, entity_type="laboratory_complaint", entity_id="35",
            action="laboratory.complaint.response_sent", actor_user_id=8,
            details={"from_status": "responded", "to_status": "closed"},
        )
        other_audit = SimpleNamespace(
            id=57, entity_type="laboratory_complaint", entity_id="35",
            action="laboratory.complaint.response_sent", actor_user_id=7,
            details={"from_status": "received", "to_status": "investigating"},
        )
        warnings = _complaint_event_audit_integrity(
            complaints=[complaint], events=[unmatched_event, exact_event],
            audit_logs=[other_audit, exact_audit],
        )
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["code"], "complaint_event_audit_record_mismatch")
        self.assertEqual(warnings[0]["event_id"], 45)
        self.assertEqual(warnings[0]["audit_log_id"], 57)

    def test_complaint_event_audit_integrity_checks_notes_and_complaint_code(self):
        from types import SimpleNamespace
        complaint = SimpleNamespace(id=36, complaint_code="CMP-036")
        event = SimpleNamespace(
            id=47, complaint_id=36, action="investigation_submitted",
            actor_user_id=9, from_status="assigned", to_status="investigating",
            notes="Verified failure analysis evidence",
        )
        audit = SimpleNamespace(
            id=58, entity_type="laboratory_complaint", entity_id="36",
            action="laboratory.complaint.investigation_submitted", actor_user_id=9,
            details={
                "from_status": "assigned", "to_status": "investigating",
                "notes": "Different audit note", "complaint_code": "CMP-OTHER",
            },
        )
        warnings = _complaint_event_audit_integrity(
            complaints=[complaint], events=[event], audit_logs=[audit],
        )
        self.assertEqual(warnings[0]["code"], "complaint_event_audit_record_mismatch")
        self.assertEqual(set(warnings[0]["mismatched_fields"]), {"notes", "complaint_code"})

    def test_complaint_event_audit_integrity_reports_orphan_audit_record(self):
        from types import SimpleNamespace
        complaint = SimpleNamespace(id=34)
        orphan = SimpleNamespace(
            id=55, entity_type="laboratory_complaint", entity_id="34",
            action="laboratory.complaint.reopened", actor_user_id=8,
            details={"from_status": "closed", "to_status": "received"},
        )
        warnings = _complaint_event_audit_integrity(
            complaints=[complaint], events=[], audit_logs=[orphan],
        )
        self.assertEqual(warnings, [{
            "code": "complaint_event_audit_without_event",
            "complaint_id": 34,
            "audit_log_id": 55,
            "action": "laboratory.complaint.reopened",
        }])

    def test_revision_requires_approved_predecessor_and_reason(self):
        check_revision(status="approved", reason="Corrected source measurement")
        for status in ("draft", "technically_reviewed", "superseded", "recalled"):
            with self.subTest(status=status):
                with self.assertRaises(HTTPException) as ctx:
                    check_revision(status=status, reason="Corrected source measurement")
                self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            check_revision(status="approved", reason="   ")
        self.assertEqual(ctx.exception.status_code, 422)

    def test_report_series_lock_uses_stable_version_order(self):
        statement = _locked_report_series_query("OPTO-001")
        sql = str(statement.compile(dialect=postgresql.dialect()))
        self.assertIn("ORDER BY laboratory_optocoupler_reports.version, laboratory_optocoupler_reports.id", sql)
        self.assertIn("FOR UPDATE", sql)

    def test_revision_requires_latest_approved_report_in_locked_series(self):
        predecessor = type("Report", (), {"id": 10, "status": "approved"})()
        newer = type("Report", (), {"id": 11, "status": "approved"})()
        self.assertIs(_require_latest_approved_report([predecessor, newer], 11), newer)
        with self.assertRaises(HTTPException) as ctx:
            _require_latest_approved_report([predecessor, newer], 10)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_revision_rejects_non_approved_or_missing_report(self):
        draft = type("Report", (), {"id": 12, "status": "draft"})()
        with self.assertRaises(HTTPException) as ctx:
            _require_latest_approved_report([draft], 12)
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            _require_latest_approved_report([draft], 99)
        self.assertEqual(ctx.exception.status_code, 404)

    def test_revised_report_delivery_must_link_to_predecessor_delivery(self):
        with self.assertRaises(HTTPException) as ctx:
            check_replacement_delivery(
                report_status="approved", supersedes_report_id=10, replaces_delivery_id=None,
                predecessor_delivery_report_id=None, old_recipient_name=None,
                new_recipient_name="Customer QA", old_recipient_email=None,
                new_recipient_email=None, already_replaced=False,
            )
        self.assertEqual(ctx.exception.status_code, 422)

    def test_replacement_delivery_must_match_original_recipient(self):
        args = dict(report_status="approved", supersedes_report_id=10, replaces_delivery_id=20,
                    predecessor_delivery_report_id=10, old_recipient_name="Customer QA",
                    old_recipient_email="qa@example.com", new_recipient_email="other@example.com",
                    already_replaced=False)
        with self.assertRaises(HTTPException) as ctx:
            check_replacement_delivery(**args, new_recipient_name="Customer QA")
        self.assertEqual(ctx.exception.status_code, 422)
        with self.assertRaises(HTTPException) as ctx:
            check_replacement_delivery(**{**args, "new_recipient_email":"qa@example.com"},
                                       new_recipient_name="Another Recipient")
        self.assertEqual(ctx.exception.status_code, 422)

    def test_replacement_delivery_is_one_to_one_and_only_for_approved_report(self):
        args = dict(report_status="approved", supersedes_report_id=10, replaces_delivery_id=20,
                    predecessor_delivery_report_id=10, old_recipient_name="Customer QA",
                    new_recipient_name="customer qa", old_recipient_email="QA@example.com",
                    new_recipient_email="qa@example.com", already_replaced=True)
        with self.assertRaises(HTTPException) as ctx:
            check_replacement_delivery(**args)
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            check_replacement_delivery(**{**args, "already_replaced":False, "report_status":"draft"})
        self.assertEqual(ctx.exception.status_code, 409)

    def test_initial_report_cannot_claim_to_replace_another_delivery(self):
        with self.assertRaises(HTTPException) as ctx:
            check_replacement_delivery(
                report_status="approved", supersedes_report_id=None, replaces_delivery_id=20,
                predecessor_delivery_report_id=10, old_recipient_name="Customer QA",
                new_recipient_name="Customer QA", old_recipient_email=None,
                new_recipient_email=None, already_replaced=False,
            )
        self.assertEqual(ctx.exception.status_code, 422)

    def test_supersession_notice_reports_must_share_report_series(self):
        check_supersession_report_series(
            original_report_code="OPTO-001", replacement_report_code="OPTO-001",
        )
        with self.assertRaises(HTTPException) as ctx:
            check_supersession_report_series(
                original_report_code="OPTO-001", replacement_report_code="OPTO-002",
            )
        self.assertEqual(ctx.exception.status_code, 422)

    def test_customer_notice_requires_approved_replacement_and_matching_deliveries(self):
        args = dict(original_status="superseded", replacement_status="approved",
                    original_report_id=10, replacement_predecessor_id=10,
                    original_report_code="OPTO-001", replacement_report_code="OPTO-001",
                    original_delivery_report_id=10, replacement_delivery_exists=True,
                    replacement_delivery_predecessor_id=20, original_delivery_id=20,
                    notice_exists=False)
        check_supersession_notice(**args)
        for changes, status in [
            ({"replacement_status":"draft"}, 409),
            ({"replacement_predecessor_id":9}, 422),
            ({"replacement_report_code":"OPTO-OTHER"}, 422),
            ({"original_delivery_report_id":11}, 422),
            ({"replacement_delivery_exists":False}, 409),
            ({"replacement_delivery_predecessor_id":21}, 422),
            ({"notice_exists":True}, 409),
        ]:
            with self.subTest(changes=changes):
                with self.assertRaises(HTTPException) as ctx:
                    check_supersession_notice(**{**args, **changes})
                self.assertEqual(ctx.exception.status_code, status)

    def test_customer_notice_follow_up_requires_deadline_and_preserves_terminal_evidence(self):
        from datetime import datetime, timezone, timedelta

        due = datetime.now(timezone.utc) + timedelta(days=3)
        check_notice_follow_up_transition(
            current_status="not_opened", event_type="opened",
            response_due_at=due, evidence_reference=None,
            notes="Set customer response deadline",
        )
        fixed_now = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
        for invalid_due in (
            fixed_now,
            fixed_now - timedelta(seconds=1),
        ):
            with self.subTest(invalid_due=invalid_due):
                with self.assertRaises(HTTPException) as blocked:
                    check_notice_follow_up_transition(
                        current_status="not_opened", event_type="opened",
                        response_due_at=invalid_due, evidence_reference=None,
                        notes="Set customer response deadline",
                        now=fixed_now,
                    )
                self.assertEqual(blocked.exception.status_code, 422)
        with self.assertRaises(HTTPException) as blocked:
            check_notice_follow_up_transition(
                current_status="not_opened", event_type="opened",
                response_due_at=due, evidence_reference=None,
                notes="Set customer response deadline",
                now=datetime(2026, 12, 9, 10, 0),
            )
        self.assertEqual(blocked.exception.status_code, 422)
        check_notice_follow_up_transition(
            current_status="pending", event_type="acknowledged",
            response_due_at=None, evidence_reference="ACK-EMAIL-001",
            notes="Customer confirmed receipt of replacement report",
        )
        check_notice_follow_up_transition(
            current_status="overdue", event_type="disputed",
            response_due_at=None, evidence_reference="DISPUTE-PORTAL-001",
            notes="Customer disputes the replacement report content",
        )
        for current, event, deadline, evidence in [
            ("pending", "opened", due, None),
            ("not_opened", "acknowledged", None, "ACK-001"),
            ("acknowledged", "disputed", None, "DISPUTE-001"),
            ("disputed", "acknowledged", None, "ACK-002"),
            ("pending", "acknowledged", None, None),
        ]:
            with self.subTest(current=current, event=event):
                with self.assertRaises(HTTPException):
                    check_notice_follow_up_transition(
                        current_status=current, event_type=event,
                        response_due_at=deadline, evidence_reference=evidence,
                        notes="Substantive customer response evidence",
                    )

    def test_customer_notice_follow_up_state_distinguishes_pending_overdue_and_terminal(self):
        from datetime import datetime, timezone, timedelta
        from types import SimpleNamespace

        now = datetime.now(timezone.utc)
        self.assertEqual(_notice_follow_up_state([], now)[0], "not_opened")
        pending = [SimpleNamespace(
            event_type="opened", response_due_at=now + timedelta(days=1),
        )]
        self.assertEqual(_notice_follow_up_state(pending, now)[0], "pending")
        overdue = [SimpleNamespace(
            event_type="opened", response_due_at=now - timedelta(seconds=1),
        )]
        self.assertEqual(_notice_follow_up_state(overdue, now)[0], "overdue")
        acknowledged = overdue + [SimpleNamespace(
            event_type="acknowledged", response_due_at=None,
            evidence_reference="ACK-001",
        )]
        self.assertEqual(_notice_follow_up_state(acknowledged, now)[0], "acknowledged")
        disputed = pending + [SimpleNamespace(
            event_type="disputed", response_due_at=None,
            evidence_reference="DISPUTE-001",
        )]
        self.assertEqual(_notice_follow_up_state(disputed, now)[0], "disputed")

    def test_customer_notice_follow_up_payload_requires_timezone_and_evidence(self):
        from datetime import datetime, timezone, timedelta

        valid_open = ReportNoticeFollowUpEventCreate(
            event_type="opened",
            response_due_at=datetime.now(timezone.utc) + timedelta(days=2),
            notes="Customer response deadline agreed",
        )
        self.assertEqual(valid_open.event_type, "opened")
        valid_ack = ReportNoticeFollowUpEventCreate(
            event_type="acknowledged", evidence_reference="ACK-EMAIL-2026-001",
            notes="Customer confirmed receipt of corrected report",
        )
        self.assertEqual(valid_ack.event_type, "acknowledged")
        with self.assertRaises(ValidationError):
            ReportNoticeFollowUpEventCreate(
                event_type="opened", response_due_at=datetime.now(),
                notes="Customer response deadline agreed",
            )
        with self.assertRaises(ValidationError):
            ReportNoticeFollowUpEventCreate(
                event_type="disputed", evidence_reference=" ",
                notes="Customer disputes the corrected report",
            )

    def test_supersession_notice_requires_same_customer_sample_and_product(self):
        original = {"customer": {"id": 1}, "sample": {"id": 20}, "product": {"id": 30}}
        check_report_business_identity(original_content=original, replacement_content={
            "customer": {"id": 1}, "sample": {"id": 20}, "product": {"id": 30},
        })
        cases = [
            {"customer": {"id": 2}, "sample": {"id": 20}, "product": {"id": 30}},
            {"customer": {"id": 1}, "sample": {"id": 21}, "product": {"id": 30}},
            {"customer": {"id": 1}, "sample": {"id": 20}, "product": {"id": 31}},
            {"customer": {"id": 1}, "sample": {"id": 20}},
            {"customer": {"id": 1}, "sample": {"id": 20}, "product": {"id": None}},
        ]
        for replacement in cases:
            with self.subTest(replacement=replacement):
                with self.assertRaises(HTTPException) as ctx:
                    check_report_business_identity(
                        original_content=original, replacement_content=replacement,
                    )
                self.assertEqual(ctx.exception.status_code, 422)

    def test_supersession_notice_must_target_the_same_recipient(self):
        check_notice_recipient(
            original_recipient_name="Customer QA",
            original_recipient_email="QA@example.com",
            replacement_recipient_name="customer qa",
            replacement_recipient_email="qa@example.com",
        )
        cases = [
            {"replacement_recipient_name": "Another Customer", "replacement_recipient_email": "qa@example.com"},
            {"replacement_recipient_name": "Customer QA", "replacement_recipient_email": "other@example.com"},
            {"replacement_recipient_name": "Customer QA", "replacement_recipient_email": None},
        ]
        for changes in cases:
            with self.subTest(changes=changes):
                args = dict(
                    original_recipient_name="Customer QA",
                    original_recipient_email="QA@example.com",
                    replacement_recipient_name="customer qa",
                    replacement_recipient_email="qa@example.com",
                )
                with self.assertRaises(HTTPException) as ctx:
                    check_notice_recipient(**{**args, **changes})
                self.assertEqual(ctx.exception.status_code, 422)

    def test_email_notice_requires_original_delivery_email(self):
        check_notice_contact(channel="portal", recipient_email=None)
        check_notice_contact(channel="email", recipient_email="qa@example.com")
        with self.assertRaises(HTTPException) as ctx:
            check_notice_contact(channel="email", recipient_email=None)
        self.assertEqual(ctx.exception.status_code, 422)

    def test_supersession_endpoint_rejects_recall_notice_type(self):
        base = dict(replacement_report_id=11, original_delivery_id=20,
                    replacement_delivery_id=21,
                    channel="portal", evidence_reference="NOTICE-2026-01")
        self.assertEqual(ReportSupersessionNoticeCreate(**base).notice_type, "superseded")
        with self.assertRaises(ValidationError):
            ReportSupersessionNoticeCreate(**base, notice_type="recalled")
        with self.assertRaises(ValidationError):
            ReportSupersessionNoticeCreate(**base, notice_type="deleted")

    def test_recall_and_supersession_notice_evidence_rejects_whitespace_padding(self):
        with self.assertRaises(ValidationError):
            ReportRecallNoticeCreate(
                original_delivery_id=20, channel="portal", evidence_reference="  a  ",
            )
        with self.assertRaises(ValidationError):
            ReportSupersessionNoticeCreate(
                replacement_report_id=11, original_delivery_id=20,
                replacement_delivery_id=21, channel="portal", evidence_reference="  a  ",
            )
        self.assertEqual(
            ReportRecallNoticeCreate(
                original_delivery_id=20, channel="portal", evidence_reference=" REC-001 ",
            ).evidence_reference,
            "REC-001",
        )

    def test_delivery_and_notice_payloads_require_traceable_fields(self):
        delivery = ReportDeliveryCreate(
            channel="portal", recipient_name="Customer QA",
            evidence_reference="PORTAL-ACK-2026-001", replaces_delivery_id=20,
        )
        self.assertEqual(delivery.replaces_delivery_id, 20)
        notice = ReportSupersessionNoticeCreate(
            replacement_report_id=11, original_delivery_id=20,
            replacement_delivery_id=21, channel="email", evidence_reference="EMAIL-OUT-2026-009",
        )
        self.assertEqual(notice.channel, "email")
        with self.assertRaises(ValidationError):
            ReportSupersessionNoticeCreate(
                replacement_report_id=11, original_delivery_id=20,
                replacement_delivery_id=21, channel="fax", evidence_reference="NOTICE-001",
            )


    def test_customer_dispute_quality_link_requires_matching_complaint_and_sample(self):
        args = dict(
            event_type="disputed", complaint_status="investigating", complaint_report_id=10, notice_report_id=10,
            complaint_customer_id=7, report_customer_id=7,
            complaint_sample_id=22, report_sample_id=22,
            nonconformity_sample_id=22, nonconformity_status="open", nonconformity_id=31,
            capa_nonconformity_id=31, capa_action_id=41,
        )
        check_dispute_quality_link(**args)
        invalid_cases = [
            {"event_type": "acknowledged"},
            {"complaint_status": "closed"},
            {"nonconformity_status": "closed"},
            {"complaint_report_id": 11},
            {"complaint_customer_id": 8},
            {"complaint_sample_id": 23},
            {"nonconformity_sample_id": 24},
            {"capa_nonconformity_id": 32},
            {"nonconformity_id": None, "capa_action_id": 41},
        ]
        for changes in invalid_cases:
            with self.subTest(changes=changes):
                with self.assertRaises(HTTPException):
                    check_dispute_quality_link(**{**args, **changes})

    def test_customer_dispute_can_link_complaint_from_same_report_version_series(self):
        args = dict(
            event_type="disputed", complaint_status="investigating",
            complaint_report_id=10, notice_report_id=12,
            complaint_customer_id=7, report_customer_id=7,
            complaint_sample_id=22, report_sample_id=22,
            nonconformity_sample_id=None, nonconformity_status=None,
            nonconformity_id=None, capa_nonconformity_id=None,
            capa_action_id=None,
            complaint_report_code="OPTO-2026-001",
            notice_report_code="OPTO-2026-001",
        )
        check_dispute_quality_link(**args)
        with self.assertRaises(HTTPException):
            check_dispute_quality_link(**{
                **args, "complaint_report_code": "OPTO-OTHER-002"
            })


    def test_customer_dispute_quality_link_allows_complaint_without_optional_ncr(self):
        check_dispute_quality_link(
            event_type="disputed", complaint_status="received", complaint_report_id=10, notice_report_id=10,
            complaint_customer_id=7, report_customer_id=7,
            complaint_sample_id=None, report_sample_id=22,
            nonconformity_sample_id=None, nonconformity_status=None, nonconformity_id=None,
            capa_nonconformity_id=None, capa_action_id=None,
        )




    def test_customer_dispute_resolution_requires_closed_complaint_and_effective_ncr_capa(self):
        link = type("Link", (), {"nonconformity_id": 31, "capa_action_id": 41})()
        complaint = type("Complaint", (), {"status": "investigating"})()
        nc = type("NC", (), {
            "id": 31, "status": "closed", "effectiveness_outcome": "passed",
            "effectiveness_check": "Repeat measurements passed",
            "effectiveness_evidence_reference": "EV-NC",
            "effectiveness_verified_by": 8, "effectiveness_verified_at": object(),
            "created_by": 3, "owner_id": 4,
        })()
        capa = type("CAPA", (), {
            "nonconformity_id": 31, "status": "verified",
            "verification_outcome": "effective", "verification_evidence": "EV-CAPA",
            "verification_notes": "Independent review passed",
            "verified_by": 9, "verified_at": object(),
            "proposed_by": 3, "owner_id": 4, "implemented_by": 5,
        })()
        args = dict(event_type="disputed", link=link, complaint=complaint,
                    nonconformity=nc, capa=capa)
        self.assertEqual(_customer_dispute_quality_resolution_status(**args), "quality_workflow_open")
        complaint.status = "closed"
        self.assertEqual(_customer_dispute_quality_resolution_status(**args), "resolved")
        capa.verification_outcome = "ineffective"
        self.assertEqual(_customer_dispute_quality_resolution_status(**args), "capa_verification_incomplete")
        self.assertEqual(_customer_dispute_quality_resolution_status(
            event_type="disputed", link=None, complaint=None, nonconformity=None, capa=None
        ), "quality_link_required")


    def test_report_lineage_traceability_detects_branch_and_missing_predecessor(self):
        from types import SimpleNamespace
        rows = [
            SimpleNamespace(id=1, report_code="OPTO-1", version=1, status="superseded",
                             supersedes_report_id=None, created_at=None),
            SimpleNamespace(id=2, report_code="OPTO-1", version=2, status="approved",
                             supersedes_report_id=1, created_at=None),
            SimpleNamespace(id=3, report_code="OPTO-1", version=3, status="draft",
                             supersedes_report_id=1, created_at=None),
            SimpleNamespace(id=4, report_code="OPTO-1", version=4, status="draft",
                             supersedes_report_id=99, created_at=None),
        ]
        result = _report_lineage_integrity(rows)
        self.assertEqual(result["integrity_status"], "attention_required")
        codes = {item["code"] for item in result["warnings"]}
        self.assertIn("branching_replacement_lineage", codes)
        self.assertIn("missing_predecessor", codes)

    def test_report_lineage_rejects_version_gaps_and_active_predecessors(self):
        from types import SimpleNamespace
        rows = [
            SimpleNamespace(id=20, report_code="OPTO-GAP", version=1, status="approved",
                            supersedes_report_id=None, created_at=None),
            SimpleNamespace(id=22, report_code="OPTO-GAP", version=3, status="approved",
                            supersedes_report_id=20, created_at=None),
        ]
        result = _report_lineage_integrity(rows)
        codes = {item["code"] for item in result["warnings"]}
        self.assertEqual(result["integrity_status"], "attention_required")
        self.assertIn("non_consecutive_version", codes)
        self.assertIn("predecessor_not_retired", codes)

    def test_report_lineage_traceability_accepts_linear_replacement_chain(self):
        from types import SimpleNamespace
        rows = [
            SimpleNamespace(id=10, report_code="OPTO-2", version=1, status="superseded",
                             supersedes_report_id=None, created_at=None),
            SimpleNamespace(id=11, report_code="OPTO-2", version=2, status="superseded",
                             supersedes_report_id=10, created_at=None),
            SimpleNamespace(id=12, report_code="OPTO-2", version=3, status="approved",
                             supersedes_report_id=11, created_at=None),
        ]
        result = _report_lineage_integrity(rows)
        self.assertEqual(result["integrity_status"], "consistent")
        self.assertEqual([row["report_id"] for row in result["reports"]], [10, 11, 12])
        self.assertEqual(result["warnings"], [])


    def test_reopened_complaint_keeps_customer_dispute_unresolved(self):
        from types import SimpleNamespace
        from app.api.laboratory_opto_reports import _customer_dispute_quality_resolution_status
        link = SimpleNamespace(id=1)
        reopened = SimpleNamespace(status="received")
        result = _customer_dispute_quality_resolution_status(
            event_type="disputed", link=link, complaint=reopened,
            nonconformity=None, capa=None,
        )
        self.assertEqual(result, "quality_workflow_open")


    def test_dispute_ncr_link_must_exist_in_complaint_quality_history(self):
        from types import SimpleNamespace
        dispute_links = [
            SimpleNamespace(id=1, complaint_id=10, nonconformity_id=20),
            SimpleNamespace(id=2, complaint_id=10, nonconformity_id=None),
            SimpleNamespace(id=3, complaint_id=11, nonconformity_id=21),
        ]
        warnings = _complaint_quality_link_integrity(
            dispute_links=dispute_links,
            complaint_nonconformity_pairs={(10, 20)},
        )
        self.assertEqual(len(warnings), 1)
        self.assertEqual(warnings[0]["code"], "complaint_nonconformity_link_missing")
        self.assertEqual(warnings[0]["quality_link_id"], 3)


    def test_supersession_notice_integrity_requires_exact_replaced_delivery(self):
        from types import SimpleNamespace
        original = SimpleNamespace(id=1, report_code="OPTO-DELIVERY")
        replacement = SimpleNamespace(id=2, report_code="OPTO-DELIVERY", supersedes_report_id=1)
        original_delivery = SimpleNamespace(id=11, report_id=1, recipient_name="Customer",
                                             recipient_email="a@example.com", delivered_at=None)
        replacement_delivery = SimpleNamespace(
            id=12, report_id=2, replaces_delivery_id=99, delivered_at=None,
        )
        notice = SimpleNamespace(
            id=22, original_report_id=1, original_delivery_id=11,
            replacement_report_id=2, replacement_delivery_id=12,
            notice_type="superseded", recipient_name="Customer",
            recipient_email="a@example.com", notified_at=None,
        )
        warnings = _report_notice_integrity(
            notices=[notice], reports=[original, replacement],
            deliveries=[original_delivery, replacement_delivery],
        )
        self.assertIn(
            "notice_replacement_delivery_predecessor_mismatch",
            {item["code"] for item in warnings},
        )

    def test_supersession_notice_integrity_requires_replacement_delivery_recipient_match(self):
        from types import SimpleNamespace
        original = SimpleNamespace(id=1, report_code="OPTO-RECIPIENT")
        replacement = SimpleNamespace(id=2, report_code="OPTO-RECIPIENT", supersedes_report_id=1)
        original_delivery = SimpleNamespace(
            id=11, report_id=1, recipient_name="Customer",
            recipient_email="qa@example.com", delivered_at=None,
        )
        replacement_delivery = SimpleNamespace(
            id=12, report_id=2, replaces_delivery_id=11,
            recipient_name="Different Contact", recipient_email="other@example.com",
            delivered_at=None,
        )
        notice = SimpleNamespace(
            id=22, original_report_id=1, original_delivery_id=11,
            replacement_report_id=2, replacement_delivery_id=12,
            notice_type="superseded", recipient_name="Customer",
            recipient_email="qa@example.com", notified_at=None,
        )
        warnings = _report_notice_integrity(
            notices=[notice], reports=[original, replacement],
            deliveries=[original_delivery, replacement_delivery],
        )
        self.assertIn(
            "notice_replacement_delivery_recipient_mismatch",
            {item["code"] for item in warnings},
        )

    def test_supersession_notice_integrity_requires_direct_replacement_report(self):
        from types import SimpleNamespace
        original = SimpleNamespace(id=1, report_code="OPTO-NOTICE")
        replacement = SimpleNamespace(id=3, report_code="OPTO-NOTICE", supersedes_report_id=2)
        original_delivery = SimpleNamespace(id=11, report_id=1, recipient_name="Customer",
                                             recipient_email="a@example.com", delivered_at=None)
        replacement_delivery = SimpleNamespace(id=13, report_id=3, delivered_at=None)
        notice = SimpleNamespace(
            id=21, original_report_id=1, original_delivery_id=11,
            replacement_report_id=3, replacement_delivery_id=13,
            notice_type="superseded", recipient_name="Customer",
            recipient_email="a@example.com", notified_at=None,
        )
        warnings = _report_notice_integrity(
            notices=[notice], reports=[original, replacement],
            deliveries=[original_delivery, replacement_delivery],
        )
        self.assertIn(
            "notice_replacement_report_lineage_mismatch",
            {item["code"] for item in warnings},
        )

    def test_delivery_lineage_allows_reissue_of_same_report_without_false_warning(self):
        from datetime import datetime, timezone, timedelta
        from types import SimpleNamespace
        now = datetime.now(timezone.utc)
        rows = [
            SimpleNamespace(id=31, report_id=5, replaces_delivery_id=None, delivered_at=now),
            SimpleNamespace(id=32, report_id=5, replaces_delivery_id=31,
                            delivered_at=now + timedelta(minutes=1)),
        ]
        warnings = _delivery_lineage_integrity(rows)
        self.assertEqual(warnings, [])


    def test_delivery_lineage_rejects_unrelated_report_replacement(self):
        from datetime import datetime, timezone, timedelta
        from types import SimpleNamespace
        now = datetime.now(timezone.utc)
        deliveries = [
            SimpleNamespace(id=41, report_id=1, replaces_delivery_id=None, delivered_at=now),
            SimpleNamespace(id=42, report_id=3, replaces_delivery_id=41,
                            delivered_at=now + timedelta(minutes=1)),
        ]
        reports = [
            SimpleNamespace(id=1, supersedes_report_id=None),
            SimpleNamespace(id=3, supersedes_report_id=None),
        ]
        warnings = _delivery_lineage_integrity(deliveries, reports=reports)
        self.assertIn(
            "delivery_replacement_report_lineage_mismatch",
            {item["code"] for item in warnings},
        )

    def test_delivery_lineage_reports_missing_predecessor_and_cycle(self):
        from datetime import datetime, timezone, timedelta
        from types import SimpleNamespace
        now = datetime.now(timezone.utc)
        rows = [
            SimpleNamespace(id=21, report_id=1, replaces_delivery_id=22,
                            delivered_at=now),
            SimpleNamespace(id=22, report_id=2, replaces_delivery_id=21,
                            delivered_at=now + timedelta(minutes=1)),
            SimpleNamespace(id=23, report_id=3, replaces_delivery_id=99,
                            delivered_at=now + timedelta(minutes=2)),
        ]
        warnings = _delivery_lineage_integrity(rows)
        codes = {item["code"] for item in warnings}
        self.assertIn("delivery_replacement_cycle", codes)
        self.assertIn("missing_replaced_delivery", codes)
        self.assertIn("replacement_delivery_precedes_original", codes)


    def test_traceability_status_detects_missing_complaint_ncr_history_link(self):
        from types import SimpleNamespace

        # The report's customer-facing follow-up status must use this same
        # traceability check, not the lifecycle-only status helper.
        link = SimpleNamespace(complaint_id=10, nonconformity_id=31, capa_action_id=41)
        complaint = SimpleNamespace(status="closed")
        nc = SimpleNamespace(
            id=31, status="closed", effectiveness_outcome="passed",
            effectiveness_check="Repeat measurements passed",
            effectiveness_evidence_reference="EV-NC",
            effectiveness_verified_by=8, effectiveness_verified_at=object(),
            created_by=3, owner_id=4,
        )
        capa = SimpleNamespace(
            nonconformity_id=31, status="verified", verification_outcome="effective",
            verification_evidence="EV-CAPA", verification_notes="Independent verification",
            verified_by=9, verified_at=object(), proposed_by=3, owner_id=4, implemented_by=5,
        )
        args = dict(
            event_type="disputed", link=link, complaint=complaint,
            nonconformity=nc, capa=capa,
        )
        self.assertEqual(_dispute_traceability_resolution_status(
            **args, complaint_nonconformity_pairs=set()
        ), "complaint_nonconformity_link_missing")
        self.assertEqual(_dispute_traceability_resolution_status(
            **args, complaint_nonconformity_pairs={(10, 31)}
        ), "resolved")
        self.assertEqual(_dispute_traceability_resolution_status(
            event_type=None, link=link, complaint=complaint, nonconformity=nc,
            capa=capa, complaint_nonconformity_pairs={(10, 31)}
        ), "quality_link_not_attached_to_dispute")



    def test_complaint_event_history_detects_broken_chain_and_current_status(self):
        from types import SimpleNamespace
        complaint = SimpleNamespace(
            id=12, status="closed", closed_at=object(), closed_by=8,
        )
        events = [
            SimpleNamespace(id=1, complaint_id=12, action="received",
                            from_status="", to_status="received", occurred_at=1),
            SimpleNamespace(id=2, complaint_id=12, action="assigned",
                            from_status="received", to_status="investigating", occurred_at=2),
            SimpleNamespace(id=3, complaint_id=12, action="closed",
                            from_status="response_sent", to_status="closed", occurred_at=3),
        ]
        warnings = _complaint_event_history_integrity(
            complaints=[complaint], events=events,
        )
        codes = {item["code"] for item in warnings}
        self.assertIn("complaint_event_status_chain_broken", codes)

    def test_complaint_event_history_checks_current_closer_after_reopen(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace

        closed_at = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
        complaint = SimpleNamespace(
            id=17, status="closed", closed_at=closed_at, closed_by=9,
        )
        events = [
            SimpleNamespace(
                id=1, complaint_id=17, action="received",
                from_status="", to_status="received", actor_user_id=2,
                occurred_at=datetime(2026, 12, 5, 8, 0, tzinfo=timezone.utc),
            ),
            SimpleNamespace(
                id=2, complaint_id=17, action="closed",
                from_status="response_review", to_status="closed", actor_user_id=7,
                occurred_at=datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc),
            ),
            SimpleNamespace(
                id=3, complaint_id=17, action="reopened",
                from_status="closed", to_status="received", actor_user_id=8,
                occurred_at=datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc),
            ),
            SimpleNamespace(
                id=4, complaint_id=17, action="closed",
                from_status="response_review", to_status="closed", actor_user_id=10,
                occurred_at=datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc),
            ),
        ]

        warnings = _complaint_event_history_integrity(
            complaints=[complaint], events=events,
        )
        self.assertEqual(
            [item for item in warnings if item["code"] == "complaint_closed_actor_mismatch"],
            [{
                "code": "complaint_closed_actor_mismatch",
                "complaint_id": 17,
                "event_id": 4,
                "event_actor_user_id": 10,
                "closed_by": 9,
            }],
        )

    def test_complaint_event_history_uses_recorded_timeline_not_event_ids(self):
        from datetime import datetime, timezone, timedelta
        from types import SimpleNamespace

        base = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)
        complaint = SimpleNamespace(
            id=16, status="closed", closed_at=base + timedelta(hours=2),
            closed_by=8,
        )
        # Database IDs can be allocated independently of event timestamps.
        events = [
            SimpleNamespace(
                id=30, complaint_id=16, action="assigned",
                from_status="received", to_status="investigating",
                occurred_at=base + timedelta(hours=1),
            ),
            SimpleNamespace(
                id=10, complaint_id=16, action="received",
                from_status="", to_status="received", occurred_at=base,
            ),
            SimpleNamespace(
                id=20, complaint_id=16, action="closed",
                from_status="investigating", to_status="closed",
                occurred_at=base + timedelta(hours=2),
            ),
        ]

        self.assertEqual(
            _complaint_event_history_integrity(
                complaints=[complaint], events=events,
            ),
            [],
        )

    def test_complaint_event_history_detects_missing_history_and_stale_closure(self):
        from types import SimpleNamespace
        missing = SimpleNamespace(id=13, status="received", closed_at=None, closed_by=None)
        stale = SimpleNamespace(id=14, status="investigating", closed_at=object(), closed_by=7)
        warnings = _complaint_event_history_integrity(
            complaints=[missing, stale], events=[],
        )
        codes = {item["code"] for item in warnings}
        self.assertIn("complaint_event_history_missing", codes)
        self.assertIn("complaint_open_with_stale_closure_metadata", codes)

    def test_complaint_event_history_accepts_reopened_and_closed_lifecycle(self):
        from types import SimpleNamespace
        complaint = SimpleNamespace(
            id=15, status="received", closed_at=None, closed_by=None,
        )
        events = [
            SimpleNamespace(id=1, complaint_id=15, action="received",
                            from_status="", to_status="received", occurred_at=1),
            SimpleNamespace(id=2, complaint_id=15, action="assigned",
                            from_status="received", to_status="investigating", occurred_at=2),
            SimpleNamespace(id=3, complaint_id=15, action="closed",
                            from_status="investigating", to_status="closed", occurred_at=3),
            SimpleNamespace(id=4, complaint_id=15, action="reopened",
                            from_status="closed", to_status="received", occurred_at=4),
        ]
        self.assertEqual(_complaint_event_history_integrity(
            complaints=[complaint], events=events,
        ), [])


    def test_dispute_quality_link_integrity_detects_duplicate_associations(self):
        from types import SimpleNamespace
        links = [
            SimpleNamespace(id=7, follow_up_event_id=50, complaint_id=10, nonconformity_id=20),
            SimpleNamespace(id=8, follow_up_event_id=50, complaint_id=10, nonconformity_id=20),
            SimpleNamespace(id=9, follow_up_event_id=51, complaint_id=10, nonconformity_id=21),
        ]
        warnings = _complaint_quality_link_integrity(
            dispute_links=links,
            complaint_nonconformity_pairs={(10, 20), (10, 21)},
        )
        by_code = {item["code"]: item for item in warnings}
        self.assertEqual(
            by_code["duplicate_dispute_quality_links_for_event"]["quality_link_ids"],
            [7, 8],
        )

    def test_dispute_quality_link_integrity_keeps_missing_history_warning_with_duplicates(self):
        from types import SimpleNamespace
        links = [
            SimpleNamespace(id=11, follow_up_event_id=60, complaint_id=12, nonconformity_id=30),
            SimpleNamespace(id=12, follow_up_event_id=60, complaint_id=12, nonconformity_id=30),
        ]
        warnings = _complaint_quality_link_integrity(
            dispute_links=links, complaint_nonconformity_pairs=set(),
        )
        codes = [item["code"] for item in warnings]
        self.assertEqual(codes.count("complaint_nonconformity_link_missing"), 2)
        self.assertIn("duplicate_dispute_quality_links_for_event", codes)



if __name__ == "__main__":
    unittest.main()
