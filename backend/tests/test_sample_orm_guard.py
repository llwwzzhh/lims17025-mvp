import pytest
from datetime import datetime, timezone
from types import SimpleNamespace

from app.models.core import _validate_sample_insert, _block_sample_delete


class Result:
    def mappings(self): return self
    def first(self): return {"customer_id": 2, "review_status": "accepted"}


class Connection:
    def execute(self, *args, **kwargs): return Result()


def sample_payload(**changes):
    data = dict(
        sample_code="S-OPTO-001", customer_id=2, contract_id=3,
        manufacturer="IC Manufacturer", model="Optocoupler",
        lot_number="LOT-01", serial_number=None, quantity=20,
        condition_on_receipt="Sealed", receipt_status=None,
        current_location="Sample receiving", status=None,
        received_at=datetime.now(timezone.utc), created_by=7,
    )
    data.update(changes)
    return SimpleNamespace(**data)


def test_sample_orm_insert_requires_accepted_customer_contract_and_traceability():
    item = sample_payload()
    _validate_sample_insert(None, Connection(), item)
    assert item.status == "received"
    assert item.receipt_status == "pending"
    for field, value in (
        ("customer_id", True), ("contract_id", 0), ("created_by", False),
        ("sample_code", " "), ("model", " "), ("quantity", True),
        ("quantity", 0), ("received_at", datetime(2026, 12, 1)),
        ("status", "tested"), ("receipt_status", "accepted"),
    ):
        with pytest.raises(ValueError):
            _validate_sample_insert(None, Connection(), sample_payload(**{field: value}))


def test_sample_delete_is_blocked_as_traceability_root():
    with pytest.raises(ValueError, match="cannot be deleted"):
        _block_sample_delete(None, None, SimpleNamespace())



def test_sample_event_orm_insert_requires_supported_timeline_and_valid_actor():
    from app.models.core import _validate_sample_event_insert

    class EventResult:
        def mappings(self): return self
        def first(self): return {"created_by": 7}
    class EventConnection:
        def execute(self, *args, **kwargs): return EventResult()

    base = dict(
        sample_id=4, event_type="received", location="Receiving",
        notes="Sample registered.", actor_user_id=7,
        occurred_at=datetime.now(timezone.utc),
    )
    _validate_sample_event_insert(None, EventConnection(), SimpleNamespace(**base))
    for field, value in (
        ("sample_id", True), ("actor_user_id", 0),
        ("event_type", "unknown"), ("occurred_at", datetime(2026, 12, 1)),
    ):
        with pytest.raises(ValueError):
            _validate_sample_event_insert(
                None, EventConnection(), SimpleNamespace(**{**base, field: value})
            )
    with pytest.raises(ValueError, match="registrar"):
        _validate_sample_event_insert(
            None, EventConnection(), SimpleNamespace(**{**base, "actor_user_id": 8})
        )



def test_sample_receipt_inspection_orm_insert_requires_exact_quantity_and_satisfactory_receipt():
    from app.models.core import _validate_sample_receipt_inspection_insert

    class Result:
        def mappings(self): return self
        def first(self): return {"quantity": 20, "status": "received", "receipt_status": "pending"}
    class Connection:
        def execute(self, *args, **kwargs): return Result()

    base = dict(
        sample_id=4, quantity_received=20, packaging_condition="intact",
        seal_condition="intact", identification_match=True, decision="accepted",
        condition_notes="Packaging and seals intact.", discrepancy_notes=None,
        reviewed_by=7, reviewed_at=datetime.now(timezone.utc),
    )
    _validate_sample_receipt_inspection_insert(None, Connection(), SimpleNamespace(**base))
    for field, value in (
        ("quantity_received", True), ("quantity_received", 19),
        ("packaging_condition", "damaged"), ("identification_match", False),
        ("decision", "rejected"), ("discrepancy_notes", None),
        ("reviewed_at", datetime(2026, 12, 1)),
    ):
        with pytest.raises(ValueError):
            _validate_sample_receipt_inspection_insert(
                None, Connection(), SimpleNamespace(**{**base, field: value})
            )


def test_sample_custody_transfer_orm_insert_matches_location_and_requires_single_pending_handover():
    from app.models.core import _validate_sample_custody_transfer_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self, rows): self.rows = list(rows)
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    base = dict(
        sample_id=4, from_location="Storage A", to_location="Reliability Lab",
        sender_user_id=7, recipient_user_id=8, status=None,
        dispatch_condition="Sample container sealed and undamaged.",
        received_condition=None, decision_notes=None, confirmed_at=None,
        created_at=datetime.now(timezone.utc),
    )
    item = SimpleNamespace(**base)
    _validate_sample_custody_transfer_insert(
        None, Connection([
            {"current_location": "Storage A", "status": "in_testing", "receipt_status": "accepted"},
            None,
        ]), item,
    )
    assert item.status == "pending"

    with pytest.raises(ValueError, match="source must match"):
        _validate_sample_custody_transfer_insert(
            None, Connection([
                {"current_location": "Storage B", "status": "in_testing", "receipt_status": "accepted"},
            ]), SimpleNamespace(**base)
        )
    with pytest.raises(ValueError, match="already has a pending"):
        _validate_sample_custody_transfer_insert(
            None, Connection([
                {"current_location": None, "status": "received", "receipt_status": "accepted"},
                {"id": 91},
            ]), SimpleNamespace(**base)
        )
