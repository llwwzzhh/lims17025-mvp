from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy.orm.attributes import set_committed_value

from app.models.optocoupler import (
    LaboratoryOptocouplerReportTemplate,
    _guard_report_template_update,
    _validate_report_template_insert,
)


def _template(**overrides):
    values = {
        "template_code": "OPTO_CUSTOM",
        "version": 1,
        "name": "Optocoupler report",
        "status": "draft",
        "config": {
            "title": "光电耦合器检测报告",
            "page_size": "A4",
            "orientation": "landscape",
            "show_scope_assessment": True,
            "show_quality_checklist": True,
            "show_import_traceability": True,
        },
        "include_accreditation_mark_placeholder": False,
        "created_by": 10,
        "created_at": datetime.now(timezone.utc),
        "activated_by": None,
        "activated_at": None,
        "retired_by": None,
        "retired_at": None,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_report_template_insert_validates_layout_and_defaults_placeholder_off():
    item = _template()
    _validate_report_template_insert(None, None, item)
    assert item.status == "draft"
    assert item.include_accreditation_mark_placeholder is False

    with pytest.raises(ValueError, match="unsupported presentation fields"):
        _validate_report_template_insert(None, None, _template(config={"raw_html": "<img>"}))
    with pytest.raises(ValueError, match="Only A4"):
        _validate_report_template_insert(None, None, _template(config={"page_size": "A3"}))


def test_report_template_activation_requires_independent_timezone_aware_provenance():
    def draft():
        item = LaboratoryOptocouplerReportTemplate()
        values = {
            "status": "draft", "created_by": 10, "template_code": "OPTO_CUSTOM",
            "version": 1, "name": "Optocoupler report", "config": {"page_size": "A4"},
            "include_accreditation_mark_placeholder": False,
            "activated_by": None, "activated_at": None,
            "retired_by": None, "retired_at": None,
        }
        for key, value in values.items():
            set_committed_value(item, key, value)
        return item

    item = draft()
    item.status = "active"
    item.activated_by = 11
    item.activated_at = datetime.now(timezone.utc)
    _guard_report_template_update(None, None, item)

    for actor, activated_at in (
        (10, datetime.now(timezone.utc)),
        (11, datetime.now()),
        (11, datetime.now(timezone.utc) + timedelta(minutes=1)),
    ):
        item = draft()
        item.status = "active"
        item.activated_by = actor
        item.activated_at = activated_at
        with pytest.raises(ValueError, match="independent, timezone-aware provenance"):
            _guard_report_template_update(None, None, item)


def test_report_template_snapshot_is_versioned_and_never_claims_accreditation():
    from app.api.laboratory_opto_reports import _report_template_snapshot

    template = _template(id=7, include_accreditation_mark_placeholder=False)
    snapshot = _report_template_snapshot(template)
    assert snapshot["template_code"] == "OPTO_CUSTOM"
    assert snapshot["version"] == 1
    assert snapshot["include_accreditation_mark_placeholder"] is False
    assert snapshot["accreditation_mark_policy"] == "disabled"

    template.include_accreditation_mark_placeholder = True
    snapshot = _report_template_snapshot(template)
    assert snapshot["accreditation_mark_policy"] == "placeholder_only_no_claim"
    assert "不代表实验室已获得任何认可" in snapshot["disclaimer"]


def test_report_template_api_payload_defaults_accreditation_placeholder_off():
    from app.api.laboratory_opto_reports import ReportCreate, ReportTemplateCreate

    report = ReportCreate(report_code="R-2026-001", sample_id=1)
    assert report.template_code == "DEFAULT"
    assert report.template_version is None
    with pytest.raises(Exception):
        ReportCreate(report_code="R-2026-002", sample_id=1, template_version=True)
    template = ReportTemplateCreate(template_code="opto_custom", name="Opto custom")
    assert template.template_code == "OPTO_CUSTOM"
    assert template.include_accreditation_mark_placeholder is False
