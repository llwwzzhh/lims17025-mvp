"""Validation schemas for configurable report templates."""
from datetime import datetime
from string import Formatter
import re

from pydantic import BaseModel, ConfigDict, Field, field_validator


_ALLOWED_FIELDS = {"prefix", "YYYY", "YY", "MM", "DD", "sequence"}


def validate_report_code_pattern(value: str) -> str:
    value = value.strip()
    try:
        parts = list(Formatter().parse(value))
    except ValueError as exc:
        raise ValueError("报告编号规则格式无效") from exc
    fields = [field for _, field, _, _ in parts if field is not None]
    if fields.count("sequence") != 1 or any(field not in _ALLOWED_FIELDS for field in fields):
        raise ValueError("报告编号规则必须且只能包含一个 {sequence}，并仅使用 prefix/日期/sequence 变量")
    for _, field, format_spec, _ in parts:
        if field == "sequence" and format_spec not in {"", "04d", "05d", "06d"}:
            raise ValueError("sequence 格式仅支持 d、04d、05d 或 06d")
        if field != "sequence" and format_spec:
            raise ValueError("只有 sequence 变量允许格式宽度")
    if not re.fullmatch(r"[A-Za-z0-9{}:_-]+", value):
        raise ValueError("报告编号规则只能包含字母、数字、下划线、连字符和受支持变量")
    return value


class LaboratoryReportSettingsUpdate(BaseModel):
    laboratory_name: str = Field(default="", max_length=240)
    laboratory_address: str = Field(default="", max_length=2000)
    contact_phone: str = Field(default="", max_length=80)
    contact_email: str = Field(default="", max_length=254)
    report_code_prefix: str = Field(default="LIMS", min_length=1, max_length=24)
    report_code_pattern: str = Field(default="{prefix}-{YYYY}-{sequence:04d}", min_length=1, max_length=120)
    header_text: str = Field(default="", max_length=500)
    footer_text: str = Field(default="", max_length=1000)
    signer_name: str = Field(default="", max_length=160)
    signer_title: str = Field(default="", max_length=160)
    signer_contact: str = Field(default="", max_length=254)
    accreditation_mark_placeholder_enabled: bool = False

    @field_validator("laboratory_name", "laboratory_address", "contact_phone", "contact_email",
                     "header_text", "footer_text", "signer_name", "signer_title", "signer_contact", mode="before")
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("report_code_prefix", mode="before")
    @classmethod
    def validate_prefix(cls, value):
        if not isinstance(value, str):
            return value
        value = value.strip().upper()
        if not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,23}", value):
            raise ValueError("编号前缀仅允许大写字母、数字、下划线和连字符")
        return value

    @field_validator("report_code_pattern")
    @classmethod
    def validate_pattern(cls, value):
        return validate_report_code_pattern(value)


class LaboratoryReportSettingsView(LaboratoryReportSettingsUpdate):
    model_config = ConfigDict(from_attributes=True)
    id: int
    updated_by: int | None
    updated_at: datetime


class ReportCodePreview(BaseModel):
    report_code: str
    sequence: int
    generated_at: datetime
