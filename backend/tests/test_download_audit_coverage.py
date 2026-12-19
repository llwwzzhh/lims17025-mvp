"""Regression coverage for audited evidence and raw-source downloads."""

import ast
from pathlib import Path


API_ROOT = Path(__file__).resolve().parents[1] / "app" / "api"


def _function(path: str, name: str) -> ast.AsyncFunctionDef:
    tree = ast.parse((API_ROOT / path).read_text(encoding="utf-8"))
    return next(
        node for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef) and node.name == name
    )


def _call_lines(function: ast.AsyncFunctionDef, call_name: str) -> list[int]:
    return sorted(
        node.lineno for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and ((isinstance(node.func, ast.Name) and node.func.id == call_name)
             or (isinstance(node.func, ast.Attribute) and node.func.attr == call_name))
    )


def test_fa_attachment_download_is_audited_after_integrity_verification():
    function = _function("semiconductor_quality.py", "download_failure_case_attachment")
    lines = _call_lines(function, "write_audit")
    assert len(lines) == 1
    assert _call_lines(function, "_failure_case_attachment_is_intact")[0] < lines[0]
    assert _call_lines(function, "FileResponse")[0] > lines[0]
    assert any(arg.arg == "actor" for arg in function.args.args)


def test_nonconformity_evidence_download_is_audited_after_hash_verification():
    function = _function("quality.py", "download_nonconformity_evidence")
    lines = _call_lines(function, "write_audit")
    assert len(lines) == 1
    integrity_lines = _call_lines(function, "hexdigest")
    assert integrity_lines and integrity_lines[0] < lines[0]
    source = (API_ROOT / "quality.py").read_text(encoding="utf-8")
    assert "action=\"nonconformity.evidence.download\"" in ast.get_source_segment(source, function)
    assert function.lineno < lines[0] < _call_lines(function, "FileResponse")[0]
    assert any(arg.arg == "actor" for arg in function.args.args)


def test_reliability_raw_import_download_is_audited_after_sha256_verification():
    function = _function("laboratory_reliability.py", "download_laboratory_reliability_import_source")
    lines = _call_lines(function, "write_audit")
    assert len(lines) == 1
    integrity_lines = [
        node.lineno for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "hexdigest"
    ]
    assert integrity_lines and integrity_lines[0] < lines[0]
    assert _call_lines(function, "Response")[0] > lines[0]
    assert any(arg.arg == "actor" for arg in function.args.args)

def test_external_result_file_download_audits_verified_file_metadata():
    function = _function("external_test_results.py", "download_external_test_result_file")
    source = (API_ROOT / "external_test_results.py").read_text(encoding="utf-8")
    segment = ast.get_source_segment(source, function)
    assert _call_lines(function, "verify_external_report_file_integrity")[0] < _call_lines(function, "write_audit")[0]
    assert _call_lines(function, "write_audit")[0] < _call_lines(function, "FileResponse")[0]
    for field in ("filename", "content_type", "size_bytes", "sha256"):
        assert f'"{field}"' in segment


def test_calibration_certificate_download_audits_verified_file_metadata():
    function = _function("equipment.py", "download_calibration_certificate")
    source = (API_ROOT / "equipment.py").read_text(encoding="utf-8")
    segment = ast.get_source_segment(source, function)
    assert _call_lines(function, "_verify_calibration_certificate_file")[0] < _call_lines(function, "write_audit")[0]
    assert _call_lines(function, "write_audit")[0] < _call_lines(function, "FileResponse")[0]
    for field in ("equipment_id", "calibration_id", "filename", "content_type", "size_bytes", "sha256"):
        assert f'"{field}"' in segment

def test_controlled_document_archive_download_audits_file_identity():
    function = _function("core.py", "download_document_version_file")
    source = (API_ROOT / "core.py").read_text(encoding="utf-8")
    segment = ast.get_source_segment(source, function)
    assert _call_lines(function, "_verify_document_version_archive")[0] < _call_lines(function, "write_audit")[0]
    assert _call_lines(function, "write_audit")[0] < _call_lines(function, "FileResponse")[0]
    for field in ("document_id", "version_id", "filename", "media_type", "sha256"):
        assert f'"{field}"' in segment


def test_pt_ilc_evidence_download_audits_file_identity():
    function = _function("laboratory_proficiency_testing.py", "download_ptilc_evidence_file")
    source = (API_ROOT / "laboratory_proficiency_testing.py").read_text(encoding="utf-8")
    segment = ast.get_source_segment(source, function)
    assert _call_lines(function, "_verify_ptilc_evidence_file")[0] < _call_lines(function, "write_audit")[0]
    assert _call_lines(function, "write_audit")[0] < _call_lines(function, "FileResponse")[0]
    for field in ("program_id", "filename", "content_type", "size_bytes", "sha256"):
        assert f'"{field}"' in segment

def test_opto_import_original_export_download_is_audited_after_sha256_verification():
    function = _function("laboratory_opto_imports.py", "download_original_export")
    source = (API_ROOT / "laboratory_opto_imports.py").read_text(encoding="utf-8")
    segment = ast.get_source_segment(source, function)
    assert _call_lines(function, "_verified_source_content")[0] < _call_lines(function, "write_audit")[0]
    assert _call_lines(function, "write_audit")[0] < _call_lines(function, "Response")[0]
    assert 'action="laboratory.opto_import.source.download"' in segment
    details = next(
        node for node in ast.parse(source).body
        if isinstance(node, ast.FunctionDef)
        and node.name == "_opto_import_source_download_audit_details"
    )
    details_source = ast.get_source_segment(source, details)
    for field in (
        "filename", "file_format", "content_type", "file_size", "sha256",
        "sample_id", "product_id", "equipment_id", "method_document_id",
        "method_version", "specification_revision", "template_id",
        "row_count", "valid_count", "invalid_count", "status",
    ):
        assert f'"{field}"' in details_source


def test_opto_report_delivery_pdf_download_is_audited_after_artifact_verification():
    function = _function("laboratory_opto_reports.py", "download_issued_delivery_pdf")
    source = (API_ROOT / "laboratory_opto_reports.py").read_text(encoding="utf-8")
    segment = ast.get_source_segment(source, function)
    assert _call_lines(function, "_verified_delivery_artifact")[0] < _call_lines(function, "write_audit")[0]
    assert _call_lines(function, "write_audit")[0] < _call_lines(function, "Response")[0]
    assert 'action="laboratory.optocoupler_report.delivery_pdf.download"' in segment
    for field in ("report_id", "report_code", "version", "artifact_id", "snapshot_sha256", "pdf_sha256"):
        assert f'"{field}"' in segment

