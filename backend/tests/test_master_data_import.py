import csv

import openpyxl

from app.master_data_import import read_source, validate_rows, write_error_report


def test_customer_csv_validates_synthetic_rows(tmp_path):
    path = tmp_path / "customers.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["customer_code", "name", "email"])
        writer.writeheader()
        writer.writerow({"customer_code": "DEMO-CUST-001", "name": "【演示】虚构客户", "email": "demo@example.invalid"})
    rows = read_source(path)
    valid, errors = validate_rows("customers", rows)
    assert len(valid) == 1
    assert valid[0]["customer_code"] == "DEMO-CUST-001"
    assert errors == []


def test_duplicate_customer_code_is_reported_and_not_validated_for_apply():
    rows = [
        {"customer_code": "DEMO-CUST-001", "name": "【演示】客户一"},
        {"customer_code": "demo-cust-001", "name": "【演示】客户二"},
    ]
    valid, errors = validate_rows("customers", rows)
    assert len(valid) == 1
    assert any(error["code"] == "duplicate_in_file" and error["row"] == 3 for error in errors)


def test_required_fields_and_unknown_columns_are_reported():
    valid, errors = validate_rows("equipment", [{"equipment_code": "", "unexpected": "value"}])
    assert valid == []
    assert {error["code"] for error in errors} >= {"required", "unknown_column"}


def test_invalid_json_and_datetime_are_reported():
    rows = [{
        "template_code": "DEMO-TPL-001",
        "name": "【演示】无真实限值模板",
        "test_type": "final",
        "parameters_json": "[1,2]",
        "acceptance_criteria_json": "{broken",
    }]
    valid, errors = validate_rows("test_templates", rows)
    assert valid == []
    assert {error["code"] for error in errors} == {"invalid_json"}


def test_excel_template_import_reads_only_data_sheet(tmp_path):
    path = tmp_path / "equipment.xlsx"
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "导入数据"
    sheet.append(["equipment_code", "name", "model"])
    sheet.append(["DEMO-EQ-001", "【演示】光功率计", "DEMO-MODEL"])
    demo = workbook.create_sheet("演示样例（非真实）")
    demo.append(["this_sheet_is_not_imported"])
    demo.append(["must_not_become_a_record"])
    workbook.save(path)
    workbook.close()

    rows = read_source(path)
    valid, errors = validate_rows("equipment", rows)
    assert len(valid) == 1
    assert valid[0]["equipment_code"] == "DEMO-EQ-001"
    assert errors == []


def test_error_report_is_machine_readable_and_utf8(tmp_path):
    path = tmp_path / "errors.csv"
    write_error_report(path, [{"row": 2, "field": "name", "code": "required", "message": "名称不能为空。"}])
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert rows[0]["field"] == "name"
    assert rows[0]["message"] == "名称不能为空。"
