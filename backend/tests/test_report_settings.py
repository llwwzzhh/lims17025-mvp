from datetime import datetime, timezone
import pytest
from pydantic import ValidationError

from app.schemas_report_settings import LaboratoryReportSettingsUpdate, validate_report_code_pattern
from app.api.report_settings import _format_report_code


def test_report_code_pattern_requires_one_sequence_and_only_known_tokens():
    assert validate_report_code_pattern("{prefix}-{YYYY}-{sequence:04d}") == "{prefix}-{YYYY}-{sequence:04d}"
    for value in ("{prefix}-{YYYY}", "{prefix}-{sequence}-{sequence}", "{unknown}-{sequence}", "{prefix}-{sequence:99d}"):
        with pytest.raises(ValueError):
            validate_report_code_pattern(value)


def test_report_code_pattern_formats_expected_sequence_and_date():
    at = datetime(2026, 12, 21, tzinfo=timezone.utc)
    assert _format_report_code("{prefix}-{YYYY}{MM}-{sequence:04d}", "LAB", 27, at) == "LAB-202612-0027"


def test_report_settings_default_accreditation_placeholder_is_off():
    settings = LaboratoryReportSettingsUpdate()
    assert settings.accreditation_mark_placeholder_enabled is False


def test_report_settings_normalizes_prefix_and_rejects_invalid_prefix():
    assert LaboratoryReportSettingsUpdate(report_code_prefix="lab-01").report_code_prefix == "LAB-01"
    with pytest.raises(ValidationError):
        LaboratoryReportSettingsUpdate(report_code_prefix="LAB/01")



def test_report_pdf_template_renders_configured_identity_and_accreditation_placeholder():
    from app.report_templates import report_identity_flowables

    rows = report_identity_flowables({
        "laboratory_name": "Example Independent Lab",
        "laboratory_address": "Test address",
        "contact_phone": "000-000",
        "contact_email": "lab@example.invalid",
        "signer_name": "Authorized Signer",
        "signer_title": "Quality Manager",
        "signer_contact": "signer@example.invalid",
        "accreditation_mark_placeholder_enabled": True,
    }, __import__("reportlab.lib.styles", fromlist=["getSampleStyleSheet"]).getSampleStyleSheet()["BodyText"])
    text = " ".join(item.getPlainText() for item in rows if hasattr(item, "getPlainText"))
    assert "Example Independent Lab" in text
    assert "Test address" in text
    assert "Authorized Signer" in text
    assert "不含认可标志" in text
    assert "严禁使用" in text


def test_report_pdf_page_callback_draws_configured_header_footer_and_page_number():
    from app.report_templates import report_page_callback

    class Canvas:
        def __init__(self):
            self.drawn = []
        def saveState(self): pass
        def restoreState(self): pass
        def setFont(self, *args): pass
        def drawString(self, *args): self.drawn.append(args[-1])
        def drawRightString(self, *args): self.drawn.append(args[-1])

    class Document:
        pagesize = (595, 842)
        leftMargin = 30
        rightMargin = 30
        page = 2

    canvas = Canvas()
    report_page_callback({"header_text": "CONTROLLED HEADER", "footer_text": "CONTROLLED FOOTER"})(canvas, Document())
    assert "CONTROLLED HEADER" in canvas.drawn
    assert "CONTROLLED FOOTER" in canvas.drawn
    assert "第 2 页" in canvas.drawn
