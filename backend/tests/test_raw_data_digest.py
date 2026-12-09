import pytest
from types import SimpleNamespace


def test_raw_values_digest_is_stable_across_mapping_key_order():
    from app.api.quality import _raw_values_sha256

    first = {"voltage": 1.25, "current": 0.003, "metadata": {"operator": "检验员A", "unit": "V"}}
    reordered = {"metadata": {"unit": "V", "operator": "检验员A"}, "current": 0.003, "voltage": 1.25}
    assert _raw_values_sha256(first) == _raw_values_sha256(reordered)


@pytest.mark.parametrize("invalid", [float("nan"), float("inf"), float("-inf")])
def test_raw_values_digest_rejects_non_finite_measurements(invalid):
    from app.api.quality import _raw_values_sha256

    with pytest.raises(ValueError):
        _raw_values_sha256({"measurement": invalid})


def test_raw_values_digest_changes_when_measurement_changes():
    from app.api.quality import _raw_values_sha256

    original = {"forward_voltage": 1.18, "reverse_current": 0.000002}
    changed = {"forward_voltage": 1.19, "reverse_current": 0.000002}
    assert _raw_values_sha256(original) != _raw_values_sha256(changed)


def test_raw_values_digest_preserves_numeric_representation():
    from app.api.quality import _raw_values_sha256

    assert _raw_values_sha256({"value": 1}) != _raw_values_sha256({"value": 1.0})


def test_raw_data_integrity_result_classifies_legacy_unsealed_record():
    from app.api.quality import _raw_data_integrity_result

    result = _raw_data_integrity_result(
        SimpleNamespace(id=21, values={"voltage": 1.2}, values_sha256=None)
    )
    assert result == {
        "record_id": 21,
        "status": "legacy_unsealed",
        "stored_sha256": None,
        "calculated_sha256": None,
    }


def test_raw_data_integrity_result_detects_tampered_record():
    from app.api.quality import _raw_data_integrity_result, _raw_values_sha256

    original = {"voltage": 1.2}
    result = _raw_data_integrity_result(
        SimpleNamespace(
            id=22,
            values={"voltage": 1.3},
            values_sha256=_raw_values_sha256(original),
        )
    )
    assert result["status"] == "mismatch"
    assert result["record_id"] == 22


def test_raw_data_integrity_result_verifies_matching_record():
    from app.api.quality import _raw_data_integrity_result, _raw_values_sha256

    values = {"voltage": 1.2}
    result = _raw_data_integrity_result(
        SimpleNamespace(
            id=23, values=values, values_sha256=_raw_values_sha256(values)
        )
    )
    assert result["status"] == "verified"
