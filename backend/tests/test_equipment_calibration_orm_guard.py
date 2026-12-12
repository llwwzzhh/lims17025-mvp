import pytest
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace

from app.models.core import (
    _validate_equipment_calibration_insert, _block_equipment_calibration_mutation,
    _validate_calibration_certificate_file_insert, _block_calibration_certificate_file_mutation,
)


class Result:
    def __init__(self, row): self.row = row
    def mappings(self): return self
    def first(self): return self.row


class Connection:
    def __init__(self, rows): self.rows = list(rows)
    def execute(self, *args, **kwargs): return Result(self.rows.pop(0))


def test_equipment_calibration_orm_insert_requires_valid_dates_and_equipment():
    now = datetime.now(timezone.utc)
    base = dict(
        equipment_id=4, certificate_number="CAL-2026-001",
        calibrated_at=now - timedelta(days=1), valid_until=now + timedelta(days=365),
        result="pass", certificate_reference="External certificate CAL-2026-001",
        recorded_by=9,
    )
    item = SimpleNamespace(**base)
    _validate_equipment_calibration_insert(None, Connection([{"id": 4}]), item)
    for field, value in (
        ("equipment_id", True), ("recorded_by", 0), ("certificate_number", " "),
        ("result", "conditional"), ("valid_until", now - timedelta(days=2)),
    ):
        with pytest.raises(ValueError):
            _validate_equipment_calibration_insert(
                None, Connection([{"id": 4}]), SimpleNamespace(**{**base, field: value})
            )


def test_equipment_calibration_orm_insert_normalizes_naive_dates_to_utc():
    base = dict(
        equipment_id=4, certificate_number="CAL-2026-002",
        calibrated_at=datetime(2026, 12, 1), valid_until=datetime(2027, 12, 1),
        result="limited", certificate_reference=None, recorded_by=9,
    )
    item = SimpleNamespace(**base)
    _validate_equipment_calibration_insert(None, Connection([{"id": 4}]), item)
    assert item.calibrated_at.tzinfo is timezone.utc
    assert item.valid_until.tzinfo is timezone.utc


def test_calibration_certificate_archive_orm_insert_requires_safe_pdf_digest():
    now = datetime.now(timezone.utc)
    base = dict(
        calibration_id=7, file_name="certificate.pdf", content_type="application/pdf",
        size_bytes=1024, sha256="A" * 64, storage_key="b" * 32,
        uploaded_by=9, uploaded_at=now,
    )
    item = SimpleNamespace(**base)
    _validate_calibration_certificate_file_insert(
        None, Connection([{"equipment_id": 4}, None]), item
    )
    assert item.sha256 == "a" * 64
    for field, value in (
        ("calibration_id", True), ("file_name", "../certificate.pdf"),
        ("content_type", "text/plain"), ("size_bytes", True),
        ("sha256", "bad"), ("storage_key", "../escape"),
        ("uploaded_at", datetime(2026, 12, 1)),
        ("uploaded_at", now + timedelta(days=1)),
        ("uploaded_at", "2026-12-12T00:00:00Z"),
    ):
        with pytest.raises(ValueError):
            _validate_calibration_certificate_file_insert(
                None, Connection([{"equipment_id": 4}, None]),
                SimpleNamespace(**{**base, field: value}),
            )


def test_calibration_records_and_archived_certificates_are_immutable():
    with pytest.raises(ValueError, match="immutable"):
        _block_equipment_calibration_mutation(None, None, SimpleNamespace())
    with pytest.raises(ValueError, match="immutable"):
        _block_calibration_certificate_file_mutation(None, None, SimpleNamespace())



def test_equipment_check_orm_insert_requires_traceable_result_and_existing_equipment():
    from app.models.core import _validate_equipment_check_insert, _block_equipment_check_mutation

    now = datetime.now(timezone.utc)
    base = dict(
        equipment_id=4, check_type="pre-use", checked_at=now,
        result="pass", observations="Visual inspection and functional checks completed.",
        performed_by=9, reviewed_by=None,
    )
    _validate_equipment_check_insert(None, Connection([{"id": 4}]), SimpleNamespace(**base))
    for field, value in (
        ("equipment_id", True), ("performed_by", 0), ("check_type", " "),
        ("result", "unknown"), ("reviewed_by", 10),
        ("checked_at", now + timedelta(days=1)),
    ):
        with pytest.raises(ValueError):
            _validate_equipment_check_insert(
                None, Connection([{"id": 4}]), SimpleNamespace(**{**base, field: value})
            )
    with pytest.raises(ValueError, match="immutable"):
        _block_equipment_check_mutation(None, None, SimpleNamespace())


def test_equipment_maintenance_orm_insert_requires_chronological_dates_and_existing_equipment():
    from app.models.core import _validate_equipment_maintenance_insert, _block_equipment_maintenance_mutation

    now = datetime.now(timezone.utc)
    base = dict(
        equipment_id=4, maintenance_type="preventive",
        description="Cleaned fixture, inspected wiring and verified safety interlocks.",
        performed_at=now - timedelta(days=1), next_due_at=now + timedelta(days=365),
        performed_by=9, created_at=now,
    )
    item = SimpleNamespace(**base)
    _validate_equipment_maintenance_insert(None, Connection([{"id": 4}]), item)
    naive = SimpleNamespace(**{**base, "performed_at": datetime(2026, 12, 1)})
    _validate_equipment_maintenance_insert(None, Connection([{"id": 4}]), naive)
    assert naive.performed_at.tzinfo is timezone.utc
    with pytest.raises(ValueError, match="follow the performed"):
        _validate_equipment_maintenance_insert(
            None, Connection([{"id": 4}]),
            SimpleNamespace(**{**base, "next_due_at": now - timedelta(days=2)})
        )
    with pytest.raises(ValueError, match="immutable"):
        _block_equipment_maintenance_mutation(None, None, SimpleNamespace())


def test_equipment_maintenance_orm_insert_rejects_missing_or_future_timestamps():
    from app.models.core import _validate_equipment_maintenance_insert

    now = datetime.now(timezone.utc)
    base = dict(
        equipment_id=4, maintenance_type="preventive",
        description="Cleaned fixture, inspected wiring and verified safety interlocks.",
        performed_at=now - timedelta(days=1), next_due_at=None,
        performed_by=9, created_at=now,
    )
    with pytest.raises(ValueError, match="performed_at is required"):
        _validate_equipment_maintenance_insert(
            None, Connection([{"id": 4}]), SimpleNamespace(**{**base, "performed_at": None})
        )
    with pytest.raises(ValueError, match="creation timestamp cannot be in the future"):
        _validate_equipment_maintenance_insert(
            None, Connection([{"id": 4}]),
            SimpleNamespace(**{**base, "created_at": now + timedelta(minutes=1)})
        )
    with pytest.raises(ValueError, match="next_due_at must be a datetime"):
        _validate_equipment_maintenance_insert(
            None, Connection([{"id": 4}]), SimpleNamespace(**{**base, "next_due_at": "2027-01-01"})
        )
