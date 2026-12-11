import pytest
from datetime import datetime, timezone, timedelta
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
        ("decision", "rejected"),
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



def test_sample_aliquot_orm_insert_requires_approved_method_and_quantity_capacity():
    from app.models.core import _validate_sample_aliquot_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self, rows): self.rows = list(rows)
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    def rows(allocated=20):
        return [
            {"quantity": 100, "receipt_status": "accepted", "status": "received"},
            {"allocated": allocated},
            {"status": "active", "current_version": "A", "version_status": "approved",
             "created_by": 7, "approved_by": 8, "approved_at": datetime.now(timezone.utc)},
            None, None, None,
        ]

    base = dict(
        sample_id=4, aliquot_code="ALQ-001", quantity=30, unit="pcs",
        purpose="Reliability test sample preparation.",
        preparation_method_document_id=9, preparation_method_version="A",
        preparation_condition="Clean bench preparation with ESD controls.",
        storage_location="ESD cabinet A", status=None, prepared_by=7,
        prepared_at=datetime.now(timezone.utc), approved_by=None, approved_at=None,
    )
    item = SimpleNamespace(**base)
    _validate_sample_aliquot_insert(None, Connection(rows()), item)
    assert item.status == "draft"
    with pytest.raises(ValueError, match="remaining declared"):
        _validate_sample_aliquot_insert(None, Connection(rows(allocated=80)), SimpleNamespace(**base))
    with pytest.raises(ValueError, match="positive integer"):
        _validate_sample_aliquot_insert(None, object(), SimpleNamespace(**{**base, "quantity": True}))


def test_sample_aliquot_orm_insert_rejects_unapproved_method_or_open_lifecycle_reservation():
    from app.models.core import _validate_sample_aliquot_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self, rows): self.rows = list(rows)
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    base = dict(
        sample_id=4, aliquot_code="ALQ-002", quantity=10, unit="pcs",
        purpose="Final electrical test sample.",
        preparation_method_document_id=9, preparation_method_version="A",
        preparation_condition="ESD controlled preparation.",
        storage_location="ESD cabinet B", status="draft", prepared_by=7,
        prepared_at=datetime.now(timezone.utc), approved_by=None, approved_at=None,
    )
    prefix = [
        {"quantity": 100, "receipt_status": "accepted", "status": "received"},
        {"allocated": 0},
    ]
    bad_method = {
        "status": "active", "current_version": "A", "version_status": "approved",
        "created_by": 7, "approved_by": 7, "approved_at": datetime.now(timezone.utc),
    }
    with pytest.raises(ValueError, match="independently approved"):
        _validate_sample_aliquot_insert(
            None, Connection(prefix + [bad_method]), SimpleNamespace(**base)
        )



def test_sample_retention_plan_orm_insert_requires_accepted_sample_and_sequential_revision():
    from app.models.core import _validate_sample_retention_plan_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self, rows): self.rows = list(rows)
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    created = datetime.now(timezone.utc)
    base = dict(
        sample_id=4, aliquot_id=None, revision=1,
        retention_until=created + timedelta(days=365),
        storage_location="Controlled ESD cabinet A",
        storage_conditions="Dry, temperature controlled, ESD protected.",
        responsible_user_id=8, change_reason="Initial retention plan for qualification samples.",
        status=None, created_by=7, created_at=created,
        approved_by=None, approved_at=None, release_requested_by=None,
        release_requested_at=None, release_request_reason=None,
        release_request_evidence=None, released_by=None, released_at=None,
        release_approval_evidence=None,
    )
    item = SimpleNamespace(**base)
    _validate_sample_retention_plan_insert(
        None,
        Connection([
            {"receipt_status": "accepted", "status": "received"},
            {"max_revision": 0, "draft_count": 0, "pending_release_count": 0},
        ]),
        item,
    )
    assert item.status == "draft"
    with pytest.raises(ValueError, match="sequential revision"):
        _validate_sample_retention_plan_insert(
            None,
            Connection([
                {"receipt_status": "accepted", "status": "received"},
                {"max_revision": 1, "draft_count": 0, "pending_release_count": 0},
            ]),
            SimpleNamespace(**{**base, "revision": 1}),
        )
    with pytest.raises(ValueError, match="pending"):
        _validate_sample_retention_plan_insert(
            None,
            Connection([
                {"receipt_status": "accepted", "status": "received"},
                {"max_revision": 1, "draft_count": 1, "pending_release_count": 0},
            ]),
            SimpleNamespace(**{**base, "revision": 2}),
        )



def test_sample_disposition_orm_insert_requires_customer_authorization_and_independent_destruction_witness():
    from app.models.core import _validate_sample_disposition_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self, rows): self.rows = list(rows)
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    now = datetime.now(timezone.utc)
    base = dict(
        sample_id=4, aliquot_id=None, action="return_to_customer",
        reason="Customer requested return after testing.",
        customer_authorization_reference="CUS-AUTH-001",
        disposition_method=None, customer_recipient_name="Customer Quality Manager",
        witness_user_id=None, status=None, requested_by=7, requested_at=now,
        approved_by=None, approved_at=None, completed_by=None, completed_at=None,
        completion_evidence=None, rejected_by=None, rejected_at=None, rejection_reason=None,
    )
    item = SimpleNamespace(**base)
    _validate_sample_disposition_insert(
        None,
        Connection([
            {"receipt_status": "accepted", "status": "received"},
            None, None, None, None,
        ]),
        item,
    )
    assert item.status == "requested"

    destroy = {
        **base, "action": "destroy", "customer_recipient_name": None,
        "disposition_method": "Certified destruction by approved waste contractor.",
        "witness_user_id": 7,
    }
    with pytest.raises(ValueError, match="independent witness"):
        _validate_sample_disposition_insert(
            None, object(), SimpleNamespace(**destroy)
        )
    destroy["witness_user_id"] = 8
    _validate_sample_disposition_insert(
        None,
        Connection([
            {"receipt_status": "accepted", "status": "received"},
            None, {"is_active": True}, None, None, None,
        ]),
        SimpleNamespace(**destroy),
    )


def test_sample_disposition_orm_insert_rejects_active_retention_reservation():
    from app.models.core import _validate_sample_disposition_insert

    class Result:
        def __init__(self, row): self.row = row
        def mappings(self): return self
        def first(self): return self.row
    class Connection:
        def __init__(self): self.rows = [
            {"receipt_status": "accepted", "status": "received"},
            {"id": 91},
        ]
        def execute(self, *args, **kwargs): return Result(self.rows.pop(0))

    base = dict(
        sample_id=4, aliquot_id=None, action="return_to_customer",
        reason="Customer requested return.", customer_authorization_reference="AUTH-1",
        disposition_method=None, customer_recipient_name="Customer contact",
        witness_user_id=None, status="requested", requested_by=7,
        requested_at=datetime.now(timezone.utc), approved_by=None, approved_at=None,
        completed_by=None, completed_at=None, completion_evidence=None,
        rejected_by=None, rejected_at=None, rejection_reason=None,
    )
    with pytest.raises(ValueError, match="retention plan"):
        _validate_sample_disposition_insert(None, Connection(), SimpleNamespace(**base))
