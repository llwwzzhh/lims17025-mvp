"""Boolean coercion guards for semiconductor product and traceability schemas."""
import pytest
from pydantic import ValidationError

from app.schemas_semiconductor import (
    ICProductCreate, ICLotCreate, ICTestProgramCreate,
    ICTestRunCreate, ICTestResultCreate,
)


def test_semiconductor_product_rejects_boolean_wafer_size():
    base = dict(product_code="OPTO-01", product_name="Optocoupler", device_family="Optocoupler")
    assert ICProductCreate(**(base | {"wafer_size_mm": 150})).wafer_size_mm == 150
    with pytest.raises(ValidationError):
        ICProductCreate(**(base | {"wafer_size_mm": True}))


def test_semiconductor_lot_rejects_boolean_product_and_quantity():
    base = dict(lot_number="LOT-01", product_id=1, sample_stage="package", quantity=20)
    assert ICLotCreate(**base).quantity == 20
    for field in ("product_id", "quantity"):
        with pytest.raises(ValidationError):
            ICLotCreate(**(base | {field: True}))


def test_semiconductor_program_rejects_boolean_method_and_product_ids():
    base = dict(
        program_code="PROG-01", product_id=1, revision="A",
        test_stage="electrical", method_document_id=2, method_version="A",
        test_limits={"CTR": {"min": 50}},
    )
    assert ICTestProgramCreate(**base).method_document_id == 2
    for field in ("product_id", "method_document_id"):
        with pytest.raises(ValidationError):
            ICTestProgramCreate(**(base | {field: True}))


def test_semiconductor_run_rejects_boolean_traceability_ids():
    base = dict(run_number="RUN-01", lot_id=1, program_id=2)
    assert ICTestRunCreate(**base).program_id == 2
    for field in ("lot_id", "program_id", "tester_equipment_id", "handler_or_prober_id", "loadboard_or_probecard_id"):
        with pytest.raises(ValidationError):
            ICTestRunCreate(**(base | {field: True}))


def test_semiconductor_result_rejects_boolean_site_and_coordinates():
    base = dict(unit_identifier="U-01", overall_result="pass")
    assert ICTestResultCreate(**(base | {"site_number": 1})).site_number == 1
    for field in ("site_number", "x_coordinate", "y_coordinate"):
        with pytest.raises(ValidationError):
            ICTestResultCreate(**(base | {field: True}))
