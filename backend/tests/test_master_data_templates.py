"""Tests for generated master-data onboarding workbooks."""
import openpyxl

from app.master_data_templates import TEMPLATES, create_workbook, main


def test_generator_creates_all_four_workbooks_with_isolated_demo_sheet(tmp_path, monkeypatch):
    monkeypatch.setattr(
        "sys.argv",
        ["master_data_templates", "--output-dir", str(tmp_path)],
    )
    assert main() == 0
    expected = {
        "customers-master-data-template.xlsx",
        "equipment-master-data-template.xlsx",
        "personnel-master-data-template.xlsx",
        "test_templates-master-data-template.xlsx",
    }
    assert {path.name for path in tmp_path.glob("*.xlsx")} == expected

    for filename in expected:
        workbook = openpyxl.load_workbook(tmp_path / filename, read_only=True)
        assert workbook.sheetnames == ["导入数据", "填写说明", "演示样例（非真实）"]
        assert workbook["导入数据"].max_row == 1
        assert "【演示】" in str(workbook["演示样例（非真实）"]["A2"].value) or filename == "personnel-master-data-template.xlsx"
        workbook.close()


def test_template_catalog_is_limited_to_supported_master_data():
    assert set(TEMPLATES) == {"customers", "equipment", "personnel", "test_templates"}
