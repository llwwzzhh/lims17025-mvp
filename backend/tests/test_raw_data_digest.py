import math

import pytest
from fastapi import HTTPException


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
