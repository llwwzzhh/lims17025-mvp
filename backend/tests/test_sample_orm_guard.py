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
