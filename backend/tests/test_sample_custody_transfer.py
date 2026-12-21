import unittest
from pydantic import ValidationError

from fastapi import HTTPException

from app.api.core import (
    _validate_no_pending_custody_transfer,
    _validate_custody_transfer_source,
    _validate_custody_transfer_recipient,
    _validate_no_open_reliability_studies,
)
from app.schemas_core import SampleCustodyTransferCreate, SampleCustodyTransferDecision


class SampleCustodyTransferSchemaTests(unittest.TestCase):
    def test_pending_handover_blocks_sample_disposition(self):
        _validate_no_pending_custody_transfer(False)
        with self.assertRaises(HTTPException) as context:
            _validate_no_pending_custody_transfer(True)
        self.assertEqual(context.exception.status_code, 409)


    def test_open_reliability_study_blocks_custody_transfer_workflow(self):
        _validate_no_open_reliability_studies(["completed"])
        for status in ("planned", "in_progress", "paused"):
            with self.assertRaises(HTTPException) as context:
                _validate_no_open_reliability_studies([status])
            self.assertEqual(context.exception.status_code, 409)

    def test_first_transfer_can_establish_initial_location(self):
        _validate_custody_transfer_source(None, "Cabinet A")

    def test_transfer_source_must_match_recorded_location(self):
        _validate_custody_transfer_source(" Cabinet A ", "cabinet a")
        with self.assertRaises(HTTPException) as context:
            _validate_custody_transfer_source("Cabinet B", "Cabinet A")
        self.assertEqual(context.exception.status_code, 409)

    def test_transfer_requires_distinct_locations(self):
        with self.assertRaises(ValidationError):
            SampleCustodyTransferCreate(
                from_location="Cabinet A", to_location=" cabinet a ",
                recipient_user_id=2, dispatch_condition="Sealed ESD bag",
            )

    def test_boolean_recipient_id_is_rejected(self):
        with self.assertRaises(ValidationError):
            SampleCustodyTransferCreate(
                from_location="Cabinet A", to_location="Test Lab",
                recipient_user_id=True, dispatch_condition="Sealed ESD bag",
            )

    def test_transfer_trims_location_and_condition(self):
        payload = SampleCustodyTransferCreate(
            from_location=" Cabinet A ", to_location=" Test Lab ",
            recipient_user_id=2, dispatch_condition=" Sealed ESD bag ",
        )
        self.assertEqual(payload.from_location, "Cabinet A")
        self.assertEqual(payload.to_location, "Test Lab")
        self.assertEqual(payload.dispatch_condition, "Sealed ESD bag")

    def test_rejected_handover_requires_reason(self):
        with self.assertRaises(ValidationError):
            SampleCustodyTransferDecision(
                decision="rejected", received_condition="Seal broken",
            )
        with self.assertRaises(ValidationError):
            SampleCustodyTransferDecision(
                decision="rejected", received_condition="Seal broken",
                decision_notes="   ",
            )

    def test_accepted_handover_trims_received_condition_and_allows_optional_notes(self):
        payload = SampleCustodyTransferDecision(
            decision="accepted", received_condition="  Seal intact  ",
            decision_notes="   ",
        )
        self.assertEqual(payload.received_condition, "Seal intact")
        self.assertEqual(payload.decision_notes, "")

    def test_accepted_handover_requires_received_condition(self):
        with self.assertRaises(ValidationError):
            SampleCustodyTransferDecision(decision="accepted", received_condition="  ")


if __name__ == "__main__":
    unittest.main()



def test_custody_transfer_allows_only_one_complete_recipient_decision():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.core import SampleCustodyTransfer, _guard_sample_custody_transfer_update

    item = SampleCustodyTransfer(
        id=1, sample_id=7, from_location="Cabinet A", to_location="Test Lab",
        sender_user_id=11, recipient_user_id=12, status="pending",
        dispatch_condition="ESD sealed",
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.status = "accepted"
    item.received_condition = "Seal intact"
    item.confirmed_at = datetime.now(timezone.utc)
    _guard_sample_custody_transfer_update(None, None, item)


def test_custody_transfer_rejects_route_edits_and_second_decisions():
    from datetime import datetime, timezone
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.core import SampleCustodyTransfer, _guard_sample_custody_transfer_update

    item = SampleCustodyTransfer(
        id=1, sample_id=7, from_location="Cabinet A", to_location="Test Lab",
        sender_user_id=11, recipient_user_id=12, status="pending",
        dispatch_condition="ESD sealed",
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.status = "accepted"
    item.to_location = "Unapproved storage"
    item.received_condition = "Seal intact"
    item.confirmed_at = datetime.now(timezone.utc)
    with unittest.TestCase().assertRaisesRegex(ValueError, "route are immutable"):
        _guard_sample_custody_transfer_update(None, None, item)

    set_committed_value(item, "status", "accepted")
    item.status = "rejected"
    with unittest.TestCase().assertRaisesRegex(ValueError, "pending-to-accepted/rejected"):
        _guard_sample_custody_transfer_update(None, None, item)



class SampleCustodyRecipientEligibilityTests(unittest.TestCase):
    def test_only_designated_active_recipient_can_confirm_handover(self):
        _validate_custody_transfer_recipient(
            recipient_active=True, recipient_user_id=12, actor_id=12,
        )

    def test_non_recipient_cannot_confirm_handover(self):
        with self.assertRaises(HTTPException) as context:
            _validate_custody_transfer_recipient(
                recipient_active=True, recipient_user_id=12, actor_id=13,
            )
        self.assertEqual(context.exception.status_code, 403)

    def test_deactivated_recipient_cannot_accept_handover(self):
        with self.assertRaises(HTTPException) as context:
            _validate_custody_transfer_recipient(
                recipient_active=False, recipient_user_id=12, actor_id=12,
            )
        self.assertEqual(context.exception.status_code, 409)



def test_custody_transfer_model_rejects_timezone_naive_confirmation():
    from datetime import datetime
    from sqlalchemy.orm.attributes import set_committed_value
    from app.models.core import SampleCustodyTransfer, _guard_sample_custody_transfer_update

    item = SampleCustodyTransfer(
        id=2, sample_id=7, from_location="Cabinet A", to_location="Test Lab",
        sender_user_id=11, recipient_user_id=12, status="pending",
        dispatch_condition="ESD sealed",
    )
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    item.status = "accepted"
    item.received_condition = "Seal intact"
    item.confirmed_at = datetime(2026, 12, 10, 10, 0)
    with unittest.TestCase().assertRaisesRegex(ValueError, "timezone-aware"):
        _guard_sample_custody_transfer_update(None, None, item)
