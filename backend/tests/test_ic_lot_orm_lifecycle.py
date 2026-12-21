import pytest
from datetime import datetime, timezone
from sqlalchemy.orm.attributes import set_committed_value
from app.models.semiconductor import ICLot, _guard_ic_lot_update


class Result:
    def __init__(self, row): self.row = row
    def mappings(self): return self
    def first(self): return self.row


class Connection:
    def __init__(self, row): self.row = row
    def execute(self, *args, **kwargs): return Result(self.row)


def make_lot(status="received", **values):
    base = dict(
        id=21, lot_number="LOT-OPTO-021", product_id=1,
        wafer_lot="W-01", assembly_lot="A-01", wafer_id="WAFER-01",
        sample_stage="package", quantity=100,
        received_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        status=status, traceability_data={"wafer_lot": "W-01"},
        hold_previous_status=None, hold_reason=None, hold_nc_id=None,
        held_by=None, held_at=None, release_reason=None, released_by=None,
        released_at=None, quality_release_reason=None, quality_released_by=None,
        quality_released_at=None, created_by=10,
    )
    base.update(values)
    item = ICLot(**base)
    for column in item.__table__.columns:
        set_committed_value(item, column.key, getattr(item, column.key))
    return item


def test_ic_lot_hold_requires_open_nonconformity_linked_to_same_lot():
    item = make_lot()
    item.status = "hold"
    item.hold_previous_status = "received"
    item.hold_reason = "Electrical failure requires containment."
    item.hold_nc_id = 90
    item.held_by = 11
    item.held_at = datetime(2026, 12, 10, tzinfo=timezone.utc)
    _guard_ic_lot_update(
        None, Connection({"status": "open", "test_lot_id": 21, "reliability_lot_id": None}), item
    )
    with pytest.raises(ValueError, match="same lot"):
        _guard_ic_lot_update(
            None, Connection({"status": "open", "test_lot_id": 22, "reliability_lot_id": None}), item
        )


def test_ic_lot_hold_release_requires_closed_issue_and_independent_approver():
    item = make_lot(
        status="hold", hold_previous_status="tested", hold_reason="Containment",
        hold_nc_id=90, held_by=11, held_at=datetime(2026, 12, 9, tzinfo=timezone.utc),
    )
    item.status = "tested"
    item.release_reason = "Linked nonconformity closed and remaining issues reconciled."
    item.released_by = 13
    item.released_at = datetime(2026, 12, 10, tzinfo=timezone.utc)
    _guard_ic_lot_update(
        None, Connection({"status": "closed", "created_by": 11, "closed_by": 12}), item
    )
    with pytest.raises(ValueError, match="independent"):
        item.released_by = 12
        _guard_ic_lot_update(
            None, Connection({"status": "closed", "created_by": 11, "closed_by": 12}), item
        )


def test_ic_lot_final_quality_release_requires_independent_reason_and_timestamp():
    item = make_lot(status="tested")
    item.status = "released"
    item.quality_release_reason = "Approved sampling plan and all linked quality issues verified."
    item.quality_released_by = 13
    item.quality_released_at = datetime(2026, 12, 10, tzinfo=timezone.utc)
    _guard_ic_lot_update(None, None, item)
    item.quality_released_by = item.created_by
    with pytest.raises(ValueError, match="creator"):
        _guard_ic_lot_update(None, None, item)


def test_ic_lot_traceability_cannot_be_rewritten():
    item = make_lot()
    item.traceability_data = {"wafer_lot": "ALTERED"}
    with pytest.raises(ValueError, match="immutable"):
        _guard_ic_lot_update(None, None, item)
