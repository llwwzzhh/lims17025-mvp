#!/usr/bin/env python3
"""Generate blank Excel master-data migration templates plus clearly isolated demo examples."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


TEMPLATES = {
    "customers": {
        "headers": ["customer_code", "name", "contact_name", "email", "phone", "address"],
        "labels": ["客户编号（必填）", "客户名称（必填）", "联系人", "邮箱", "电话", "地址"],
        "demo": ["DEMO-CUST-001", "【演示】虚构光耦客户（非真实客户）", "演示联系人", "", "", "演示地址，不对应真实地点"],
    },
    "equipment": {
        "headers": ["equipment_code", "name", "model", "serial_number", "location", "calibration_due_at", "maintenance_due_at", "notes"],
        "labels": ["设备编号（必填）", "设备名称（必填）", "型号", "序列号", "位置", "校准到期时间（ISO 日期/时间）", "维护到期时间（ISO 日期/时间）", "备注"],
        "demo": ["DEMO-EQ-001", "【演示】光功率计（非真实资产）", "DEMO-MODEL", "DEMO-SN-001", "演示区", "", "", "演示数据，不代表真实设备或校准状态"],
    },
    "personnel": {
        "headers": ["username", "full_name"],
        "labels": ["登录用户名（必填）", "人员姓名（必填）"],
        "demo": ["demo.operator", "【演示】检测人员（非真实人员）"],
    },
    "test_templates": {
        "headers": ["template_code", "name", "test_type", "parameters_json", "acceptance_criteria_json"],
        "labels": ["模板编号（必填）", "模板名称（必填）", "检测类型（必填）", "参数 JSON 对象", "验收准则 JSON 对象"],
        "demo": ["DEMO-CTR-FINAL-001", "【演示】光耦终检模板（无真实限值）", "final", json.dumps({"demo_only": True}, ensure_ascii=False), json.dumps({"demo_only": True, "limits_configured": False}, ensure_ascii=False)],
    },
}


def create_workbook(name: str, config: dict, destination: Path) -> None:
    workbook = Workbook()
    data = workbook.active
    data.title = "导入数据"
    data.append(config["headers"])
    data.freeze_panes = "A2"
    data.auto_filter.ref = f"A1:{get_column_letter(len(config['headers']))}1"
    for cell in data[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="3158A5")
    for index, header in enumerate(config["headers"], start=1):
        data.column_dimensions[get_column_letter(index)].width = max(18, min(36, len(header) * 2 + 8))

    instructions = workbook.create_sheet("填写说明")
    instructions.append(["字段", "中文说明", "规则"])
    for cell in instructions[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="3158A5")
    for header, label in zip(config["headers"], config["labels"]):
        required = "必填" if "必填" in label else "可选"
        instructions.append([header, label, required])
    instructions.append([])
    instructions.append(["重要", "只填写“导入数据”工作表；不要改动英文表头。", "本工具默认仅预检；只有显式 --apply 才写入。"])
    instructions.append(["人员", "导入人员账号默认停用、无角色；管理员须另行设置密码、分配角色并完成能力授权。", "不会自动启用账号。"])
    instructions.append(["检测模板", "导入模板默认停用；必须由实验室按受控方法、产品规格和审批流程配置/审核。", "不得把示例参数当成真实限值。"])
    instructions.append(["重复数据", "已存在的唯一编号不会覆盖；任何错误会阻止整个文件写入。", "请先修正错误报告再重新预检。"])

    demo = workbook.create_sheet("演示样例（非真实）")
    demo.append(config["headers"])
    demo.append(config["demo"])
    demo.append(["仅供说明", "此工作表永远不会被导入；导入器只读取“导入数据”。"])
    for cell in demo[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="A64B3C")
    destination.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(destination)
    workbook.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="生成客户、设备、人员和检测模板 Excel 主数据导入工作簿。")
    parser.add_argument("--output-dir", type=Path, default=Path("/tmp/lims-master-data-templates"))
    args = parser.parse_args()
    for name, config in TEMPLATES.items():
        path = args.output_dir / f"{name}-master-data-template.xlsx"
        create_workbook(name, config, path)
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
