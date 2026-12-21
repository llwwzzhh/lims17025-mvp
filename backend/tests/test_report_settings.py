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
