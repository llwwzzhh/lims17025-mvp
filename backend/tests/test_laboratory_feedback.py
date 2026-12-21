from fastapi import HTTPException
import pytest

from app.api.laboratory_feedback import _validate_feedback_transition, _validate_screenshot


def test_feedback_transition_requires_resolution_reason_and_enforces_flow():
    _validate_feedback_transition("submitted", "triaged", None)
    with pytest.raises(HTTPException) as invalid:
        _validate_feedback_transition("submitted", "resolved", "resolved without review")
    assert invalid.value.status_code == 409
    with pytest.raises(HTTPException) as missing_reason:
        _validate_feedback_transition("in_progress", "resolved", "short")
    assert missing_reason.value.status_code == 422
    _validate_feedback_transition("in_progress", "resolved", "verified fix and regression evidence")
    _validate_feedback_transition("resolved", "in_progress", "reopened after regression found")


def test_feedback_screenshot_requires_matching_signature_type_and_filename():
    png = b"\x89PNG\r\n\x1a\n" + b"test-payload"
    assert _validate_screenshot("capture.png", "image/png", png) == ".png"
    jpeg = b"\xff\xd8\xff" + b"test-payload"
    assert _validate_screenshot("capture.jpeg", "image/jpeg", jpeg) == ".jpeg"
    with pytest.raises(HTTPException):
        _validate_screenshot("capture.png", "image/jpeg", png)
    with pytest.raises(HTTPException):
        _validate_screenshot("../capture.png", "image/png", png)
    with pytest.raises(HTTPException):
        _validate_screenshot("capture.svg", "image/svg+xml", b"<svg/>")


def test_feedback_screenshot_rejects_empty_and_oversized_payloads():
    with pytest.raises(HTTPException):
        _validate_screenshot("capture.png", "image/png", b"")
    with pytest.raises(HTTPException) as oversized:
        _validate_screenshot("capture.png", "image/png", b"\x89PNG\r\n\x1a\n" + b"x" * (10 * 1024 * 1024))
    assert oversized.value.status_code == 413
