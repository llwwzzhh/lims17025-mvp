"""Validated, non-destructive master-data migration CLI for the independent laboratory."""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import secrets
import shutil
import sys
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import openpyxl
import xlrd
from sqlalchemy import select

from app.core.config import settings
from app.core.security import hash_password
from app.db import SessionLocal, engine
from app.models.core import Customer, Equipment, TestTemplate
from app.models.identity import AuditLog, Role, User


@dataclass(frozen=True)
class Field:
    key: str
    required: bool = False
    max_length: int = 255
    kind: str = "text"


SCHEMAS: dict[str, tuple[Field, ...]] = {
    "customers": (
        Field("customer_code", True, 40), Field("name", True, 200),
        Field("contact_name", False, 160), Field("email", False, 254),
        Field("phone", False, 40), Field("address", False, 2000),
    ),
    "equipment": (
        Field("equipment_code", True, 60), Field("name", True, 200),
        Field("model", False, 120), Field("serial_number", False, 120),
        Field("location", False, 200), Field("calibration_due_at", False, 40, "datetime"),
        Field("maintenance_due_at", False, 40, "datetime"), Field("notes", False, 2000),
    ),
    "personnel": (Field("username", True, 80), Field("full_name", True, 160)),
    "test_templates": (
        Field("template_code", True, 60), Field("name", True, 200),
        Field("test_type", True, 100), Field("parameters_json", False, 10000, "json"),
        Field("acceptance_criteria_json", False, 10000, "json"),
    ),
}

MODELS = {
    "customers": (Customer, "customer_code"),
    "equipment": (Equipment, "equipment_code"),
    "personnel": (User, "username"),
    "test_templates": (TestTemplate, "template_code"),
}


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value).strip()


def read_source(path: Path) -> list[dict[str, Any]]:
    if path.is_symlink() or not path.is_file():
        raise ValueError("源文件必须是存在的普通文件，不能是符号链接。")
    suffix = path.suffix.lower()
    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if not reader.fieldnames:
                raise ValueError("CSV 缺少表头。")
            return [{str(k).strip(): v for k, v in row.items() if k is not None} for row in reader]
    if suffix == ".xlsx":
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=True)
        sheet = workbook["导入数据"] if "导入数据" in workbook.sheetnames else workbook[workbook.sheetnames[0]]
        iterator = sheet.iter_rows(values_only=True)
        headers = [str(value).strip() if value is not None else "" for value in next(iterator, ())]
        if not any(headers):
            raise ValueError("Excel 导入工作表缺少表头。")
        rows = []
        for values in iterator:
            if not any(value is not None and str(value).strip() for value in values):
                continue
            rows.append({header: value for header, value in zip(headers, values) if header})
        workbook.close()
        return rows
    if suffix == ".xls":
        workbook = xlrd.open_workbook(str(path), on_demand=True)
        sheet = workbook.sheet_by_index(0)
        headers = [str(sheet.cell_value(0, col)).strip() for col in range(sheet.ncols)]
        if not any(headers):
            raise ValueError("XLS 缺少表头。")
        rows = []
        for row_index in range(1, sheet.nrows):
            values = []
            for col in range(sheet.ncols):
                cell = sheet.cell(row_index, col)
                if cell.ctype == xlrd.XL_CELL_DATE:
                    values.append(xlrd.xldate_as_datetime(cell.value, workbook.datemode))
                elif cell.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    values.append(None)
                else:
                    values.append(cell.value)
            if not any(value is not None and str(value).strip() for value in values):
                continue
            rows.append({header: value for header, value in zip(headers, values) if header})
        workbook.release_resources()
        return rows
    raise ValueError("仅支持 .xlsx、.xls 和 .csv 文件。")


def validate_rows(data_type: str, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    if data_type not in SCHEMAS:
        raise ValueError(f"不支持的主数据类型：{data_type}")
    schema = SCHEMAS[data_type]
    expected = {field.key for field in schema}
    valid: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    unique_key = MODELS[data_type][1]

    for row_number, raw in enumerate(rows, start=2):
        unknown = set(raw) - expected
        for key in sorted(unknown):
            if key:
                errors.append({"row": row_number, "field": key, "code": "unknown_column", "message": "模板中不存在此列，请核对表头。"})
        item: dict[str, Any] = {}
        row_invalid = False
        for field in schema:
            value = raw.get(field.key)
            text = _cell_text(value)
            if not text:
                if field.required:
                    errors.append({"row": row_number, "field": field.key, "code": "required", "message": "必填字段不能为空。"})
                    row_invalid = True
                continue
            if field.kind == "datetime":
                try:
                    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
                    item[field.key] = parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
                except ValueError:
                    errors.append({"row": row_number, "field": field.key, "code": "invalid_datetime", "message": "日期时间须为 ISO 格式，例如 2026-12-31 或 2026-12-31T10:00:00+08:00。"})
                    row_invalid = True
            elif field.kind == "json":
                try:
                    parsed_json = json.loads(text)
                    if not isinstance(parsed_json, dict):
                        raise ValueError("JSON root must be an object")
                    item[field.key] = parsed_json
                except (json.JSONDecodeError, ValueError):
                    errors.append({"row": row_number, "field": field.key, "code": "invalid_json", "message": "须填写合法 JSON 对象；留空表示空对象。"})
                    row_invalid = True
            else:
                if len(text) > field.max_length:
                    errors.append({"row": row_number, "field": field.key, "code": "too_long", "message": f"长度不能超过 {field.max_length} 个字符。"})
                    row_invalid = True
                else:
                    item[field.key] = text
        if data_type == "customers" and item.get("email") and "@" not in item["email"]:
            errors.append({"row": row_number, "field": "email", "code": "invalid_email", "message": "邮箱格式不正确。"})
            row_invalid = True
        key = item.get(unique_key)
        if key:
            normalized = str(key).casefold()
            if normalized in seen:
                errors.append({"row": row_number, "field": unique_key, "code": "duplicate_in_file", "message": f"与文件第 {seen[normalized]} 行重复。"})
                row_invalid = True
            else:
                seen[normalized] = row_number
        if not row_invalid:
            valid.append({"source_row": row_number, **item})
    return valid, errors


def write_error_report(path: Path, errors: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["row", "field", "code", "message"])
        writer.writeheader()
        writer.writerows(errors)


def build_model_values(data_type: str, row: dict[str, Any], actor_id: int) -> dict[str, Any]:
    values = {key: value for key, value in row.items() if key != "source_row"}
    if data_type == "personnel":
        values.update(password_hash=hash_password(secrets.token_urlsafe(48)), is_active=False)
    elif data_type == "test_templates":
        values = {
            "template_code": values["template_code"],
            "name": values["name"],
            "test_type": values["test_type"],
            "parameters": values.get("parameters_json", {}),
            "acceptance_criteria": values.get("acceptance_criteria_json", {}),
            "is_active": False,
            "created_by": actor_id,
        }
    elif data_type == "equipment":
        values.update(created_by=actor_id, status="out_of_service")
    return values


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


async def import_master_data(data_type: str, source: Path, report: Path, apply: bool, actor_username: str | None) -> int:
    rows = read_source(source)
    valid, errors = validate_rows(data_type, rows)
    if not rows:
        errors.append({"row": 0, "field": "", "code": "empty_file", "message": "文件中没有可导入的数据行。"})
    model, unique_key = MODELS[data_type]
    source_hash = sha256_file(source)

    async with SessionLocal() as session:
        keys = [row[unique_key] for row in valid]
        if keys:
            existing = await session.scalars(select(getattr(model, unique_key)).where(getattr(model, unique_key).in_(keys)))
            existing_keys = {str(value).casefold() for value in existing}
            for row in valid:
                if str(row[unique_key]).casefold() in existing_keys:
                    errors.append({"row": row["source_row"], "field": unique_key, "code": "already_exists", "message": "数据库中已存在相同唯一编号；本工具不覆盖现有记录。"})
        actor = None
        if apply:
            if not actor_username:
                errors.append({"row": 0, "field": "actor_username", "code": "required", "message": "实际写入必须提供有效管理员用户名。"})
            else:
                actor = await session.scalar(
                    select(User).where(
                        User.username == actor_username,
                        User.is_active.is_(True),
                        User.roles.any(Role.key == "admin"),
                    )
                )
                if actor is None:
                    errors.append({"row": 0, "field": "actor_username", "code": "admin_required", "message": "实际写入要求已启用的系统管理员账号。"})
        if errors:
            write_error_report(report, errors)
            print(f"校验未通过：{len(errors)} 项错误；未写入任何记录。错误报告：{report}")
            return 2
        if not apply:
            write_error_report(report, [])
            print(f"预检通过：{len(valid)} 行；未写入数据库。错误报告（空）：{report}")
            return 0

        storage_root = Path(settings.attachment_storage_root).resolve()
        archive_dir = storage_root / "master-data-imports"
        archive_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        archived_name = f"{datetime.now().strftime('%Y%m%dT%H%M%SZ')}-{source_hash[:16]}-{secrets.token_hex(4)}-{source.name}"
        archived_path = archive_dir / archived_name
        shutil.copyfile(source, archived_path)
        archived_path.chmod(0o600)

        for row in valid:
            values = build_model_values(data_type, row, actor.id)
            session.add(model(**values))
            session.add(AuditLog(
                actor_user_id=actor.id,
                action="master_data.import.create",
                entity_type=data_type,
                entity_id=str(row[unique_key]),
                details={"source_filename": source.name, "source_sha256": source_hash, "source_row": row["source_row"], "archive_name": archived_name},
            ))
        session.add(AuditLog(
            actor_user_id=actor.id,
            action="master_data.import.batch",
            entity_type=data_type,
            entity_id=None,
            details={"source_filename": source.name, "source_sha256": source_hash, "created_count": len(valid), "archive_name": archived_name},
        ))
        await session.commit()

    write_error_report(report, [])
    print(f"已导入 {len(valid)} 行 {data_type} 主数据；人员账号和检测模板均保持停用，须另行审核/授权。")
    print(f"原始文件已归档并记录 SHA-256：{source_hash}")
    print(f"错误报告：{report}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="预检或导入客户、设备、人员和检测模板主数据。默认只预检，不写数据库。")
    parser.add_argument("--type", choices=sorted(SCHEMAS), required=True, dest="data_type")
    parser.add_argument("--file", required=True, type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--apply", action="store_true", help="显式确认写入；默认只预检。")
    parser.add_argument("--actor-username", help="实际写入时用于审计的已启用系统管理员用户名。")
    args = parser.parse_args()
    report = args.report or Path(str(args.file) + ".errors.csv")
    if args.file.resolve() == report.resolve():
        parser.error("--report must not overwrite the source file")

    async def run() -> int:
        try:
            return await import_master_data(args.data_type, args.file, report, args.apply, args.actor_username)
        finally:
            await engine.dispose()

    try:
        return asyncio.run(run())
    except (OSError, ValueError, UnicodeDecodeError, zipfile.BadZipFile, openpyxl.utils.exceptions.InvalidFileException, xlrd.biffh.XLRDError) as exc:
        write_error_report(report, [{"row": 0, "field": "", "code": "file_error", "message": str(exc)}])
        print(f"文件读取失败；错误报告：{report}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
