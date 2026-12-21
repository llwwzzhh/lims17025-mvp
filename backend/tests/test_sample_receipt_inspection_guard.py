from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.models.core import _validate_sample_receipt_inspection_insert


class _SampleLookup:
    def mappings(self):
        return self

    def first(self):
        return {"quantity": 10, "status": "received", "receipt_status": "pending"}


class _Connection:
    def execute(self, *_args, **_kwargs):
        return _SampleLookup()


def _inspection(seal_condition):
    return SimpleNamespace(
        sample_id=1,
        reviewed_by=2,
        quantity_received=10,
        packaging_condition="intact",
        seal_condition=seal_condition,
        identification_match=True,
        decision="accepted",
        condition_notes=None,
        discrepancy_notes=None,
        reviewed_at=datetime.now(timezone.utc),
    )


@pytest.mark.parametrize("seal_condition", [None, "missing", "unknown", "broken"])
def test_accepted_sample_receipt_rejects_missing_or_unresolved_seal(seal_condition):
    with pytest.raises(ValueError, match="intact or explicitly not-applicable seal"):
        _validate_sample_receipt_inspection_insert(None, None, _inspection(seal_condition))


@pytest.mark.parametrize("seal_condition", ["intact", "not_applicable"])
def test_accepted_sample_receipt_allows_intact_or_explicitly_unsealed_packaging(seal_condition):
    _validate_sample_receipt_inspection_insert(None, _Connection(), _inspection(seal_condition))
