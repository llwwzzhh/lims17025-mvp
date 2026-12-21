"""Import exported optocoupler test-system results from CSV, XLSX and legacy XLS files."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
from datetime import datetime, timezone
from pathlib import PurePosixPath
from urllib.parse import quote
import re
import zipfile
from typing import Annotated, Any

from pydantic import BaseModel, Field

import xlrd
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from openpyxl import load_workbook
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.laboratory_opto_tests import (
    LaboratoryOptocouplerTestCreate,
    _authorization_test_type,
    _capture_personnel_qualification_snapshot,
    _classify_opto_failure,
    _opto_test_record_audit_details,
    _required_authorization_test_types,
)
from app.api.personnel import require_current_authorization
from app.core.audit import write_audit
from app.core.security import require_permission
from app.db import get_db
from app.models.core import Contract, ControlledDocument, DocumentVersion, Equipment, Sample
from app.models.identity import User
from app.models.optocoupler import (
    ICOptocouplerSpecification,
    LaboratoryOptocouplerImportBatch,
    LaboratoryOptocouplerImportTemplate,
    LaboratoryOptocouplerRetest,
    LaboratoryOptocouplerTestRecord,
)
from app.models.quality import Nonconformity, NonconformityEvent
from app.models.semiconductor import ICProduct

router = APIRouter(prefix="/api/laboratory/optocoupler-tests/imports", tags=["independent laboratory test-system file imports"])

async def _load_complete_opto_register_rows(db: AsyncSession, query, batch_size: int = 500):
    """Read every matching optocoupler register row in bounded batches."""
    rows = []
    offset = 0
    while True:
        batch = list((await db.scalars(query.limit(batch_size).offset(offset))).all())
        rows.extend(batch)
        if len(batch) < batch_size:
            return rows
        offset += len(batch)



def _build_import_nonconformity_source_details(*, batch: LaboratoryOptocouplerImportBatch, record: LaboratoryOptocouplerTestRecord, sample: Sample) -> dict[str, Any]:
    """Capture a stable link from an imported failure to its exact source file and row."""
    if record.import_batch_id != batch.id or record.sample_id != sample.id:
        raise HTTPException(409, "Imported failure record does not match its source batch and sample")
    if not isinstance(record.source_file_row, int) or isinstance(record.source_file_row, bool) or record.source_file_row < 2:
        raise HTTPException(409, "Imported failure record has no valid original source row")
    if not isinstance(batch.sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", batch.sha256):
        raise HTTPException(409, "Imported failure source file has no valid SHA-256 digest")
    return {
        "record_id": record.id,
        "import_batch_id": batch.id,
        "source_filename": batch.original_filename,
        "source_file_sha256": batch.sha256,
        "source_file_row": record.source_file_row,
        "sample_id": sample.id,
        "sample_code": sample.sample_code,
        "parameter_code": record.parameter_code,
        "unit_identifier": record.unit_identifier,
    }


def _locked_import_sample_query(sample_id: int):
    """Serialize import validation and result insertion for a customer sample."""
    return select(Sample).where(Sample.id == sample_id).with_for_update()


async def _lock_import_batch_after_sample(db: AsyncSession, batch_id: int):
    """Acquire the sample lock before the batch lock, matching report preparation."""
    candidate = await db.scalar(
        select(LaboratoryOptocouplerImportBatch).where(
            LaboratoryOptocouplerImportBatch.id == batch_id
        )
    )
    if candidate is None:
        return None, None
    sample = await db.scalar(_locked_import_sample_query(candidate.sample_id))
    batch = await db.scalar(_locked_import_batch_query(batch_id))
    if batch is None:
        return None, None
    if batch.sample_id != candidate.sample_id:
        raise HTTPException(409, "The import batch sample changed while confirmation was waiting; reload the batch")
    if sample is None:
        raise HTTPException(409, "The customer sample for this import batch no longer exists")
    return batch, sample



def _committed_import_file_query(sample_id: int, sha256: str, *, exclude_batch_id: int | None = None):
    """Find a previously committed copy of this exact source file for one sample."""
    statement = select(LaboratoryOptocouplerImportBatch.id).where(
        LaboratoryOptocouplerImportBatch.sample_id == sample_id,
        LaboratoryOptocouplerImportBatch.sha256 == sha256,
        LaboratoryOptocouplerImportBatch.status == "committed",
    )
    if exclude_batch_id is not None:
        statement = statement.where(LaboratoryOptocouplerImportBatch.id != exclude_batch_id)
    return statement


def _locked_import_batch_query(batch_id: int):
    """Serialize confirmation of a single immutable source-file import batch."""
    return select(LaboratoryOptocouplerImportBatch).where(
        LaboratoryOptocouplerImportBatch.id == batch_id
    ).with_for_update()

def _locked_import_equipment_query(equipment_id: int):
    """Prevent equipment availability/calibration changes during final import validation."""
    return select(Equipment).where(Equipment.id == equipment_id).with_for_update()


def _locked_import_method_query(method_id: int):
    """Prevent controlled-method revision/status changes during final import validation."""
    return select(ControlledDocument).where(ControlledDocument.id == method_id).with_for_update()


def _locked_import_specification_query(product_id: int, revision: str):
    """Keep the approved acceptance-limit revision stable through result insertion."""
    return select(ICOptocouplerSpecification).where(
        ICOptocouplerSpecification.product_id == product_id,
        ICOptocouplerSpecification.specification_revision == revision,
    ).with_for_update()


def _required_import_authorization_types(rows: list[dict[str, Any]]) -> list[str]:
    """Resolve parseable rows to their laboratory competence scopes.

    Invalid source rows remain visible in preview and block commit, but must not
    require a competence scope for a result that cannot be imported.
    """
    return sorted({
        _authorization_test_type(str(row.get("parameter_code") or ""))
        for row in rows
        if not row.get("errors") and str(row.get("parameter_code") or "").strip()
    })

MAX_FILE_SIZE = 20 * 1024 * 1024
MAX_ROWS = 5000
MAX_COLUMNS = 200
MAX_CELL_LENGTH = 10_000
ALLOWED_FORMATS = {".csv", ".xlsx", ".xls"}
DEFAULT_MAPPING = {
    "unit_identifier": "unit_identifier",
    "parameter_code": "parameter_code",
    "measured_value": "measured_value",
    "unit": "unit",
    "raw_readings": "raw_readings",
    "test_conditions": "test_conditions",
    "source_verdict": "verdict",
}
CONDITION_FIELDS = {
    "led_forward_current_ma", "collector_emitter_voltage_v", "ambient_temperature_c",
    "input_current_ma", "supply_voltage_v", "load_resistance_ohm", "humidity_percent",
}

ALLOWED_MAPPING_FIELDS = {"unit_identifier", "parameter_code", "measured_value", "unit", "raw_readings", "test_conditions", "measured_at", "source_verdict"} | CONDITION_FIELDS

class ImportTemplateCreate(BaseModel):
    template_code: str = Field(min_length=2, max_length=80)
    name: str = Field(min_length=2, max_length=120)
    source_system: str = Field(min_length=2, max_length=120)
    file_format: str = "any"
    column_mapping: dict[str, str]


def _validate_template_mapping(mapping: dict[str, str], file_format: str) -> dict[str, str]:
    if file_format not in {"any", "csv", "xlsx", "xls"}:
        raise ValueError("模板文件格式只能是 any、csv、xlsx 或 xls")
    if set(mapping) - ALLOWED_MAPPING_FIELDS:
        raise ValueError("模板包含不支持的目标字段")
    if not all(isinstance(value, str) and value.strip() and len(value.strip()) <= 128 for value in mapping.values()):
        raise ValueError("模板列标题必须是 1～128 个字符的非空文本")
    required = {"unit_identifier", "parameter_code", "measured_value", "unit"}
    if not required.issubset(mapping):
        raise ValueError("模板必须配置单颗编号、检测参数、实测值和单位四个必需列")
    normalized = [_normalize_header(value) for value in mapping.values()]
    if len(normalized) != len(set(normalized)):
        raise ValueError("模板不能将同一个源文件列重复映射到多个字段")
    return {key: value.strip() for key, value in mapping.items()}


def _validate_preview_column_mapping(mapping: dict[str, str]) -> dict[str, str]:
    """Reject ambiguous mappings that assign one source column to multiple fields."""
    if not isinstance(mapping, dict) or any(
        not isinstance(value, str) or not value.strip() or len(value.strip()) > 128
        for value in mapping.values()
    ):
        raise HTTPException(422, "列映射标题必须是 1～128 个字符的非空文本")
    normalized_sources = [_normalize_header(value) for value in mapping.values()]
    if len(normalized_sources) != len(set(normalized_sources)):
        raise HTTPException(422, "列映射不能将同一个源文件列重复分配给多个检测字段")
    return {key: value.strip() for key, value in mapping.items()}


def _template_view(item: LaboratoryOptocouplerImportTemplate) -> dict[str, Any]:
    return {
        "id": item.id, "template_code": item.template_code, "name": item.name,
        "source_system": item.source_system, "file_format": item.file_format,
        "version": item.version, "column_mapping": item.column_mapping,
        "status": item.status, "created_by": item.created_by,
        "created_at": item.created_at, "activated_by": item.activated_by,
        "activated_at": item.activated_at,
    }


def _normalize_header(value: Any) -> str:
    return " ".join(str(value or "").strip().casefold().replace("_", " ").split())


def _validate_export_row_shape(row: list[Any]) -> None:
    if len(row) > MAX_COLUMNS:
        raise ValueError(f"单行最多允许 {MAX_COLUMNS} 列")
    if any(isinstance(value, str) and len(value) > MAX_CELL_LENGTH for value in row):
        raise ValueError(f"单元格文本最多允许 {MAX_CELL_LENGTH} 个字符")


def _validate_xlsx_container(data: bytes) -> None:
    """Reject malformed, encrypted and excessively expanded XLSX ZIP containers before parsing."""
    max_entries = 2_000
    max_uncompressed_bytes = 100 * 1024 * 1024
    max_expansion_ratio = 200
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > max_entries:
                raise ValueError("XLSX 文件包含过多内部组件")
            if any(info.flag_bits & 0x1 for info in entries):
                raise ValueError("不支持加密的 XLSX 文件")
            expanded_size = sum(info.file_size for info in entries)
            compressed_size = sum(info.compress_size for info in entries)
            if expanded_size > max_uncompressed_bytes:
                raise ValueError("XLSX 解压后体积超过 100 MiB 安全限制")
            if any(
                info.file_size and info.file_size / max(info.compress_size, 1) > max_expansion_ratio
                for info in entries
            ):
                raise ValueError("XLSX 内部组件压缩膨胀率超过安全限制")
            if expanded_size and expanded_size / max(compressed_size, 1) > max_expansion_ratio:
                raise ValueError("XLSX 压缩膨胀率超过安全限制")
            entry_names = [info.filename for info in entries]
            if len(entry_names) != len(set(entry_names)):
                raise ValueError("XLSX 文件包含重复的 ZIP 组件名称")
            if any(
                not name or name.startswith("/") or "\\" in name or re.match(r"^[A-Za-z]:", name)
                or ".." in PurePosixPath(name).parts
                for name in entry_names
            ):
                raise ValueError("XLSX 文件包含不安全的内部组件路径")
            names = set(entry_names)
            if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
                raise ValueError("文件不是有效的 XLSX 工作簿容器")
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError("XLSX 文件容器损坏") from exc


def _read_export_file(filename: str, data: bytes) -> tuple[list[str], list[list[Any]]]:
    suffix = PurePosixPath(filename.replace("\\", "/")).suffix.casefold()
    if suffix not in ALLOWED_FORMATS:
        raise HTTPException(415, "仅支持 CSV、XLSX 和 XLS 文件")
    try:
        if suffix == ".csv":
            try:
                decoded = data.decode("utf-8-sig")
            except UnicodeDecodeError:
                decoded = data.decode("gb18030")
            try:
                dialect = csv.Sniffer().sniff(decoded[:4096], delimiters=",;\t")
            except csv.Error:
                dialect = csv.excel
            rows = []
            for row in csv.reader(io.StringIO(decoded, newline=""), dialect=dialect):
                if len(rows) >= MAX_ROWS + 1:
                    raise ValueError(f"单次最多读取 {MAX_ROWS} 条检测记录")
                _validate_export_row_shape(row)
                rows.append(row)
        elif suffix == ".xlsx":
            _validate_xlsx_container(data)
            workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
            sheet = workbook.active
            if sheet.max_column and sheet.max_column > MAX_COLUMNS:
                raise ValueError(f"单行最多允许 {MAX_COLUMNS} 列")
            rows = []
            for row_number, row in enumerate(sheet.iter_rows(values_only=True)):
                if row_number >= MAX_ROWS + 1:
                    raise ValueError(f"单次最多允许 {MAX_ROWS} 条检测记录")
                values = list(row)
                _validate_export_row_shape(values)
                rows.append(values)
            workbook.close()
        else:
            workbook = xlrd.open_workbook(file_contents=data, on_demand=True)
            sheet = workbook.sheet_by_index(0)
            if sheet.ncols > MAX_COLUMNS:
                raise ValueError(f"单行最多允许 {MAX_COLUMNS} 列")
            if sheet.nrows > MAX_ROWS + 1:
                raise ValueError(f"单次最多允许 {MAX_ROWS} 条检测记录")
            rows = [sheet.row_values(index) for index in range(sheet.nrows)]
            for row in rows:
                _validate_export_row_shape(row)
            workbook.release_resources()
    except Exception as exc:
        raise HTTPException(422, "无法读取导出文件，请确认文件未损坏且格式与扩展名一致") from exc
    if not rows:
        raise HTTPException(422, "导出文件没有数据")
    headers = [str(value or "").strip() for value in rows[0]]
    if not any(headers):
        raise HTTPException(422, "文件首行必须包含列标题")
    normalized = [_normalize_header(value) for value in headers]
    nonempty = [value for value in normalized if value]
    if len(nonempty) != len(set(nonempty)):
        raise HTTPException(422, "文件包含重复列标题，请先整理导出文件")
    data_rows = rows[1:]
    nonempty_rows = [row for row in data_rows if any(value not in (None, "") for value in row)]
    if not nonempty_rows:
        raise HTTPException(422, "文件标题行之后没有检测数据")
    if len(nonempty_rows) > MAX_ROWS:
        raise HTTPException(413, f"单次最多导入 {MAX_ROWS} 条检测记录")
    # Keep blank physical rows so the stored source_row remains the exact spreadsheet/CSV line number.
    return headers, data_rows


def _parse_conditions(value: Any, row: dict[str, Any]) -> dict[str, Any]:
    conditions: dict[str, Any] = {}
    if value not in (None, ""):
        if isinstance(value, dict):
            conditions.update(value)
        elif isinstance(value, str):
            try:
                parsed = json.loads(value)
            except json.JSONDecodeError as exc:
                raise ValueError("test_conditions 列必须是有效 JSON 对象") from exc
            if not isinstance(parsed, dict):
                raise ValueError("test_conditions 必须是 JSON 对象")
            conditions.update(parsed)
        else:
            raise ValueError("test_conditions 必须是 JSON 对象或 JSON 文本")
    for key in CONDITION_FIELDS:
        if row.get(key) not in (None, ""):
            if isinstance(row[key], bool):
                raise ValueError(f"{key} 不能是布尔值，必须提供实际数值")
            try:
                conditions[key] = float(row[key])
            except (TypeError, ValueError) as exc:
                raise ValueError(f"{key} 必须是数字") from exc
    # Known physical test-condition fields are numeric even when supplied inside
    # the JSON test_conditions column; never let JSON true/false become 1/0.
    for key in CONDITION_FIELDS.intersection(conditions):
        if isinstance(conditions[key], bool):
            raise ValueError(f"test_conditions.{key} 不能是布尔值，必须提供实际数值")
        try:
            conditions[key] = float(conditions[key])
        except (TypeError, ValueError) as exc:
            raise ValueError(f"test_conditions.{key} 必须是数字") from exc
    def check_finite(value: Any, path: str = "test_conditions") -> None:
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError(f"{path} 中不能包含 NaN 或无穷大")
        if isinstance(value, dict):
            for child_key, child_value in value.items():
                check_finite(child_value, f"{path}.{child_key}")
        elif isinstance(value, list):
            for index, child_value in enumerate(value):
                check_finite(child_value, f"{path}[{index}]")
    check_finite(conditions)
    return conditions


def _parse_numeric_cell(value: Any) -> float:
    # Spreadsheet boolean cells must never be coerced to 1.0/0.0 measurements.
    if isinstance(value, bool):
        raise ValueError("测量值不能是布尔值")
    if isinstance(value, str):
        value = value.strip()
        if value.count(",") == 1 and "." not in value:
            value = value.replace(",", ".")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("测量值必须是有限数值")
    return number


def _normalize_source_verdict(value: Any) -> str | None:
    if value in (None, ""):
        return None
    normalized = str(value).strip().casefold().replace(" ", "").replace("_", "")
    if normalized in {"pass", "passed", "ok", "合格", "通过", "正常"}:
        return "pass"
    if normalized in {"fail", "failed", "ng", "不合格", "失败", "异常"}:
        return "fail"
    raise ValueError("测试系统判定列仅支持 PASS/FAIL、OK/NG、合格/不合格")


def _ensure_retest_target_is_latest_failure(existing_retest_id: int | None) -> None:
    """Prevent branching retest chains: a failed result can be retested only once."""
    if existing_retest_id is not None:
        raise HTTPException(409, "该失败记录已经发起过复测；如需再次复测，必须关联最近一次复测失败记录")


def _validate_retest_time_order(retest_time_value: str | None, original_time: datetime | None) -> None:
    """Ensure a source-system retest timestamp never predates its linked original failure."""
    if not retest_time_value:
        return
    if original_time is None:
        raise HTTPException(409, "首次失败记录缺少可核验的测量时间，无法确认复测时间顺序")
    try:
        retest_time = datetime.fromisoformat(retest_time_value)
    except (TypeError, ValueError) as exc:
        raise HTTPException(409, "复测测量时间格式无效，请重新预览源文件") from exc
    if retest_time.tzinfo is None or retest_time.utcoffset() is None:
        raise HTTPException(409, "复测测量时间必须包含时区偏移")
    normalized_original = original_time
    if normalized_original.tzinfo is None or normalized_original.utcoffset() is None:
        normalized_original = normalized_original.replace(tzinfo=timezone.utc)
    if retest_time.astimezone(timezone.utc) < normalized_original.astimezone(timezone.utc):
        raise HTTPException(409, "复测测试时间不能早于首次失败记录时间")


def _parse_source_timestamp(value: Any) -> str | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text_value = str(value).strip()
        if text_value.endswith("Z"):
            text_value = text_value[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text_value)
        except ValueError as exc:
            raise ValueError("measured_at 必须使用 ISO 8601 日期时间格式") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("源文件测量时间必须包含时区偏移，例如 2026-12-01T14:30:00+08:00；否则请不要映射 measured_at")
    return parsed.isoformat()


def _parse_raw_readings(value: Any) -> list[float]:
    if value in (None, ""):
        return []
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        values = [value]
    elif isinstance(value, list):
        values = value
    else:
        text_value = str(value).strip().replace("；", ";")
        if ";" in text_value:
            values = [part.strip().replace(",", ".") if "," in part and "." not in part else part.strip() for part in text_value.split(";")]
        elif text_value.count(",") == 1 and "." not in text_value:
            values = [text_value.replace(",", ".")]
        else:
            values = text_value.replace("，", ",").split(",")
    if len(values) > 100:
        raise ValueError("单条记录最多允许 100 个原始读数")
    result = []
    for item in values:
        if isinstance(item, str) and not item.strip():
            continue
        if isinstance(item, bool):
            raise ValueError("原始读数不能是布尔值")
        try:
            number = float(item)
        except (TypeError, ValueError) as exc:
            raise ValueError("原始读数必须全部是数字") from exc
        if not math.isfinite(number):
            raise ValueError("原始读数必须是有限数值")
        result.append(number)
    return result


def _detect_import_row_warnings(measured_value: float, raw_readings: list[float]) -> list[str]:
    """Flag objective source-data inconsistencies without changing a result verdict."""
    if raw_readings and (measured_value < min(raw_readings) or measured_value > max(raw_readings)):
        return ["汇总测量值超出同一记录的原始读数范围，请核对仪器导出规则和数据映射"]
    return []


def _map_export_rows(headers: list[str], rows: list[list[Any]], mapping: dict[str, str]) -> list[dict[str, Any]]:
    normalized_headers = [_normalize_header(header) for header in headers]
    if any(not header for header in normalized_headers):
        raise HTTPException(422, "源文件包含空列标题，请先修正导出文件")
    if len(normalized_headers) != len(set(normalized_headers)):
        raise HTTPException(422, "源文件存在重复列标题（忽略空格和大小写后），请先修正导出文件")
    header_indexes = {header: index for index, header in enumerate(normalized_headers)}
    indexes: dict[str, int] = {}
    for field in ("unit_identifier", "parameter_code", "measured_value", "unit"):
        header = mapping.get(field, DEFAULT_MAPPING[field])
        index = header_indexes.get(_normalize_header(header))
        if index is None:
            raise HTTPException(422, f"找不到必需列 {field}，请在列映射中指定对应标题")
        indexes[field] = index
    for field in ("raw_readings", "test_conditions", "source_verdict"):
        header = mapping.get(field, DEFAULT_MAPPING[field])
        if _normalize_header(header) in header_indexes:
            indexes[field] = header_indexes[_normalize_header(header)]
    if "measured_at" in mapping and _normalize_header(mapping["measured_at"]) in header_indexes:
        indexes["measured_at"] = header_indexes[_normalize_header(mapping["measured_at"])]
    for field in CONDITION_FIELDS:
        condition_header = mapping.get(field, field)
        if _normalize_header(condition_header) in header_indexes:
            indexes[field] = header_indexes[_normalize_header(condition_header)]
    result = []
    for line_number, values in enumerate(rows, start=2):
        if not any(value not in (None, "") for value in values):
            continue
        raw = {field: (values[index] if index < len(values) else None) for field, index in indexes.items()}
        try:
            conditions = _parse_conditions(raw.get("test_conditions"), raw)
            readings = _parse_raw_readings(raw.get("raw_readings"))
            source_timestamp = _parse_source_timestamp(raw.get("measured_at"))
            source_verdict = _normalize_source_verdict(raw.get("source_verdict"))
            payload = LaboratoryOptocouplerTestCreate(
                sample_id=1, product_id=1,
                unit_identifier=str(raw.get("unit_identifier") or "").strip(),
                parameter_code=str(raw.get("parameter_code") or "").strip(),
                measured_value=_parse_numeric_cell(raw.get("measured_value")),
                raw_readings=readings,
                unit=str(raw.get("unit") or "").strip(),
                test_conditions=conditions,
                equipment_id=1, method_document_id=1,
                method_version="import", specification_revision="import",
            )
            result.append({
                "source_row": line_number,
                "unit_identifier": payload.unit_identifier,
                "parameter_code": payload.parameter_code,
                "measured_value": payload.measured_value,
                "raw_readings": payload.raw_readings,
                "warnings": _detect_import_row_warnings(payload.measured_value, payload.raw_readings),
                "measured_at": source_timestamp,
                "measurement_time_basis": "source_export" if source_timestamp else "import_time_fallback",
                "source_verdict": source_verdict,
                "unit": payload.unit,
                "test_conditions": payload.test_conditions,
                "verdict": None,
                "failure_category": None,
                "errors": [],
            })
        except Exception as exc:
            result.append({
                "source_row": line_number,
                "unit_identifier": str(raw.get("unit_identifier") or "").strip(),
                "parameter_code": str(raw.get("parameter_code") or "").strip().upper(),
                "measured_value": None,
                "raw_readings": [],
                "warnings": [],
                "measured_at": None,
                "measurement_time_basis": "import_time_fallback",
                "source_verdict": None,
                "unit": str(raw.get("unit") or "").strip(),
                "test_conditions": {},
                "verdict": None,
                "failure_category": None,
                "errors": [str(exc)],
            })
    return result


def _validate_import_equipment_readiness(
    *, status: str | None, calibration_due_at: datetime | None,
    maintenance_due_at: datetime | None, now: datetime,
) -> None:
    """Require positively evidenced, unexpired calibration and maintenance readiness."""
    current = now if now.tzinfo is not None and now.utcoffset() is not None else now.replace(tzinfo=timezone.utc)

    def as_utc(value: datetime | None) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    calibration_due = as_utc(calibration_due_at)
    maintenance_due = as_utc(maintenance_due_at)
    if (
        status != "available"
        or calibration_due is None
        or calibration_due <= current.astimezone(timezone.utc)
        or (maintenance_due is not None and maintenance_due <= current.astimezone(timezone.utc))
    ):
        raise HTTPException(409, "导入检测设备必须可用、具有明确且未过期的校准有效期，并处于维护有效期内")


def _validate_import_method_version(method: ControlledDocument | None, version_record: DocumentVersion | None, version: str) -> ControlledDocument:
    if method is None or method.status != "active" or method.current_version != version:
        raise HTTPException(409, "检测方法必须为有效受控文件且版本完全匹配")
    if (
        version_record is None
        or version_record.document_id != method.id
        or version_record.version != version
        or version_record.status != "approved"
        or version_record.approved_by is None
        or version_record.approved_at is None
    ):
        raise HTTPException(409, "导入结果所依据的检测方法版本必须完成独立审批")
    return method


async def _validate_batch_context(
    db: AsyncSession, batch: LaboratoryOptocouplerImportBatch, actor: User,
    sample: Sample | None = None,
):
    if sample is None:
        sample = await db.scalar(_locked_import_sample_query(batch.sample_id))
    product = await db.get(ICProduct, batch.product_id)
    if sample is None or product is None:
        raise HTTPException(404, "客户样品或实验室产品目录不存在")
    if sample.receipt_status != "accepted" or sample.status not in {"accepted_for_testing", "in_testing"}:
        raise HTTPException(409, "只有已独立验收并允许检测的客户样品才能导入结果")
    contract = await db.get(Contract, sample.contract_id)
    if contract is None or contract.customer_id != sample.customer_id or contract.review_status != "accepted":
        raise HTTPException(409, "客户合同必须处于已接受状态")
    if "opto" not in product.device_family.casefold() or sample.model.strip().casefold() not in {product.product_code.strip().casefold(), product.product_name.strip().casefold()}:
        raise HTTPException(422, "产品目录与客户样品型号不匹配，或不是光电耦合器")
    # Shared semiconductor result workflows lock sources in the order
    # specification -> controlled method/version -> equipment. Keep imports
    # aligned so concurrent manual and file-based testing cannot deadlock.
    spec = await db.scalar(_locked_import_specification_query(product.id, batch.specification_revision))
    if spec is None or spec.status != "approved":
        raise HTTPException(409, "必须选择已批准的产品规格版本")
    method = await db.scalar(_locked_import_method_query(batch.method_document_id))
    method_version = await db.scalar(select(DocumentVersion).where(
        DocumentVersion.document_id == batch.method_document_id,
        DocumentVersion.version == batch.method_version,
    ).with_for_update())
    method = _validate_import_method_version(method, method_version, batch.method_version)
    for test_type in _required_import_authorization_types(batch.parsed_rows):
        await require_current_authorization(
            db, user_id=actor.id, test_type=test_type, method_code=method.document_code
        )
    equipment = await db.scalar(_locked_import_equipment_query(batch.equipment_id))
    now = datetime.now(timezone.utc)
    _validate_import_equipment_readiness(
        status=equipment.status if equipment else None,
        calibration_due_at=equipment.calibration_due_at if equipment else None,
        maintenance_due_at=equipment.maintenance_due_at if equipment else None,
        now=now,
    )
    return sample, product, method, equipment, spec


def _validate_import_rows(rows: list[dict[str, Any]], spec: ICOptocouplerSpecification, sample: Sample, db_existing: set[tuple[str, str]], retest_target_key: tuple[str, str] | None = None) -> list[dict[str, Any]]:
    seen: set[tuple[str, str]] = set()
    result = []
    for row in rows:
        item = dict(row)
        errors = list(item.get("errors") or [])
        key = (item.get("unit_identifier", ""), item.get("parameter_code", ""))
        if key in seen:
            errors.append("文件内存在重复的单颗编号与检测参数")
        seen.add(key)
        if key in db_existing and key != retest_target_key:
            errors.append("数据库中已存在该样品、单颗编号和检测参数的原始结果；如为复测必须明确关联首次失败记录")
        limit = spec.acceptance_limits.get(item.get("parameter_code"))
        if not isinstance(limit, dict) or not isinstance(limit.get("unit"), str):
            errors.append("批准规格中没有该参数的结构化限值")
        else:
            if item.get("unit") != limit["unit"]:
                errors.append("导入单位与批准规格单位不一致")
            lower, upper = limit.get("lower"), limit.get("upper")
            if lower is None and upper is None:
                errors.append("批准规格必须至少定义一个上下限")
            elif any(bound is not None and (isinstance(bound, bool) or not isinstance(bound, (int, float)) or not math.isfinite(bound)) for bound in (lower, upper)):
                errors.append("批准规格上下限必须是有限数值")
            elif lower is not None and upper is not None and lower > upper:
                errors.append("批准规格下限不能大于上限")
            elif isinstance(item.get("measured_value"), (int, float)) and not isinstance(item.get("measured_value"), bool) and math.isfinite(item["measured_value"]):
                # Never trust a verdict carried in the editable preview JSON. Derive
                # it afresh from the approved specification on both preview and commit.
                outside_lower = lower is not None and item["measured_value"] < lower
                outside_upper = upper is not None and item["measured_value"] > upper
                item["verdict"] = "fail" if outside_lower or outside_upper else "pass"
                item["lower_limit"], item["upper_limit"] = lower, upper
                item["failure_category"] = _classify_opto_failure(item["parameter_code"]) if item["verdict"] == "fail" else "none"
                if item.get("source_verdict") is not None and item["source_verdict"] != item["verdict"]:
                    errors.append("测试系统 PASS/FAIL 判定与 LIMS 按已批准规格计算的判定不一致")
            if spec.required_test_parameters and item.get("parameter_code") not in spec.required_test_parameters:
                errors.append("该参数不在批准规格要求的检测项目中")
        item["errors"] = errors
        item["valid"] = not errors
        result.append(item)
    unique_units = {row["unit_identifier"] for row in result if row.get("unit_identifier")}
    existing_units = {unit for unit, _ in db_existing}
    if len(unique_units | existing_units) > sample.quantity:
        for row in result:
            row["errors"].append("导入后检测单颗数量将超过客户送样数量")
            row["valid"] = False
    return result


def _ensure_source_parse_errors_preserved(reparsed: list[dict[str, Any]], stored: list[dict[str, Any]]) -> None:
    """Prevent edited preview metadata from hiding errors reproduced from original source bytes."""
    if len(reparsed) != len(stored):
        raise HTTPException(409, "导入预览行数与原始文件解析结果不一致，已阻止提交")
    for source_row, preview_row in zip(reparsed, stored, strict=True):
        source_errors = source_row.get("errors") or []
        preview_errors = preview_row.get("errors")
        if not isinstance(preview_errors, list) or any(not isinstance(error, str) for error in preview_errors):
            raise HTTPException(409, "导入预览错误信息结构异常，已阻止提交")
        if source_errors and (
            not all(error in preview_errors for error in source_errors)
            or preview_row.get("valid") is not False
        ):
            raise HTTPException(409, "原始文件解析错误已从预览记录中丢失或被标记为有效，已阻止提交")


def _validate_template_snapshot(batch: LaboratoryOptocouplerImportBatch) -> None:
    snapshot = batch.template_snapshot
    if batch.template_id is None:
        if snapshot:
            raise HTTPException(409, "无模板导入批次包含异常模板快照，已阻止提交")
        return
    if not isinstance(snapshot, dict) or snapshot.get("id") != batch.template_id:
        raise HTTPException(409, "导入模板快照与批次模板编号不一致，已阻止提交")
    if not isinstance(snapshot.get("version"), int) or isinstance(snapshot.get("version"), bool) or snapshot["version"] < 1:
        raise HTTPException(409, "导入模板版本快照无效，已阻止提交")
    if "column_mapping" in snapshot:
        mapping = snapshot.get("column_mapping")
        if not isinstance(mapping, dict) or mapping != batch.column_mapping:
            raise HTTPException(409, "导入模板列映射快照与批次映射不一致，已阻止提交")
        canonical = json.dumps(mapping, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        expected_digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if snapshot.get("column_mapping_sha256") != expected_digest:
            raise HTTPException(409, "导入模板列映射摘要校验失败，已阻止提交")


def _verify_import_batch_integrity(batch: LaboratoryOptocouplerImportBatch) -> None:
    _validate_template_snapshot(batch)
    source = _verified_source_content(batch.raw_file_data, batch.sha256)
    expected_format = PurePosixPath(batch.original_filename.replace("\\", "/")).suffix.casefold().lstrip(".")
    if (
        not isinstance(batch.file_size, int) or isinstance(batch.file_size, bool)
        or batch.file_size != len(source)
        or batch.file_format != expected_format
        or expected_format not in {value.lstrip(".") for value in ALLOWED_FORMATS}
    ):
        raise HTTPException(409, "导入批次文件大小或格式元数据与原始文件不一致，已阻止提交")
    rows = batch.parsed_rows
    if not isinstance(rows, list) or not rows or batch.row_count != len(rows):
        raise HTTPException(409, "导入批次必须包含至少一条检测数据行，且解析行数必须与原始预览记录一致")
    if any(not isinstance(row, dict) or not isinstance(row.get("valid"), bool) for row in rows):
        raise HTTPException(409, "导入批次解析记录结构异常，已阻止提交")
    valid_count = sum(1 for row in rows if row["valid"])
    if batch.valid_count != valid_count or batch.invalid_count != len(rows) - valid_count:
        raise HTTPException(409, "导入批次校验计数与解析记录不一致，已阻止提交")
    source_rows = [row.get("source_row") for row in rows]
    if any(isinstance(number, bool) or not isinstance(number, int) or number < 2 for number in source_rows) or len(source_rows) != len(set(source_rows)):
        raise HTTPException(409, "导入批次源文件行号异常或重复，已阻止提交")
    try:
        headers, source_data_rows = _read_export_file(batch.original_filename, source)
        if headers != batch.source_headers:
            raise ValueError("source headers changed")
        reparsed = _map_export_rows(headers, source_data_rows, batch.column_mapping)
        source_fields = (
            "source_row", "unit_identifier", "parameter_code", "measured_value",
            "raw_readings", "measured_at", "measurement_time_basis", "source_verdict",
            "unit", "test_conditions",
        )
        if len(reparsed) != len(rows):
            raise ValueError("parsed row count changed")
        _ensure_source_parse_errors_preserved(reparsed, rows)
        for original, stored in zip(reparsed, rows, strict=True):
            expected = {key: original.get(key) for key in source_fields}
            actual = {key: stored.get(key) for key in source_fields}
            expected_json = json.dumps(expected, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
            actual_json = json.dumps(actual, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
            if expected_json != actual_json:
                raise ValueError("stored preview differs from source row")
    except Exception as exc:
        raise HTTPException(409, "导入预览数据与原始文件重新解析结果不一致，已阻止提交") from exc


def _attachment_content_disposition(filename: str) -> str:
    """Return an ASCII-safe attachment header while preserving the UTF-8 source filename."""
    safe_name = PurePosixPath((filename or "").replace("\\", "/")).name
    safe_name = safe_name.replace("\r", "").replace("\n", "").replace('"', "_")
    suffix = PurePosixPath(safe_name).suffix.casefold()
    fallback = f"test-results{suffix}" if suffix in ALLOWED_FORMATS else "test-results"
    encoded = quote(safe_name, safe="")
    return f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{encoded}'


def _verified_source_content(data: bytes, expected_sha256: str) -> bytes:
    """Refuse to serve an original export if its stored bytes no longer match the intake digest."""
    actual_sha256 = hashlib.sha256(data).hexdigest()
    if not expected_sha256 or actual_sha256 != expected_sha256:
        raise HTTPException(409, "原始检测文件完整性校验失败，已阻止下载；请联系系统管理员调查存储数据")
    return data


def _opto_import_source_download_audit_details(batch: LaboratoryOptocouplerImportBatch) -> dict[str, Any]:
    """Record the source identity and import context for every raw-file download."""
    return {
        "filename": batch.original_filename,
        "file_format": batch.file_format,
        "content_type": batch.content_type,
        "file_size": batch.file_size,
        "sha256": batch.sha256,
        "sample_id": batch.sample_id,
        "product_id": batch.product_id,
        "equipment_id": batch.equipment_id,
        "method_document_id": batch.method_document_id,
        "method_version": batch.method_version,
        "specification_revision": batch.specification_revision,
        "template_id": batch.template_id,
        "row_count": batch.row_count,
        "valid_count": batch.valid_count,
        "invalid_count": batch.invalid_count,
        "status": batch.status,
        "committed_by": batch.committed_by,
        "committed_at": batch.committed_at.isoformat() if batch.committed_at else None,
    }


def _batch_view(batch: LaboratoryOptocouplerImportBatch) -> dict[str, Any]:
    return {
        "id": batch.id, "original_filename": batch.original_filename, "file_format": batch.file_format,
        "content_type": batch.content_type, "file_size": batch.file_size, "sha256": batch.sha256,
        "sample_id": batch.sample_id, "product_id": batch.product_id, "equipment_id": batch.equipment_id,
        "method_document_id": batch.method_document_id, "method_version": batch.method_version,
        "specification_revision": batch.specification_revision, "column_mapping": batch.column_mapping, "source_headers": batch.source_headers, "template_id": batch.template_id, "template_snapshot": batch.template_snapshot,
        "row_count": batch.row_count, "valid_count": batch.valid_count, "invalid_count": batch.invalid_count,
        "status": batch.status, "imported_by": batch.imported_by, "imported_at": batch.imported_at,
        "committed_by": batch.committed_by, "committed_at": batch.committed_at,
        "rows": batch.parsed_rows, "retest_of_record_id": batch.retest_of_record_id,
        "retest_reason": batch.retest_reason,
    }


@router.get("/templates")
async def list_import_templates(
    _: Annotated[User, Depends(require_permission("laboratory.opto_import_templates.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    items = await _load_complete_opto_import_rows(db, select(LaboratoryOptocouplerImportTemplate).order_by(
        LaboratoryOptocouplerImportTemplate.template_code,
        LaboratoryOptocouplerImportTemplate.version.desc(),
        LaboratoryOptocouplerImportTemplate.id.desc(),
    ))
    return [_template_view(item) for item in items]


@router.post("/templates", status_code=201)
async def create_import_template(
    payload: ImportTemplateCreate,
    actor: Annotated[User, Depends(require_permission("laboratory.opto_import_templates.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    code = payload.template_code.strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9._-]{1,79}", code):
        raise HTTPException(422, "模板编码只能包含小写英文字母、数字、点、下划线和连字符")
    try:
        mapping = _validate_template_mapping(payload.column_mapping, payload.file_format)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    latest = await db.scalar(select(func.max(LaboratoryOptocouplerImportTemplate.version)).where(
        LaboratoryOptocouplerImportTemplate.template_code == code,
    ))
    version = (latest or 0) + 1
    prior = await db.scalars(select(LaboratoryOptocouplerImportTemplate).where(
        LaboratoryOptocouplerImportTemplate.template_code == code,
        LaboratoryOptocouplerImportTemplate.status == "active",
    ).with_for_update())
    for item in prior.all():
        item.status = "inactive"
    now = datetime.now(timezone.utc)
    template = LaboratoryOptocouplerImportTemplate(
        template_code=code, name=payload.name.strip(), source_system=payload.source_system.strip(),
        file_format=payload.file_format, version=version, column_mapping=mapping,
        status="active", created_by=actor.id, created_at=now, activated_by=actor.id, activated_at=now,
    )
    db.add(template)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.opto_import_template.create", entity_type="laboratory_opto_import_template", entity_id=str(template.id), details={"template_code": code, "version": version, "file_format": payload.file_format, "source_system": template.source_system})
    await db.commit()
    await db.refresh(template)
    return _template_view(template)


@router.post("/templates/{template_id}/activate")
async def activate_import_template(
    template_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.opto_import_templates.manage"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    template = await db.scalar(select(LaboratoryOptocouplerImportTemplate).where(
        LaboratoryOptocouplerImportTemplate.id == template_id,
    ).with_for_update())
    if template is None:
        raise HTTPException(404, "导入模板不存在")
    # Activating the already-active version is an idempotent no-op; do not rewrite its attribution.
    if template.status == "active":
        return _template_view(template)
    siblings = await db.scalars(select(LaboratoryOptocouplerImportTemplate).where(
        LaboratoryOptocouplerImportTemplate.template_code == template.template_code,
        LaboratoryOptocouplerImportTemplate.status == "active",
    ).with_for_update())
    for sibling in siblings.all():
        sibling.status = "inactive"
    template.status = "active"
    template.activated_by = actor.id
    template.activated_at = datetime.now(timezone.utc)
    await write_audit(db, actor_user_id=actor.id, action="laboratory.opto_import_template.activate", entity_type="laboratory_opto_import_template", entity_id=str(template.id), details={"template_code": template.template_code, "version": template.version})
    await db.commit()
    await db.refresh(template)
    return _template_view(template)


@router.post("/preview", status_code=201)
async def preview_test_system_export(
    file: Annotated[UploadFile, File()],
    sample_id: Annotated[int, Form(gt=0)],
    product_id: Annotated[int, Form(gt=0)],
    equipment_id: Annotated[int, Form(gt=0)],
    method_document_id: Annotated[int, Form(gt=0)],
    method_version: Annotated[str, Form(min_length=1, max_length=40)],
    specification_revision: Annotated[str, Form(min_length=1, max_length=40)],
    actor: Annotated[User, Depends(require_permission("laboratory.opto_tests.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    column_mapping: Annotated[str, Form()] = "{}",
    template_id: Annotated[int | None, Form(gt=0)] = None,
    retest_of_record_id: Annotated[int | None, Form(gt=0)] = None,
    retest_reason: Annotated[str | None, Form(max_length=1000)] = None,
):
    data = await file.read(MAX_FILE_SIZE + 1)
    if not data or len(data) > MAX_FILE_SIZE:
        raise HTTPException(413, "导入文件必须非空且不超过 20 MiB")
    filename = PurePosixPath((file.filename or "").replace("\\", "/")).name[:255].replace(chr(13), "").replace(chr(10), "").replace('"', "_")
    suffix = PurePosixPath(filename).suffix.casefold()
    if suffix not in ALLOWED_FORMATS:
        raise HTTPException(415, "仅支持 CSV、XLSX 和 XLS 文件")
    try:
        mapping = json.loads(column_mapping or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(422, "column_mapping 必须是 JSON 对象") from exc
    if not isinstance(mapping, dict) or set(mapping) - ALLOWED_MAPPING_FIELDS or any(not isinstance(v, str) or not v.strip() for v in mapping.values()):
        raise HTTPException(422, "列映射必须是允许字段到非空列标题的 JSON 对象")
    template = None
    if template_id is not None:
        template = await db.get(LaboratoryOptocouplerImportTemplate, template_id)
        if template is None or template.status != "active":
            raise HTTPException(409, "所选导入模板不存在或已停用，请重新选择有效模板")
        if template.file_format not in {"any", suffix[1:]}:
            raise HTTPException(422, "导入文件格式与所选模板限定格式不一致")
        mapping = dict(template.column_mapping)
        try:
            mapping = _validate_template_mapping(mapping, template.file_format)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    effective_mapping = _validate_preview_column_mapping({**DEFAULT_MAPPING, **mapping})
    headers, source_rows = _read_export_file(filename, data)
    # Fail fast for missing foreign-key targets; a preview batch must always be traceable to real master data.
    locked_sample = await db.scalar(_locked_import_sample_query(sample_id))
    if locked_sample is None or await db.get(ICProduct, product_id) is None:
        raise HTTPException(404, "客户样品或实验室产品目录不存在")
    if await db.get(Equipment, equipment_id) is None or await db.get(ControlledDocument, method_document_id) is None:
        raise HTTPException(404, "检测设备或受控检测方法不存在")
    if await db.scalar(select(ICOptocouplerSpecification.id).where(
        ICOptocouplerSpecification.product_id == product_id,
        ICOptocouplerSpecification.specification_revision == specification_revision.strip(),
    )) is None:
        raise HTTPException(404, "指定产品规格版本不存在")
    rows = _map_export_rows(headers, source_rows, effective_mapping)
    if not rows:
        raise HTTPException(422, "导入文件必须至少包含一条检测数据行")
    retest_target = None
    if retest_of_record_id is not None:
        retest_target = await db.scalar(select(LaboratoryOptocouplerTestRecord).where(
            LaboratoryOptocouplerTestRecord.id == retest_of_record_id,
        ).with_for_update())
        if retest_target is None:
            raise HTTPException(404, "首次检测记录不存在")
        if retest_target.sample_id != sample_id or retest_target.product_id != product_id:
            raise HTTPException(422, "复测记录必须属于同一客户样品和产品")
        if retest_target.verdict != "fail":
            raise HTTPException(409, "只有首次判定为 FAIL 的检测记录可以发起复测")
        prior_retest_id = await db.scalar(select(LaboratoryOptocouplerRetest.id).where(
            LaboratoryOptocouplerRetest.original_test_record_id == retest_target.id,
        ).limit(1))
        _ensure_retest_target_is_latest_failure(prior_retest_id)
        if retest_target.specification_revision != specification_revision.strip():
            raise HTTPException(409, "复测必须沿用首次失败记录所依据的同一批准规格版本")
        if not retest_reason or len(retest_reason.strip()) < 10:
            raise HTTPException(422, "复测原因至少填写 10 个字符")
        if len(rows) != 1 or (rows[0].get("unit_identifier"), rows[0].get("parameter_code")) != (retest_target.unit_identifier, retest_target.parameter_code):
            raise HTTPException(422, "复测导入文件必须且只能包含与首次失败记录相同单颗编号、检测参数的一条结果")
        _validate_retest_time_order(rows[0].get("measured_at"), retest_target.measured_at)
    elif retest_reason and retest_reason.strip():
        raise HTTPException(422, "填写复测原因时必须同时指定首次失败记录")
    source_sha256 = hashlib.sha256(data).hexdigest()
    prior = await db.scalar(_committed_import_file_query(sample_id, source_sha256))
    if prior is not None:
        raise HTTPException(409, "相同文件已对该样品成功导入，请勿重复导入")
    batch = LaboratoryOptocouplerImportBatch(
        original_filename=filename, file_format=suffix[1:], content_type=file.content_type,
        file_size=len(data), sha256=source_sha256, raw_file_data=data,
        column_mapping={**DEFAULT_MAPPING, **mapping}, source_headers=headers,
        template_id=template.id if template else None,
        template_snapshot=({
            "id": template.id, "template_code": template.template_code, "name": template.name,
            "source_system": template.source_system, "file_format": template.file_format,
            "version": template.version, "column_mapping": mapping,
            "column_mapping_sha256": hashlib.sha256(json.dumps(
                mapping, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")).hexdigest(),
            "activated_by": template.activated_by, "activated_at": template.activated_at.isoformat() if template.activated_at else None,
        } if template else {}),
        retest_of_record_id=retest_target.id if retest_target else None,
        retest_reason=retest_reason.strip() if retest_reason else None,
        sample_id=sample_id, product_id=product_id,
        equipment_id=equipment_id, method_document_id=method_document_id, method_version=method_version.strip(),
        specification_revision=specification_revision.strip(), parsed_rows=rows, row_count=len(rows),
        valid_count=0, invalid_count=len(rows), status="previewed", imported_by=actor.id,
    )
    try:
        sample, _, _, _, spec = await _validate_batch_context(db, batch, actor, sample=locked_sample)
        existing_result = await db.execute(select(
            LaboratoryOptocouplerTestRecord.unit_identifier,
            LaboratoryOptocouplerTestRecord.parameter_code,
        ).where(LaboratoryOptocouplerTestRecord.sample_id == sample.id))
        existing = {(record[0], record[1]) for record in existing_result.all()}
        rows = _validate_import_rows(rows, spec, sample, existing, (retest_target.unit_identifier, retest_target.parameter_code) if retest_target else None)
    except HTTPException as exc:
        for row in rows:
            row["errors"].append(str(exc.detail))
            row["valid"] = False
    batch.parsed_rows = rows
    batch.valid_count = sum(1 for row in rows if row.get("valid"))
    batch.invalid_count = batch.row_count - batch.valid_count
    db.add(batch)
    await db.flush()
    await write_audit(db, actor_user_id=actor.id, action="laboratory.opto_import.preview", entity_type="laboratory_opto_import_batch", entity_id=str(batch.id), details={
        "filename": filename, "sha256": batch.sha256, "rows": batch.row_count,
        "valid": batch.valid_count, "invalid": batch.invalid_count,
        "template_id": batch.template_id,
        "template_code": batch.template_snapshot.get("template_code") if batch.template_snapshot else None,
        "template_version": batch.template_snapshot.get("version") if batch.template_snapshot else None,
        "template_column_mapping_sha256": batch.template_snapshot.get("column_mapping_sha256") if batch.template_snapshot else None,
    })
    await db.commit()
    await db.refresh(batch)
    return _batch_view(batch)


@router.get("")
async def list_import_batches(
    _: Annotated[User, Depends(require_permission("laboratory.opto_tests.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    sample_id: int | None = None,
):
    query = select(LaboratoryOptocouplerImportBatch).order_by(
        LaboratoryOptocouplerImportBatch.imported_at.desc(), LaboratoryOptocouplerImportBatch.id.desc()
    )
    if sample_id is not None:
        query = query.where(LaboratoryOptocouplerImportBatch.sample_id == sample_id)
    batches = await _load_complete_opto_register_rows(db, query)
    return [_batch_view(batch) | {"rows": []} for batch in batches]


@router.get("/paged")
async def list_import_batches_paged(
    _: Annotated[User, Depends(require_permission("laboratory.opto_tests.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    sample_id: int | None = None,
    limit: int = 100,
    offset: int = 0,
):
    if not 1 <= limit <= 500 or offset < 0:
        raise HTTPException(422, "limit must be between 1 and 500 and offset must be non-negative")
    filtered = select(LaboratoryOptocouplerImportBatch)
    if sample_id is not None:
        filtered = filtered.where(LaboratoryOptocouplerImportBatch.sample_id == sample_id)
    total = int(await db.scalar(select(func.count()).select_from(filtered.subquery())) or 0)
    items = list((await db.scalars(
        filtered.order_by(
            LaboratoryOptocouplerImportBatch.imported_at.desc(),
            LaboratoryOptocouplerImportBatch.id.desc(),
        ).offset(offset).limit(limit)
    )).all())
    return {"items": [_batch_view(batch) | {"rows": []} for batch in items],
            "total": total, "limit": limit, "offset": offset,
            "has_more": offset + len(items) < total}


@router.get("/{batch_id}")
async def get_import_batch(
    batch_id: int,
    _: Annotated[User, Depends(require_permission("laboratory.opto_tests.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    batch = await db.get(LaboratoryOptocouplerImportBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "导入批次不存在")
    return _batch_view(batch)


@router.get("/{batch_id}/source")
async def download_original_export(
    batch_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.opto_tests.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    batch = await db.get(LaboratoryOptocouplerImportBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "导入批次不存在")
    source_content = _verified_source_content(batch.raw_file_data, batch.sha256)
    await write_audit(db, actor_user_id=actor.id, action="laboratory.opto_import.source.download", entity_type="laboratory_opto_import_batch", entity_id=str(batch.id), details=_opto_import_source_download_audit_details(batch))
    await db.commit()
    return Response(
        content=source_content,
        media_type=batch.content_type or "application/octet-stream",
        headers={
            "Content-Disposition": _attachment_content_disposition(batch.original_filename),
            "X-Content-SHA256": batch.sha256,
        },
    )


@router.post("/{batch_id}/commit")
async def commit_import_batch(
    batch_id: int,
    actor: Annotated[User, Depends(require_permission("laboratory.opto_tests.execute"))],
    db: Annotated[AsyncSession, Depends(get_db)],
):
    batch, locked_sample = await _lock_import_batch_after_sample(db, batch_id)
    if batch is None:
        raise HTTPException(404, "导入批次不存在")
    if batch.status != "previewed":
        raise HTTPException(409, "只有待确认的预览批次可以导入，已导入批次不可重复提交")
    _verify_import_batch_integrity(batch)
    if batch.invalid_count or batch.valid_count != batch.row_count:
        raise HTTPException(409, "批次存在校验失败行，必须先修正源文件并重新预览")
    sample, _, method, _, spec = await _validate_batch_context(db, batch, actor, sample=locked_sample)
    now = datetime.now(timezone.utc)
    prior_committed_file = await db.scalar(
        _committed_import_file_query(batch.sample_id, batch.sha256, exclude_batch_id=batch.id)
    )
    if prior_committed_file is not None:
        raise HTTPException(409, "该原始文件已对当前样品成功导入，禁止通过其他预览批次重复提交")
    retest_target = None
    retest_target_key = None
    if batch.retest_of_record_id is not None:
        retest_target = await db.scalar(select(LaboratoryOptocouplerTestRecord).where(
            LaboratoryOptocouplerTestRecord.id == batch.retest_of_record_id,
        ).with_for_update())
        if retest_target is None or retest_target.verdict != "fail":
            raise HTTPException(409, "首次失败记录不存在或已不再满足复测条件")
        prior_retest_id = await db.scalar(select(LaboratoryOptocouplerRetest.id).where(
            LaboratoryOptocouplerRetest.original_test_record_id == retest_target.id,
        ).with_for_update().limit(1))
        _ensure_retest_target_is_latest_failure(prior_retest_id)
        if (retest_target.sample_id, retest_target.product_id) != (batch.sample_id, batch.product_id):
            raise HTTPException(409, "复测批次与首次失败记录的样品或产品不一致")
        if retest_target.specification_revision != batch.specification_revision:
            raise HTTPException(409, "复测批次必须沿用首次失败记录所依据的同一批准规格版本")
        if not batch.retest_reason or len(batch.retest_reason.strip()) < 10:
            raise HTTPException(409, "复测批次缺少有效复测原因")
        if len(batch.parsed_rows) != 1 or (batch.parsed_rows[0].get("unit_identifier"), batch.parsed_rows[0].get("parameter_code")) != (retest_target.unit_identifier, retest_target.parameter_code):
            raise HTTPException(409, "复测批次内容与首次失败记录不匹配")
        # When the source export omits a measurement timestamp, the committed
        # record uses this exact UTC commit time; validate that fallback too.
        _validate_retest_time_order(
            batch.parsed_rows[0].get("measured_at") or now.isoformat(),
            retest_target.measured_at,
        )
        retest_target_key = (retest_target.unit_identifier, retest_target.parameter_code)
    existing_result = await db.execute(select(
        LaboratoryOptocouplerTestRecord.unit_identifier,
        LaboratoryOptocouplerTestRecord.parameter_code,
    ).where(LaboratoryOptocouplerTestRecord.sample_id == sample.id))
    existing = {(record[0], record[1]) for record in existing_result.all()}
    checked = _validate_import_rows(batch.parsed_rows, spec, sample, existing, retest_target_key)
    if any(not row.get("valid") for row in checked):
        await write_audit(
            db, actor_user_id=actor.id, action="laboratory.opto_import.preview_revalidation_failed",
            entity_type="laboratory_opto_import_batch", entity_id=str(batch.id),
            details={
                "sha256": batch.sha256,
                "row_count": batch.row_count,
                "invalid_source_rows": [
                    {"source_row": row.get("source_row"), "errors": row.get("errors", [])}
                    for row in checked if not row.get("valid")
                ],
                "note": "Original preview evidence was preserved; a new preview is required.",
            },
        )
        await db.commit()
        raise HTTPException(409, "预览后样品或检测依据发生变化；原始预览证据已保留，请重新上传并预览后再提交")
    imported_record_ids: list[int] = []
    for row in checked:
        measured_at = datetime.fromisoformat(row["measured_at"]) if row.get("measured_at") else now
        qualification_snapshot = await _capture_personnel_qualification_snapshot(
            db,
            user_id=actor.id,
            test_types=_required_authorization_test_types(row["parameter_code"]),
            method_code=method.document_code,
            at=measured_at,
        )
        item = LaboratoryOptocouplerTestRecord(
            sample_id=sample.id, product_id=batch.product_id, unit_identifier=row["unit_identifier"],
            parameter_code=row["parameter_code"], test_stage=_authorization_test_type(row["parameter_code"]), measured_value=row["measured_value"],
            raw_readings=row["raw_readings"], import_batch_id=batch.id, source_file_row=row["source_row"], measurement_time_basis=row["measurement_time_basis"], source_verdict=row["source_verdict"], unit=row["unit"], lower_limit=row["lower_limit"],
            upper_limit=row["upper_limit"], verdict=row["verdict"], failure_category=row["failure_category"],
            test_conditions=row["test_conditions"], equipment_id=batch.equipment_id,
            method_document_id=batch.method_document_id, method_version=batch.method_version,
            specification_revision=batch.specification_revision, recorded_by=actor.id,
            measured_at=measured_at,
        )
        db.add(item)
        await db.flush()
        imported_record_ids.append(item.id)
        await write_audit(
            db,
            actor_user_id=actor.id,
            action="laboratory.optocoupler_test.record",
            entity_type="laboratory_optocoupler_test_record",
            entity_id=str(item.id),
            details=_opto_test_record_audit_details(
                item,
                sample_code=sample.sample_code,
                test_type=_authorization_test_type(row["parameter_code"]),
                personnel_qualification_snapshot=qualification_snapshot,
            ),
        )
        if retest_target is not None:
            db.add(LaboratoryOptocouplerRetest(
                original_test_record_id=retest_target.id, retest_test_record_id=item.id,
                reason=batch.retest_reason, initiated_by=actor.id, created_at=now,
            ))
            # The database retest guard requires the source batch to remain previewed
            # while the immutable retest edge is inserted. Flush it before marking
            # the batch committed later in this transaction.
            await db.flush()
            await write_audit(db, actor_user_id=actor.id, action="laboratory.opto_retest.imported", entity_type="laboratory_optocoupler_retest", entity_id=str(item.id), details={"original_record_id": retest_target.id, "retest_record_id": item.id, "reason": batch.retest_reason, "import_batch_id": batch.id, "source_row": row["source_row"]})
        if item.verdict == "fail":
            nc = Nonconformity(
                nc_code=f"LAB-OPTO-NC-{item.id:08d}",
                title=f"客户送检光耦检测不符合：{sample.sample_code} / {item.unit_identifier} / {item.parameter_code}",
                description=f"由测试系统文件导入的独立实验室检测记录 #{item.id} 触发。样品={sample.sample_code}，单颗={item.unit_identifier}，参数={item.parameter_code}，失效分类={item.failure_category}，实测值={item.measured_value} {item.unit}，批准限值={item.lower_limit}～{item.upper_limit} {item.unit}。该结果不自动代表客户整批报废或制造端隔离。",
                source="laboratory_optocoupler_test", sample_id=sample.id, risk_level="medium",
                laboratory_optocoupler_test_record_id=item.id, created_by=actor.id,
            )
            db.add(nc)
            await db.flush()
            db.add(NonconformityEvent(nonconformity_id=nc.id, event_type="created", actor_id=actor.id, details={"nc_code": nc.nc_code}))
            await db.flush()
            await write_audit(db, actor_user_id=actor.id, action="laboratory.opto_import.nonconformity.create", entity_type="nonconformity", entity_id=str(nc.id), details=_build_import_nonconformity_source_details(batch=batch, record=item, sample=sample))
    if sample.status == "accepted_for_testing":
        sample.status = "in_testing"
    batch.status = "committed"
    batch.committed_by = actor.id
    batch.committed_at = now
    await write_audit(db, actor_user_id=actor.id, action="laboratory.opto_import.commit", entity_type="laboratory_opto_import_batch", entity_id=str(batch.id), details={
        "sha256": batch.sha256, "rows_imported": batch.row_count, "sample_id": sample.id,
        "imported_record_ids": imported_record_ids,
        "source_rows": [row["source_row"] for row in checked],
        "template_id": batch.template_id,
        "template_code": batch.template_snapshot.get("template_code") if batch.template_snapshot else None,
        "template_version": batch.template_snapshot.get("version") if batch.template_snapshot else None,
        "template_column_mapping_sha256": batch.template_snapshot.get("column_mapping_sha256") if batch.template_snapshot else None,
    })
    await db.commit()
    await db.refresh(batch)
    return _batch_view(batch)
