"""Regression tests for IC failure-analysis case lifecycle protection."""

import unittest
from fastapi import HTTPException
import hashlib
import tempfile
from pathlib import Path
from types import SimpleNamespace
from datetime import datetime, timezone

from sqlalchemy.orm.attributes import set_committed_value

from app.models.semiconductor_quality import (
    ICFailureAnalysisCase,
    _block_failure_analysis_case_delete,
    _guard_failure_analysis_case_update,
)


class ICFailureAnalysisCaseGuardTests(unittest.TestCase):
    def test_fa_raw_data_evidence_requires_matching_values_and_source_file_digests(self):
        from app.api.semiconductor_quality import _validate_fa_raw_data_evidence_integrity
        from app.models.quality import _canonical_raw_data_digest

        values = {"leakage_current_uA": 0.42, "unit": "uA"}
        valid = SimpleNamespace(
            values=values,
            values_sha256=_canonical_raw_data_digest(values),
            source_filename="instrument-export.csv",
            source_sha256="a" * 64,
        )
        _validate_fa_raw_data_evidence_integrity(valid)

        invalid_cases = (
            SimpleNamespace(values=values, values_sha256=None, source_filename=None, source_sha256=None),
            SimpleNamespace(values=values, values_sha256="0" * 64, source_filename=None, source_sha256=None),
            SimpleNamespace(values=values, values_sha256=_canonical_raw_data_digest(values), source_filename="export.csv", source_sha256=None),
            SimpleNamespace(values=values, values_sha256=_canonical_raw_data_digest(values), source_filename="export.csv", source_sha256="bad"),
            SimpleNamespace(values=values, values_sha256=_canonical_raw_data_digest(values), source_filename="", source_sha256="a" * 64),
            SimpleNamespace(values={"value": float("nan")}, values_sha256="a" * 64, source_filename=None, source_sha256=None),
        )
        for record in invalid_cases:
            with self.subTest(record=record):
                with self.assertRaises(HTTPException):
                    _validate_fa_raw_data_evidence_integrity(record)

    def test_fa_evidence_rejects_duplicate_source_links(self):
        from app.api.semiconductor_quality import _validate_failure_case_evidence_not_duplicated

        existing = [
            SimpleNamespace(raw_data_record_id=41, document_version_id=None),
            SimpleNamespace(raw_data_record_id=None, document_version_id=52),
        ]
        _validate_failure_case_evidence_not_duplicated(existing, "raw_data_record_id", 42)
        _validate_failure_case_evidence_not_duplicated(existing, "document_version_id", 53)
        for key, source_id in (("raw_data_record_id", 41), ("document_version_id", 52)):
            with self.subTest(key=key, source_id=source_id):
                with self.assertRaises(HTTPException) as caught:
                    _validate_failure_case_evidence_not_duplicated(existing, key, source_id)
                self.assertEqual(caught.exception.status_code, 409)

    def test_fa_attachment_integrity_requires_exact_storage_key_size_and_digest(self):
        from app.api.semiconductor_quality import _failure_case_attachment_is_intact

        payload = b"%PDF-1.7\nFA evidence\n"
        digest = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / ("a" * 32)).write_bytes(payload)
            valid = SimpleNamespace(
                storage_key="a" * 32, size_bytes=len(payload), sha256=digest,
            )
            self.assertTrue(_failure_case_attachment_is_intact(valid, root))

            for changed in (
                {"size_bytes": len(payload) + 1},
                {"sha256": "0" * 64},
                {"storage_key": "../" + "a" * 29},
                {"storage_key": "b" * 32},
                {"size_bytes": True},
            ):
                with self.subTest(changed=changed):
                    candidate = SimpleNamespace(
                        storage_key="a" * 32, size_bytes=len(payload), sha256=digest,
                    )
                    for key, value in changed.items():
                        setattr(candidate, key, value)
                    self.assertFalse(_failure_case_attachment_is_intact(candidate, root))

    def make_case(self, status="open"):
        item = ICFailureAnalysisCase(
            id=31, case_number="FA-031", product_id=4, lot_id=5,
            unit_identifier="U-031", source_test_run_id=6,
            failure_symptom="Intermittent output degradation",
            failure_mode="Output drift", analysis_method="Electrical isolation",
            root_cause="Bond interface contamination",
            corrective_action="Update handling and cleaning controls",
            effectiveness_verification="Three verification lots passed",
            evidence_references=[], status=status, owner_user_id=7,
            created_by=8, created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
            closed_at=datetime(2026, 12, 3, tzinfo=timezone.utc) if status == "closed" else None,
        )
        for column in item.__table__.columns:
            set_committed_value(item, column.key, getattr(item, column.key))
        return item

    def test_case_identity_and_source_scope_are_immutable(self):
        for field, value in (
            ("case_number", "FA-032"), ("product_id", 99),
            ("lot_id", 99), ("unit_identifier", "U-999"),
            ("source_test_run_id", 99), ("failure_symptom", "changed"),
            ("created_by", 99),
        ):
            with self.subTest(field=field):
                item = self.make_case()
                setattr(item, field, value)
                with self.assertRaisesRegex(ValueError, "identity and source scope are immutable"):
                    _guard_failure_analysis_case_update(None, None, item)

    def test_open_case_investigation_fields_can_be_updated(self):
        item = self.make_case()
        item.root_cause = "Verified contamination at bond interface"
        _guard_failure_analysis_case_update(None, None, item)

    def test_closure_requires_complete_analysis_and_only_closure_fields(self):
        item = self.make_case()
        item.status = "closed"
        item.closed_at = datetime(2026, 12, 4, tzinfo=timezone.utc)
        _guard_failure_analysis_case_update(None, None, item)

        incomplete = self.make_case()
        incomplete.effectiveness_verification = ""
        set_committed_value(incomplete, "effectiveness_verification", "")
        incomplete.status = "closed"
        incomplete.closed_at = datetime(2026, 12, 4, tzinfo=timezone.utc)
        with self.assertRaisesRegex(ValueError, "complete analysis"):
            _guard_failure_analysis_case_update(None, None, incomplete)

    def test_closed_case_cannot_be_changed_or_reopened(self):
        item = self.make_case(status="closed")
        item.root_cause = "Changed after closure"
        with self.assertRaisesRegex(ValueError, "Closed ICFailureAnalysisCase records are immutable"):
            _guard_failure_analysis_case_update(None, None, item)

        reopened = self.make_case(status="closed")
        reopened.status = "open"
        with self.assertRaisesRegex(ValueError, "permits only open -> closed"):
            _guard_failure_analysis_case_update(None, None, reopened)

    def test_case_history_cannot_be_deleted(self):
        with self.assertRaisesRegex(ValueError, "history cannot be deleted"):
            _block_failure_analysis_case_delete(None, None, self.make_case())


if __name__ == "__main__":
    unittest.main()
