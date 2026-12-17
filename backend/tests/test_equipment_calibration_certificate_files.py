import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from app.api.equipment import _verify_calibration_certificate_file
from app.models.core import (
    EquipmentCalibrationCertificateFile,
    _block_equipment_evidence_update,
    _block_equipment_evidence_delete,
)


class EquipmentCalibrationCertificateFileTests(unittest.TestCase):
    def test_verified_pdf_archive_requires_matching_size_and_sha256(self):
        payload = b"%PDF-1.7\ncalibration certificate"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "stored-pdf").write_bytes(payload)
            item = SimpleNamespace(
                storage_key="stored-pdf",
                size_bytes=len(payload),
                sha256=hashlib.sha256(payload).hexdigest(),
            )
            self.assertTrue(_verify_calibration_certificate_file(item=item, storage_root=root))
            item.size_bytes += 1
            self.assertFalse(_verify_calibration_certificate_file(item=item, storage_root=root))
            item.size_bytes = len(payload)
            item.sha256 = "0" * 64
            self.assertFalse(_verify_calibration_certificate_file(item=item, storage_root=root))

    def test_archive_rejects_missing_files_and_path_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            outside = root.parent / "outside-certificate"
            item = SimpleNamespace(storage_key="../outside-certificate", size_bytes=10, sha256="a" * 64)
            self.assertFalse(_verify_calibration_certificate_file(item=item, storage_root=root))
            item.storage_key = "missing"
            self.assertFalse(_verify_calibration_certificate_file(item=item, storage_root=root))

    def test_certificate_archive_metadata_is_append_only(self):
        item = EquipmentCalibrationCertificateFile()
        with self.assertRaisesRegex(ValueError, "append-only equipment evidence"):
            _block_equipment_evidence_update(None, None, item)
        with self.assertRaisesRegex(ValueError, "cannot be deleted"):
            _block_equipment_evidence_delete(None, None, item)


    def test_archive_rejects_symlink_escape_outside_storage_root(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            root = base / "archive"
            root.mkdir()
            outside = base / "outside.pdf"
            payload = b"%PDF-1.7\\nexternal certificate"
            outside.write_bytes(payload)
            link = root / "linked-certificate"
            try:
                link.symlink_to(outside)
            except (OSError, NotImplementedError):
                self.skipTest("Symlinks are not available on this platform")
            item = SimpleNamespace(
                storage_key="linked-certificate",
                size_bytes=len(payload),
                sha256=hashlib.sha256(payload).hexdigest(),
            )
            self.assertFalse(
                _verify_calibration_certificate_file(item=item, storage_root=root)
            )


if __name__ == "__main__":
    unittest.main()
