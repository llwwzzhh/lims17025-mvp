import csv

import openpyxl

from app.master_data_import import build_model_values, read_source, validate_rows, write_error_report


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



def test_imported_equipment_is_out_of_service_until_calibration_review():
    values = build_model_values("equipment", {
        "equipment_code": "DEMO-EQ-002",
        "name": "【演示】示波器",
        "source_row": 2,
    }, actor_id=7)
    assert values["status"] == "out_of_service"
    assert values["created_by"] == 7


def test_imported_personnel_is_inactive_and_has_no_roles():
    values = build_model_values("personnel", {
        "username": "demo.staff",
        "full_name": "【演示】员工",
        "source_row": 2,
    }, actor_id=7)
    assert values["is_active"] is False
    assert "roles" not in values
    assert values["password_hash"]


def test_imported_test_template_is_inactive_and_keeps_json_objects():
    values = build_model_values("test_templates", {
        "template_code": "DEMO-TPL-002",
        "name": "【演示】无真实限值模板",
        "test_type": "final",
        "parameters_json": {"demo_only": True},
        "acceptance_criteria_json": {"limits_configured": False},
        "source_row": 2,
    }, actor_id=7)
    assert values["is_active"] is False
    assert values["parameters"] == {"demo_only": True}
    assert values["acceptance_criteria"] == {"limits_configured": False}

def test_legacy_xls_dates_are_parsed_as_timezone_aware(tmp_path):
    import datetime
    import xlwt

    path = tmp_path / "equipment.xls"
    workbook = xlwt.Workbook()
    sheet = workbook.add_sheet("Equipment")
    headers = ["equipment_code", "name", "calibration_due_at"]
    for col, header in enumerate(headers):
        sheet.write(0, col, header)
    date_style = xlwt.easyxf(num_format_str="YYYY-MM-DD")
    sheet.write(1, 0, "DEMO-EQ-XLS-001")
    sheet.write(1, 1, "【演示】XLS 设备")
    sheet.write(1, 2, datetime.datetime(2027, 1, 31), date_style)
    workbook.save(str(path))

    rows = read_source(path)
    valid, errors = validate_rows("equipment", rows)
    assert errors == []
    assert valid[0]["calibration_due_at"].tzinfo is not None
