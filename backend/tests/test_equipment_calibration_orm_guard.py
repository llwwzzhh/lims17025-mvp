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
