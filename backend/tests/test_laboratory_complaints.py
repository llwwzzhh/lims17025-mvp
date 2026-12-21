import unittest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.dialects import postgresql

from app.models.laboratory_complaints import _validate_complaint_closure_evidence

from app.api.laboratory_complaints import (
    ComplaintCreate, ComplaintInvestigation, ComplaintResponseReview,
    _check_investigation_assignment, _check_response_review, _check_linked_nonconformities_closed, _check_nonconformity_sample_consistency,
    _check_response_dispatch, _check_complaint_closure, _check_superseded_report_closure, _check_complaint_reopen, ComplaintReopen,
    _check_optocoupler_report_customer, _check_recalled_report_closure, _closed_cycle_snapshot,
    _complaint_nonconformity_link_event_notes, _is_duplicate_complaint_nonconformity_link_error,
    _check_linked_nonconformity_effectiveness, _check_customer_dispute_quality_closure,
    _disputed_report_series_events_statement,
    _complaint_report_delivery_snapshot,
    _complaint_report_delivery_snapshots,
    _check_complaint_report_dispute_eligibility,
    _locked_active_complaint_assignee_query, _locked_complaint_nonconformities_query, _locked_dispute_quality_links_query,
    _locked_dispute_nonconformities_query, _locked_dispute_capa_actions_query,
    _locked_report_deliveries_for_closure_query, _locked_report_notices_for_closure_query,
    _locked_report_series_notices_query,
    _locked_notice_follow_up_events_query,
    _complaint_closure_audit_details,
    _customer_dispute_closure_audit_snapshot,
    _complaint_reopen_audit_details,
)


class ComplaintOrmClosureEvidenceTests(unittest.TestCase):
    def test_orm_closure_rechecks_linked_ncr_effectiveness(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace

        class Result:
            def __init__(self, rows=None, row=None):
                self.rows, self.row = rows or [], row
            def mappings(self):
                return self
            def all(self):
                return self.rows
            def first(self):
                return self.row

        class Connection:
            def __init__(self, results):
                self.results = iter(results)
            def execute(self, statement, params):
                return next(self.results)

        target = SimpleNamespace(id=70, laboratory_report_id=None,
                                 closed_at=datetime.now(timezone.utc))
        valid_nc = {
            "id": 5, "source": "laboratory_optocoupler", "status": "closed",
            "effectiveness_outcome": "passed", "effectiveness_check": "No recurrence in independent retest",
            "effectiveness_evidence_reference": "EV-NC-5", "effectiveness_verified_by": 30,
            "effectiveness_verified_at": target.closed_at, "created_by": 10, "owner_id": 20,
        }
        _validate_complaint_closure_evidence(Connection([Result([valid_nc])]), target)
        invalid_nc = {**valid_nc, "status": "action_pending"}
        with self.assertRaisesRegex(ValueError, "linked nonconformity"):
            _validate_complaint_closure_evidence(Connection([Result([invalid_nc])]), target)

    def test_orm_closure_rejects_unlinked_disputes_even_for_approved_replacement_report(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace

        class Result:
            def __init__(self, rows=None, row=None):
                self.rows, self.row = rows or [], row
            def mappings(self):
                return self
            def all(self):
                return self.rows
            def first(self):
                return self.row

        class Connection:
            def __init__(self, results):
                self.results = iter(results)
            def execute(self, statement, params):
                return next(self.results)

        target = SimpleNamespace(id=70, laboratory_report_id=9,
                                 closed_at=datetime.now(timezone.utc))
        empty = Result([])
        approved = Result(row={"id": 9, "report_code": "RPT-9", "status": "approved"})
        unlinked_dispute = Result([{
            "id": 800, "complaint_id": None,
            "nonconformity_id": None, "capa_action_id": None,
        }])
        with self.assertRaisesRegex(ValueError, "Every customer report dispute"):
            _validate_complaint_closure_evidence(
                Connection([empty, approved, unlinked_dispute]), target,
            )


    def test_orm_closure_rechecks_every_superseded_report_recipient_response(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace

        class Result:
            def __init__(self, rows=None, row=None):
                self.rows, self.row = rows or [], row
            def mappings(self):
                return self
            def all(self):
                return self.rows
            def first(self):
                return self.row

        class Connection:
            def __init__(self, results):
                self.results = iter(results)
            def execute(self, statement, params):
                return next(self.results)

        target = SimpleNamespace(id=70, laboratory_report_id=9,
                                 closed_at=datetime.now(timezone.utc))
        empty = Result([])
        report = Result(row={"id": 9, "report_code": "RPT-9", "status": "superseded"})
        with self.assertRaisesRegex(ValueError, "delivery history"):
            _validate_complaint_closure_evidence(Connection([empty, report, empty, empty]), target)

        deliveries = Result([{"id": 100, "replaces_delivery_id": None}])
        notices = Result([{"id": 300, "original_delivery_id": 100,
                           "replacement_delivery_id": 200, "notice_type": "superseded"}])
        replacement = Result([{"id": 200, "replaces_delivery_id": 100}])
        opened_only = Result([{"notice_id": 300, "event_type": "opened"}])
        with self.assertRaisesRegex(ValueError, "acknowledge or dispute"):
            _validate_complaint_closure_evidence(
                Connection([empty, report, empty, deliveries, notices, replacement, opened_only]), target,
            )

        response = Result([
            {"notice_id": 300, "event_type": "opened"},
            {"notice_id": 300, "event_type": "acknowledged"},
        ])
        _validate_complaint_closure_evidence(
            Connection([empty, report, empty, deliveries, notices, replacement, response]), target,
        )

        mismatched_replacement = Result([{"id": 200, "replaces_delivery_id": 101}])
        with self.assertRaisesRegex(ValueError, "exact replacement delivery"):
            _validate_complaint_closure_evidence(
                Connection([empty, report, empty, deliveries, notices, mismatched_replacement, response]), target,
            )


class IndependentLaboratoryComplaintTests(unittest.TestCase):
    def test_complaints_accept_issued_superseded_and_recalled_reports_only(self):
        for status in ("approved", "superseded", "recalled"):
            with self.subTest(status=status):
                _check_complaint_report_dispute_eligibility(status)
        for status in ("draft", "review", "rejected", "void"):
            with self.subTest(status=status):
                with self.assertRaises(HTTPException) as raised:
                    _check_complaint_report_dispute_eligibility(status)
                self.assertEqual(raised.exception.status_code, 409)

    def test_complaint_text_is_trimmed_and_description_is_required(self):
        item = ComplaintCreate(
            complaint_code=" CMP-001 ", customer_id=2, source="customer",
            subject=" Report concern ", description=" Customer disputes reported CTR result ",
            received_at="2026-11-30T10:00:00Z",
        )
        self.assertEqual(item.complaint_code, "CMP-001")
        self.assertEqual(item.subject, "Report concern")
        with self.assertRaises(ValidationError):
            ComplaintCreate(
                complaint_code="CMP-002", customer_id=2, source="customer",
                subject="x", description="   ", received_at="2026-11-30T10:00:00Z",
            )

    def test_complaint_received_time_cannot_be_in_the_future(self):
        from datetime import datetime, timedelta, timezone

        with self.assertRaises(ValidationError):
            ComplaintCreate(
                complaint_code="CMP-FUTURE", customer_id=2, source="customer",
                subject="Future complaint", description="A complaint with a future received timestamp.",
                received_at=datetime.now(timezone.utc) + timedelta(minutes=1),
            )

    def test_complaint_received_time_requires_explicit_timezone(self):
        from datetime import datetime

        with self.assertRaises(ValidationError):
            ComplaintCreate(
                complaint_code="CMP-NAIVE", customer_id=2, source="customer",
                subject="Ambiguous complaint time",
                description="A complaint timestamp without timezone information.",
                received_at=datetime(2026, 12, 8, 9, 30),
            )


    def test_optocoupler_report_customer_snapshot_must_be_well_formed_and_match(self):
        _check_optocoupler_report_customer(content={"customer": {"id": 2}}, customer_id=2)
        for content in (None, [], {}, {"customer": None}, {"customer": []}, {"customer": {"id": True}}, {"customer": {"id": "2"}}, {"customer": {"id": 3}}):
            with self.subTest(content=content):
                with self.assertRaises(HTTPException) as ctx:
                    _check_optocoupler_report_customer(content=content, customer_id=2)
                self.assertEqual(ctx.exception.status_code, 422)

    def test_complaint_cannot_link_two_report_types(self):
        with self.assertRaises(ValidationError):
            ComplaintCreate(
                complaint_code="CMP-003", customer_id=2, report_id=1,
                laboratory_report_id=2, source="customer", subject="Report issue",
                description="Customer disputes optocoupler CTR results",
                received_at="2026-11-30T10:00:00Z",
            )

    def test_investigation_only_assigned_person_can_submit_and_not_registrar(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_investigation_assignment(status="investigating", created_by=1, assigned_to=2, actor_id=3)
        self.assertEqual(ctx.exception.status_code, 403)
        with self.assertRaises(HTTPException) as ctx:
            _check_investigation_assignment(status="investigating", created_by=2, assigned_to=2, actor_id=2)
        self.assertEqual(ctx.exception.status_code, 403)
        _check_investigation_assignment(status="investigating", created_by=1, assigned_to=2, actor_id=2)

    def test_response_review_is_separate_from_registrar_and_investigator(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_response_review(status="response_review", created_by=1, assigned_to=2, actor_id=2)
        self.assertEqual(ctx.exception.status_code, 403)
        _check_response_review(status="response_review", created_by=1, assigned_to=2, actor_id=3)

    def test_response_must_be_approved_before_dispatch(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_response_dispatch(status="response_review")
        self.assertEqual(ctx.exception.status_code, 409)
        _check_response_dispatch(status="response_approved")

    def test_superseded_report_closure_requires_notice_and_customer_response_for_every_recipient(self):
        from types import SimpleNamespace
        deliveries = [
            SimpleNamespace(id=10),
            SimpleNamespace(id=11),
        ]
        replacement_deliveries = [
            SimpleNamespace(id=20, replaces_delivery_id=10),
            SimpleNamespace(id=21, replaces_delivery_id=11),
        ]
        notices = [
            SimpleNamespace(id=101, original_delivery_id=10, replacement_delivery_id=20, notice_type="superseded"),
            SimpleNamespace(id=102, original_delivery_id=11, replacement_delivery_id=21, notice_type="superseded"),
        ]
        with self.assertRaises(HTTPException) as ctx:
            _check_superseded_report_closure(
                report_status="superseded", deliveries=deliveries, notices=notices,
                replacement_deliveries=replacement_deliveries, follow_up_events=[],
            )
        self.assertEqual(ctx.exception.status_code, 409)

        opened = [
            SimpleNamespace(notice_id=101, event_type="opened"),
            SimpleNamespace(notice_id=102, event_type="opened"),
        ]
        with self.assertRaises(HTTPException) as ctx:
            _check_superseded_report_closure(
                report_status="superseded", deliveries=deliveries, notices=notices,
                replacement_deliveries=replacement_deliveries, follow_up_events=opened,
            )
        self.assertEqual(ctx.exception.status_code, 409)

        acknowledged = opened + [
            SimpleNamespace(notice_id=101, event_type="acknowledged"),
            SimpleNamespace(notice_id=102, event_type="disputed"),
        ]
        _check_superseded_report_closure(
            report_status="superseded", deliveries=deliveries, notices=notices,
            replacement_deliveries=replacement_deliveries, follow_up_events=acknowledged,
        )

    def test_superseded_report_closure_requires_exact_replacement_delivery_lineage(self):
        from types import SimpleNamespace
        deliveries = [SimpleNamespace(id=10)]
        notices = [SimpleNamespace(id=101, original_delivery_id=10, replacement_delivery_id=99, notice_type="superseded")]
        mismatched_replacement = [SimpleNamespace(id=99, replaces_delivery_id=11)]
        with self.assertRaises(HTTPException) as ctx:
            _check_superseded_report_closure(
                report_status="superseded", deliveries=deliveries, notices=notices,
                replacement_deliveries=mismatched_replacement, follow_up_events=[],
            )
        self.assertEqual(ctx.exception.status_code, 409)

    def test_superseded_report_closure_rejects_recall_notice_even_with_matching_delivery(self):
        from types import SimpleNamespace
        deliveries = [SimpleNamespace(id=10)]
        replacement_deliveries = [SimpleNamespace(id=20, replaces_delivery_id=10)]
        notices = [SimpleNamespace(id=101, original_delivery_id=10, replacement_delivery_id=20, notice_type="recalled")]
        with self.assertRaises(HTTPException) as ctx:
            _check_superseded_report_closure(
                report_status="superseded", deliveries=deliveries, notices=notices,
                replacement_deliveries=replacement_deliveries, follow_up_events=[],
            )
        self.assertEqual(ctx.exception.status_code, 409)


    def test_reopen_requires_closed_state_and_independent_actor(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_complaint_reopen(status="investigating", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, closed_by=5, actor_id=6)
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            _check_complaint_reopen(status="closed", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, closed_by=5, actor_id=5)
        self.assertEqual(ctx.exception.status_code, 403)
        _check_complaint_reopen(status="closed", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, closed_by=5, actor_id=6)

    def test_each_reopen_snapshot_preserves_its_own_closed_cycle(self):
        import json
        from datetime import datetime, timezone
        from types import SimpleNamespace

        first_closed = SimpleNamespace(
            assigned_to=2, investigation_summary="cycle one investigation",
            root_cause="cycle one cause", corrective_action="cycle one action",
            proposed_response="cycle one response", response_reviewed_by=3,
            response_reviewed_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            response_review_notes="cycle one review", response_sent_by=4,
            response_sent_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
            response_delivery_method="email", response_evidence_reference="mail-001",
            closure_notes="cycle one closure", closed_by=5,
            closed_at=datetime(2026, 12, 3, tzinfo=timezone.utc),
        )
        first_snapshot = _closed_cycle_snapshot(first_closed)
        first_event_notes = json.dumps({
            "reason": "New evidence received after closure",
            "previous_closed_cycle": first_snapshot,
        }, ensure_ascii=False)

        second_closed = SimpleNamespace(
            assigned_to=7, investigation_summary="cycle two investigation",
            root_cause="cycle two cause", corrective_action="cycle two action",
            proposed_response="cycle two response", response_reviewed_by=8,
            response_reviewed_at=datetime(2026, 12, 4, tzinfo=timezone.utc),
            response_review_notes="cycle two review", response_sent_by=9,
            response_sent_at=datetime(2026, 12, 5, tzinfo=timezone.utc),
            response_delivery_method="customer_portal", response_evidence_reference="portal-002",
            closure_notes="cycle two closure", closed_by=10,
            closed_at=datetime(2026, 12, 6, tzinfo=timezone.utc),
        )
        second_snapshot = _closed_cycle_snapshot(second_closed)
        second_event_notes = json.dumps({
            "reason": "Second independent reassessment",
            "previous_closed_cycle": second_snapshot,
        }, ensure_ascii=False)

        first_event = json.loads(first_event_notes)["previous_closed_cycle"]
        second_event = json.loads(second_event_notes)["previous_closed_cycle"]
        self.assertEqual(first_event["investigation_summary"], "cycle one investigation")
        self.assertEqual(first_event["response_evidence_reference"], "mail-001")
        self.assertEqual(first_event["closed_by"], 5)
        self.assertEqual(second_event["investigation_summary"], "cycle two investigation")
        self.assertEqual(second_event["response_evidence_reference"], "portal-002")
        self.assertEqual(second_event["closed_by"], 10)
        self.assertNotEqual(first_event, second_event)
        self.assertEqual(len(first_event), 15)
        self.assertEqual(len(second_event), 15)

    def test_reopen_audit_keeps_structured_previous_cycle_and_reason(self):
        previous_cycle = {
            "investigation_summary": "Prior investigation",
            "response_evidence_reference": "mail-previous-001",
            "closed_by": 19,
        }
        details = _complaint_reopen_audit_details(
            "New customer evidence received", previous_cycle,
        )
        self.assertEqual(details["reopen_reason"], "New customer evidence received")
        self.assertEqual(details["previous_closed_cycle"], previous_cycle)
        self.assertEqual(details["previous_closed_cycle"]["closed_by"], 19)

    def test_reopen_reason_is_mandatory_and_trimmed(self):
        item = ComplaintReopen(reason="  Independent reassessment required after new evidence  ")
        self.assertEqual(item.reason, "Independent reassessment required after new evidence")
        with self.assertRaises(ValidationError):
            ComplaintReopen(reason="  too short  ")

    def test_non_superseded_report_does_not_require_replacement_notice(self):
        _check_superseded_report_closure(report_status="approved", deliveries=[], notices=[])

    def test_complaint_cannot_close_while_linked_nonconformities_are_open(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_linked_nonconformities_closed(["closed", "action_pending"])
        self.assertEqual(ctx.exception.status_code, 409)
        _check_linked_nonconformities_closed(["closed", "closed"])

    def test_linked_nonconformity_requires_passed_independent_effectiveness_evidence(self):
        from types import SimpleNamespace

        valid = SimpleNamespace(
            nc_code="NC-OPTO-001", status="closed", effectiveness_outcome="passed",
            effectiveness_check="No recurrence observed", effectiveness_evidence_reference="EV-001",
            effectiveness_verified_by=8, effectiveness_verified_at=object(),
            created_by=2, owner_id=3,
        )
        _check_linked_nonconformity_effectiveness([valid])

        valid.effectiveness_outcome = "failed"
        with self.assertRaises(HTTPException) as ctx:
            _check_linked_nonconformity_effectiveness([valid])
        self.assertEqual(ctx.exception.status_code, 409)

        valid.effectiveness_outcome = "passed"
        valid.effectiveness_verified_by = valid.owner_id
        with self.assertRaises(HTTPException) as ctx:
            _check_linked_nonconformity_effectiveness([valid])
        self.assertEqual(ctx.exception.status_code, 409)

        valid.effectiveness_verified_by = 8
        valid.effectiveness_evidence_reference = ""
        with self.assertRaises(HTTPException) as ctx:
            _check_linked_nonconformity_effectiveness([valid])
        self.assertEqual(ctx.exception.status_code, 409)

    def test_duplicate_link_integrity_error_matches_only_named_unique_constraint(self):
        from types import SimpleNamespace

        duplicate = IntegrityError(
            "INSERT", {}, SimpleNamespace(
                diag=SimpleNamespace(constraint_name="uq_lab_complaint_nonconformity")
            )
        )
        unrelated = IntegrityError(
            "INSERT", {}, SimpleNamespace(
                diag=SimpleNamespace(constraint_name="some_other_constraint")
            )
        )
        self.assertTrue(_is_duplicate_complaint_nonconformity_link_error(duplicate))
        self.assertFalse(_is_duplicate_complaint_nonconformity_link_error(unrelated))

    def test_nonconformity_link_event_snapshot_preserves_traceability_fields(self):
        import json

        notes = _complaint_nonconformity_link_event_notes(
            link_id=31,
            nonconformity_id=12,
            nc_code="NC-2026-0012",
            linkage_reason="CTR test result deviation requires joint investigation",
        )
        event = json.loads(notes)
        self.assertEqual(event["link_id"], 31)
        self.assertEqual(event["nonconformity_id"], 12)
        self.assertEqual(event["nc_code"], "NC-2026-0012")
        self.assertEqual(event["linkage_reason"], "CTR test result deviation requires joint investigation")

    def test_linked_nonconformity_must_match_complaint_sample(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_nonconformity_sample_consistency(complaint_sample_id=10, nonconformity_sample_id=11)
        self.assertEqual(ctx.exception.status_code, 422)
        _check_nonconformity_sample_consistency(complaint_sample_id=10, nonconformity_sample_id=10)

    def test_complaint_without_sample_can_link_sampled_nc(self):
        _check_nonconformity_sample_consistency(complaint_sample_id=None, nonconformity_sample_id=10)

    def test_closure_requires_sent_response_and_independent_closer(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_complaint_closure(status="response_approved", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, actor_id=5)
        self.assertEqual(ctx.exception.status_code, 409)
        with self.assertRaises(HTTPException) as ctx:
            _check_complaint_closure(status="response_sent", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, actor_id=2)
        self.assertEqual(ctx.exception.status_code, 403)
        _check_complaint_closure(status="response_sent", created_by=1, assigned_to=2, reviewed_by=3, sent_by=4, actor_id=5)




    def test_recalled_report_closure_requires_notice_and_customer_response_for_every_recipient(self):
        from types import SimpleNamespace

        deliveries = [SimpleNamespace(id=10), SimpleNamespace(id=11)]
        notices = [
            SimpleNamespace(id=101, original_delivery_id=10, notice_type="recalled",
                            replacement_report_id=None, replacement_delivery_id=None),
            SimpleNamespace(id=102, original_delivery_id=11, notice_type="recalled",
                            replacement_report_id=None, replacement_delivery_id=None),
        ]
        opened = [
            SimpleNamespace(notice_id=101, event_type="opened"),
            SimpleNamespace(notice_id=102, event_type="opened"),
        ]
        with self.assertRaises(HTTPException) as ctx:
            _check_recalled_report_closure(
                report_status="recalled", deliveries=deliveries, notices=notices,
                follow_up_events=opened,
            )
        self.assertEqual(ctx.exception.status_code, 409)

        acknowledged = opened + [
            SimpleNamespace(notice_id=101, event_type="acknowledged"),
            SimpleNamespace(notice_id=102, event_type="disputed"),
        ]
        _check_recalled_report_closure(
            report_status="recalled", deliveries=deliveries, notices=notices,
            follow_up_events=acknowledged,
        )

    def test_recalled_report_closure_rejects_notice_without_opened_follow_up(self):
        from types import SimpleNamespace
        deliveries = [SimpleNamespace(id=10)]
        notices = [SimpleNamespace(id=101, original_delivery_id=10, notice_type="recalled",
                                   replacement_report_id=None, replacement_delivery_id=None)]
        with self.assertRaises(HTTPException) as ctx:
            _check_recalled_report_closure(
                report_status="recalled", deliveries=deliveries, notices=notices,
                follow_up_events=[SimpleNamespace(notice_id=101, event_type="acknowledged")],
            )
        self.assertEqual(ctx.exception.status_code, 409)

    def test_recalled_report_closure_rejects_supersession_notice_as_recall_notice(self):
        from types import SimpleNamespace

        deliveries = [SimpleNamespace(id=10)]
        notices = [SimpleNamespace(original_delivery_id=10, notice_type="superseded",
                                   replacement_report_id=20, replacement_delivery_id=30)]
        with self.assertRaises(HTTPException) as ctx:
            _check_recalled_report_closure(report_status="recalled", deliveries=deliveries, notices=notices)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_recalled_report_without_delivery_history_is_not_silently_closed(self):
        with self.assertRaises(HTTPException) as ctx:
            _check_recalled_report_closure(report_status="recalled", deliveries=[], notices=[])
        self.assertEqual(ctx.exception.status_code, 409)




    def test_disputed_report_complaint_cannot_close_without_quality_link_or_ncr(self):
        with self.assertRaises(HTTPException) as missing:
            _check_customer_dispute_quality_closure(
                complaint_id=12, disputed_event_ids=[91], links_by_event={},
                nonconformities_by_id={}, capas_by_id={},
            )
        self.assertEqual(missing.exception.status_code, 409)

        link = type("Link", (), {
            "complaint_id": 12, "nonconformity_id": None, "capa_action_id": None,
        })()
        with self.assertRaises(HTTPException) as no_ncr:
            _check_customer_dispute_quality_closure(
                complaint_id=12, disputed_event_ids=[91], links_by_event={91: link},
                nonconformities_by_id={}, capas_by_id={},
            )
        self.assertEqual(no_ncr.exception.status_code, 409)

    def test_disputed_report_complaint_requires_closed_ncr_and_effective_capa(self):
        link = type("Link", (), {
            "complaint_id": 12, "nonconformity_id": 31, "capa_action_id": 41,
        })()
        nc = type("NC", (), {
            "id": 31, "nc_code": "NC-031", "status": "closed",
            "effectiveness_outcome": "passed", "effectiveness_check": "Repeat testing confirmed control",
            "effectiveness_evidence_reference": "EV-NC-031",
            "effectiveness_verified_by": 8, "effectiveness_verified_at": object(),
            "created_by": 3, "owner_id": 4,
        })()
        capa = type("CAPA", (), {
            "id": 41, "nonconformity_id": 31, "status": "implemented",
            "verification_outcome": None, "verification_evidence": None,
            "verification_notes": None, "verified_by": None, "verified_at": None,
            "proposed_by": 3, "owner_id": 4, "implemented_by": 5,
        })()
        args = dict(
            complaint_id=12, disputed_event_ids=[91], links_by_event={91: link},
            nonconformities_by_id={31: nc}, capas_by_id={41: capa},
        )
        with self.assertRaises(HTTPException) as pending_capa:
            _check_customer_dispute_quality_closure(**args)
        self.assertEqual(pending_capa.exception.status_code, 409)

        capa.status = "verified"
        capa.verification_outcome = "effective"
        capa.verification_evidence = "EV-CAPA-041"
        capa.verification_notes = "Independent repeat test passed"
        capa.verified_by = 9
        capa.verified_at = object()
        _check_customer_dispute_quality_closure(**args)

    def test_dispute_quality_closure_rejects_wrong_complaint_and_failed_effectiveness(self):
        link = type("Link", (), {
            "complaint_id": 99, "nonconformity_id": 31, "capa_action_id": None,
        })()
        # A dispute assigned to another complaint is not part of this complaint's closure cycle.
        _check_customer_dispute_quality_closure(
            complaint_id=12, disputed_event_ids=[91], links_by_event={91: link},
            nonconformities_by_id={}, capas_by_id={},
        )


    def test_complaint_assignment_locks_investigator_account(self):
        statement = _locked_active_complaint_assignee_query(23)
        sql = str(statement.compile(dialect=postgresql.dialect())).lower()
        self.assertIn("users.id", sql)
        self.assertIn("for update", sql)
        self.assertIn(23, statement.compile().params.values())

    def test_complaint_closure_locks_shared_quality_records_in_stable_id_order(self):
        statements = [
            _locked_complaint_nonconformities_query(12),
            _locked_dispute_quality_links_query([91, 92]),
            _locked_dispute_nonconformities_query({31, 32}),
            _locked_dispute_capa_actions_query({41, 42}),
        ]
        expected_order_columns = [
            "order by nonconformities.id",
            "order by laboratory_optocoupler_report_dispute_quality_links.id",
            "order by nonconformities.id",
            "order by capa_actions.id",
        ]
        for statement, expected in zip(statements, expected_order_columns):
            with self.subTest(expected=expected):
                sql = str(statement.compile(dialect=postgresql.dialect())).lower()
                self.assertIn(expected, sql)
                self.assertIn("for update", sql)

    def test_complaint_intake_audit_snapshots_exact_delivery_and_issued_artifact(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace

        delivered_at = datetime(2026, 12, 7, 9, 0, tzinfo=timezone.utc)
        delivery = SimpleNamespace(
            id=51, report_id=17, channel="customer_portal",
            recipient_name="Quality Contact", recipient_email="qa@example.test",
            delivered_at=delivered_at, evidence_reference="DEL-51",
            delivered_by=8,
        )
        artifact = SimpleNamespace(
            id=61, snapshot_sha256="a" * 64, pdf_sha256="b" * 64,
        )
        snapshot = _complaint_report_delivery_snapshot(delivery, artifact)

        self.assertEqual(snapshot["delivery_id"], 51)
        self.assertEqual(snapshot["report_id"], 17)
        self.assertEqual(snapshot["channel"], "customer_portal")
        self.assertEqual(snapshot["recipient_name"], "Quality Contact")
        self.assertEqual(snapshot["recipient_email"], "qa@example.test")
        self.assertEqual(snapshot["delivered_at"], delivered_at.isoformat())
        self.assertEqual(snapshot["evidence_reference"], "DEL-51")
        self.assertEqual(snapshot["delivered_by"], 8)
        self.assertEqual(snapshot["artifact_id"], 61)
        self.assertEqual(snapshot["artifact_snapshot_sha256"], "a" * 64)
        self.assertEqual(snapshot["artifact_pdf_sha256"], "b" * 64)

        legacy_snapshot = _complaint_report_delivery_snapshot(delivery, None)
        self.assertEqual(legacy_snapshot["delivery_id"], 51)
        self.assertIsNone(legacy_snapshot["artifact_id"])
        self.assertIsNone(legacy_snapshot["artifact_pdf_sha256"])

    def test_complaint_intake_snapshots_all_resends_in_delivery_order(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace

        first = SimpleNamespace(
            id=51, report_id=17, channel="email", recipient_name="QA",
            recipient_email="qa@example.test",
            delivered_at=datetime(2026, 12, 5, 9, tzinfo=timezone.utc),
            evidence_reference="DEL-51", delivered_by=8,
        )
        resend = SimpleNamespace(
            id=52, report_id=17, channel="portal", recipient_name="QA",
            recipient_email="qa@example.test",
            delivered_at=datetime(2026, 12, 6, 9, tzinfo=timezone.utc),
            evidence_reference="DEL-52", delivered_by=9,
        )
        artifact = SimpleNamespace(
            id=62, delivery_id=52, snapshot_sha256="c" * 64,
            pdf_sha256="d" * 64,
        )
        snapshots = _complaint_report_delivery_snapshots(
            [resend, first], [artifact],
        )
        self.assertEqual([item["delivery_id"] for item in snapshots], [51, 52])
        self.assertIsNone(snapshots[0]["artifact_id"])
        self.assertEqual(snapshots[1]["artifact_id"], 62)
        self.assertEqual(snapshots[1]["artifact_pdf_sha256"], "d" * 64)
        self.assertEqual(snapshots[1]["evidence_reference"], "DEL-52")

    def test_complaint_closure_audit_captures_linked_quality_scope(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace

        closed_at = datetime(2026, 12, 6, 10, 30, tzinfo=timezone.utc)
        complaint = SimpleNamespace(
            complaint_code="CMP-2026-004", closed_by=8, closed_at=closed_at,
            closure_notes="Customer response and linked CAPA verified",
        )
        ncs = [SimpleNamespace(id=31, nc_code="NC-031"), SimpleNamespace(id=32, nc_code="NC-032")]
        report = SimpleNamespace(id=17, report_code="OPTO-2026-017", status="recalled")

        details = _complaint_closure_audit_details(complaint, ncs, report)

        self.assertEqual(details["laboratory_report_id"], 17)
        self.assertEqual(details["laboratory_report_code"], "OPTO-2026-017")
        self.assertEqual(details["laboratory_report_status"], "recalled")
        self.assertEqual(details["linked_nonconformity_ids"], [31, 32])
        self.assertEqual(details["linked_nonconformity_codes"], ["NC-031", "NC-032"])
        self.assertEqual(details["closed_by"], 8)
        self.assertEqual(details["closed_at"], closed_at.isoformat())
        self.assertEqual(details["closure_notes"], complaint.closure_notes)

    def test_complaint_closure_audit_freezes_disputed_notice_and_quality_chain(self):
        from datetime import datetime, timezone
        from types import SimpleNamespace

        event_at = datetime(2026, 12, 7, 10, tzinfo=timezone.utc)
        event = SimpleNamespace(
            id=91, notice_id=71, event_type="disputed",
            notes="Customer challenged revised CTR value", created_at=event_at,
        )
        link = SimpleNamespace(
            id=51, follow_up_event_id=91, complaint_id=12,
            nonconformity_id=31, capa_action_id=41,
        )
        nc = SimpleNamespace(
            id=31, nc_code="NC-031", status="closed",
            effectiveness_outcome="passed",
        )
        capa = SimpleNamespace(
            id=41, status="verified", verification_outcome="effective",
            verification_evidence="EV-CAPA-041", verified_by=9,
            verified_at=event_at,
        )
        snapshot = _customer_dispute_closure_audit_snapshot(
            [event], {91: link}, {31: nc}, {41: capa},
        )
        complaint = SimpleNamespace(
            complaint_code="CMP-012", closed_by=8, closed_at=event_at,
            closure_notes="Customer dispute resolved after independent verification",
        )
        report = SimpleNamespace(id=17, report_code="OPTO-017", status="superseded")
        audit = _complaint_closure_audit_details(complaint, [nc], report, snapshot)
        chain = audit["customer_dispute_closure"]["disputed_quality_chain"][0]
        self.assertEqual(audit["customer_dispute_closure"]["disputed_event_count"], 1)
        self.assertEqual(chain["follow_up_event_id"], 91)
        self.assertEqual(chain["notice_id"], 71)
        self.assertEqual(chain["quality_link_id"], 51)
        self.assertEqual(chain["nonconformity_code"], "NC-031")
        self.assertEqual(chain["capa_verification_outcome"], "effective")
        self.assertEqual(chain["capa_verification_evidence"], "EV-CAPA-041")
        self.assertEqual(chain["capa_verified_at"], event_at.isoformat())

    def test_report_recall_closure_locks_delivery_notice_and_customer_response_evidence(self):
        delivery_sql = str(
            _locked_report_deliveries_for_closure_query(17).compile(dialect=postgresql.dialect())
        ).lower()
        notice_sql = str(
            _locked_report_notices_for_closure_query(17, [21, 22]).compile(dialect=postgresql.dialect())
        ).lower()
        follow_up_sql = str(
            _locked_notice_follow_up_events_query([31, 32]).compile(dialect=postgresql.dialect())
        ).lower()
        self.assertIn("for update", delivery_sql)
        self.assertIn("order by laboratory_optocoupler_report_deliveries.id", delivery_sql)
        self.assertIn("for update", notice_sql)
        self.assertIn("order by laboratory_optocoupler_report_notices.id", notice_sql)
        self.assertIn("laboratory_optocoupler_report_notices.original_report_id", notice_sql)
        self.assertIn("for update", follow_up_sql)
        self.assertIn("order by laboratory_optocoupler_report_notice_follow_up_events.notice_id", follow_up_sql)


    def test_complaint_closure_locks_all_report_series_notice_parents(self):
        statement = _locked_report_series_notices_query("OPTO-2026-001")
        sql = str(statement.compile(dialect=postgresql.dialect())).lower()
        self.assertIn("for update of laboratory_optocoupler_report_notices", sql)
        self.assertIn("laboratory_optocoupler_reports.report_code", sql)
        self.assertIn("laboratory_optocoupler_report_notices.replacement_report_id", sql)
        self.assertIn("laboratory_optocoupler_report_notices.original_report_id", sql)
        self.assertIn("order by laboratory_optocoupler_report_notices.id", sql)


    def test_dispute_closure_query_covers_every_report_version_in_series(self):
        statement = _disputed_report_series_events_statement(report_code="OPTO-2026-001")
        compiled = statement.compile()
        sql = str(compiled)
        self.assertIn("laboratory_optocoupler_reports", sql)
        self.assertIn("laboratory_optocoupler_reports.report_code", sql)
        self.assertIn("laboratory_optocoupler_report_notices.replacement_report_id", sql)
        self.assertIn("laboratory_optocoupler_report_notices.original_report_id", sql)
        self.assertIn("laboratory_optocoupler_report_notices.notice_type", sql)
        self.assertIn("OPTO-2026-001", compiled.params.values())
        self.assertIn("laboratory_optocoupler_report_notice_follow_up_events.event_type", sql)




    def test_complaint_linked_identifiers_reject_booleans(self):
        from datetime import datetime, timezone
        base = dict(
            complaint_code="CMP-BOOL", source="customer", subject="Report issue",
            description="Customer disputes an optocoupler test result",
            received_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        )
        for field in ("customer_id", "sample_id", "report_id", "laboratory_report_id"):
            with self.subTest(field=field):
                with self.assertRaises(ValidationError):
                    ComplaintCreate(**base, **{field: True})
        from app.api.laboratory_complaints import ComplaintNonconformityLinkCreate, ComplaintAssign
        with self.assertRaises(ValidationError):
            ComplaintNonconformityLinkCreate(nonconformity_id=True, linkage_reason="Link to related finding")
        with self.assertRaises(ValidationError):
            ComplaintAssign(assigned_to=True, assignment_notes="Assign independent investigator")

if __name__ == "__main__":
    unittest.main()
