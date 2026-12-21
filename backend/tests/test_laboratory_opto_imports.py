import io
import unittest
import zipfile
from types import SimpleNamespace

from openpyxl import Workbook

from app.api.laboratory_opto_imports import (
    DEFAULT_MAPPING,
    _normalize_header,
    _map_export_rows,
    _locked_import_batch_query,
    _committed_import_file_query,
    _lock_import_batch_after_sample,
    _locked_import_sample_query,
    _locked_import_equipment_query,
    _locked_import_method_query,
    _locked_import_specification_query,
    _parse_conditions,
    _parse_numeric_cell,
    _parse_raw_readings,
    _parse_source_timestamp,
    _normalize_source_verdict,
    _read_export_file,
    _validate_xlsx_container,
    _validate_import_rows,
    _detect_import_row_warnings,
    _validate_template_mapping,
    _validate_preview_column_mapping,
    _verified_source_content,
    _attachment_content_disposition,
    _verify_import_batch_integrity,
    _required_import_authorization_types,
    _validate_import_method_version,
    _validate_import_equipment_readiness,
    _ensure_source_parse_errors_preserved,
    _validate_retest_time_order,
    _ensure_retest_target_is_latest_failure,
    _validate_template_snapshot,
    _build_import_nonconformity_source_details,
    _opto_import_source_download_audit_details,
)


class LaboratoryOptocouplerImportParserTests(unittest.TestCase):
    def test_retest_relationship_allows_only_one_direct_retest_per_original_failure(self):
        from sqlalchemy import UniqueConstraint
        from app.models.optocoupler import LaboratoryOptocouplerRetest

        constraints = {
            constraint.name: tuple(constraint.columns.keys())
            for constraint in LaboratoryOptocouplerRetest.__table__.constraints
            if isinstance(constraint, UniqueConstraint)
        }
        self.assertEqual(
            constraints.get("uq_lab_opto_retest_single_followup"),
            ("original_test_record_id",),
        )
        self.assertEqual(
            constraints.get("uq_lab_opto_retest_record"),
            ("retest_test_record_id",),
        )

    def test_import_batch_commit_requires_positive_actor_and_aware_timestamp_at_model_layer(self):
        from datetime import datetime, timezone
        from sqlalchemy.orm.attributes import set_committed_value
        from app.models.optocoupler import (
            LaboratoryOptocouplerImportBatch,
            _guard_opto_import_batch_update,
        )

        def pending_batch():
            batch = LaboratoryOptocouplerImportBatch()
            set_committed_value(batch, "status", "previewed")
            set_committed_value(batch, "committed_by", None)
            set_committed_value(batch, "committed_at", None)
            batch.status = "committed"
            batch.committed_by = 17
            batch.committed_at = datetime.now(timezone.utc)
            return batch

        valid = pending_batch()
        _guard_opto_import_batch_update(None, None, valid)

        naive_timestamp = pending_batch()
        naive_timestamp.committed_at = datetime(2026, 12, 10, 10, 0)
        with self.assertRaisesRegex(ValueError, "timezone-aware timestamp"):
            _guard_opto_import_batch_update(None, None, naive_timestamp)

        boolean_actor = pending_batch()
        boolean_actor.committed_by = True
        with self.assertRaisesRegex(ValueError, "positive actor"):
            _guard_opto_import_batch_update(None, None, boolean_actor)

    def test_boolean_spreadsheet_cells_are_not_accepted_as_measurements(self):
        for value in (True, False):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    _parse_numeric_cell(value)
        self.assertEqual(_parse_numeric_cell(1), 1.0)
        self.assertEqual(_parse_numeric_cell("1,25"), 1.25)

    def test_auto_created_nonconformity_captures_exact_import_source_evidence(self):
        from fastapi import HTTPException

        batch = SimpleNamespace(
            id=31, original_filename="ATE-export.csv", sha256="a" * 64,
        )
        sample = SimpleNamespace(id=7, sample_code="SAMPLE-007")
        record = SimpleNamespace(
            id=88, import_batch_id=31, sample_id=7, source_file_row=14,
            parameter_code="VCE", unit_identifier="U-009",
        )
        details = _build_import_nonconformity_source_details(
            batch=batch, record=record, sample=sample,
        )
        self.assertEqual(details, {
            "record_id": 88, "import_batch_id": 31,
            "source_filename": "ATE-export.csv", "source_file_sha256": "a" * 64,
            "source_file_row": 14, "sample_id": 7, "sample_code": "SAMPLE-007",
            "parameter_code": "VCE", "unit_identifier": "U-009",
        })

        record.source_file_row = 1
        with self.assertRaises(HTTPException) as invalid_row:
            _build_import_nonconformity_source_details(
                batch=batch, record=record, sample=sample,
            )
        self.assertEqual(invalid_row.exception.status_code, 409)

        record.source_file_row = 14
        record.import_batch_id = 32
        with self.assertRaises(HTTPException):
            _build_import_nonconformity_source_details(
                batch=batch, record=record, sample=sample,
            )



    def test_import_requires_exact_independently_approved_method_version(self):
        from datetime import datetime, timezone
        from fastapi import HTTPException

        method = SimpleNamespace(id=4, status="active", current_version="A")
        approved = SimpleNamespace(
            document_id=4, version="A", status="approved",
            approved_by=9, approved_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        self.assertIs(_validate_import_method_version(method, approved, "A"), method)

        invalid_versions = (
            None,
            SimpleNamespace(document_id=4, version="A", status="draft", approved_by=None, approved_at=None),
            SimpleNamespace(document_id=4, version="A", status="approved", approved_by=None, approved_at=approved.approved_at),
            SimpleNamespace(document_id=4, version="A", status="approved", approved_by=9, approved_at=None),
            SimpleNamespace(document_id=5, version="A", status="approved", approved_by=9, approved_at=approved.approved_at),
            SimpleNamespace(document_id=4, version="B", status="approved", approved_by=9, approved_at=approved.approved_at),
        )
        for version_record in invalid_versions:
            with self.subTest(version_record=version_record):
                with self.assertRaises(HTTPException) as raised:
                    _validate_import_method_version(method, version_record, "A")
                self.assertEqual(raised.exception.status_code, 409)

        with self.assertRaises(HTTPException):
            _validate_import_method_version(
                SimpleNamespace(id=4, status="retired", current_version="A"), approved, "A",
            )

    def test_import_integrity_rejects_removed_source_parse_errors(self):
        from fastapi import HTTPException

        reparsed = [{"source_row": 2, "errors": ["测量值必须是有限数值"]}]
        valid_preview = [{"source_row": 2, "errors": ["测量值必须是有限数值"], "valid": False}]
        _ensure_source_parse_errors_preserved(reparsed, valid_preview)

        tampered_previews = (
            [{"source_row": 2, "errors": [], "valid": True}],
            [{"source_row": 2, "errors": ["其他错误"], "valid": False}],
            [{"source_row": 2, "errors": ["测量值必须是有限数值"], "valid": True}],
            [{"source_row": 2, "errors": "测量值必须是有限数值", "valid": False}],
        )
        for preview in tampered_previews:
            with self.subTest(preview=preview):
                with self.assertRaises(HTTPException) as raised:
                    _ensure_source_parse_errors_preserved(reparsed, preview)
                self.assertEqual(raised.exception.status_code, 409)

    def test_import_requires_each_parameter_competence_scope(self):
        rows = [
            {"parameter_code": "VCE"},
            {"parameter_code": "CTR"},
            {"parameter_code": "OPERATING_TEMPERATURE"},
            {"parameter_code": "PACKAGE_DIMENSION"},
            {"parameter_code": "VISUAL"},
            {"parameter_code": "CUSTOM_PARAMETER"},
        ]
        self.assertEqual(
            _required_import_authorization_types(rows),
            ["electrical", "final", "other", "package", "reliability"],
        )

    def test_empty_import_rows_have_no_derived_authorization_scope(self):
        self.assertEqual(_required_import_authorization_types([]), [])

    def test_invalid_preview_rows_do_not_require_import_authorization(self):
        rows = [
            {"parameter_code": "VCE", "errors": []},
            {"parameter_code": "UNKNOWN_BROKEN_ROW", "errors": ["测量值必须是有限数值"]},
            {"parameter_code": "", "errors": []},
        ]
        self.assertEqual(_required_import_authorization_types(rows), ["electrical"])

    def test_duplicate_import_guard_is_scoped_to_sample_digest_and_committed_status(self):
        from sqlalchemy.dialects import postgresql

        preview_query = _committed_import_file_query(17, "a" * 64)
        commit_query = _committed_import_file_query(17, "a" * 64, exclude_batch_id=99)
        preview_compiled = preview_query.compile(dialect=postgresql.dialect())
        commit_compiled = commit_query.compile(dialect=postgresql.dialect())
        preview_sql = str(preview_compiled).upper()
        commit_sql = str(commit_compiled).upper()

        for sql in (preview_sql, commit_sql):
            self.assertIn("LABORATORY_OPTOCOUPLER_IMPORT_BATCHES.SAMPLE_ID", sql)
            self.assertIn("LABORATORY_OPTOCOUPLER_IMPORT_BATCHES.SHA256", sql)
            self.assertIn("LABORATORY_OPTOCOUPLER_IMPORT_BATCHES.STATUS", sql)
        self.assertNotIn("ID !=", preview_sql)
        self.assertIn("LABORATORY_OPTOCOUPLER_IMPORT_BATCHES.ID !=", commit_sql)
        self.assertIn(17, preview_compiled.params.values())
        self.assertIn("a" * 64, preview_compiled.params.values())
        self.assertIn("committed", preview_compiled.params.values())
        self.assertIn(17, commit_compiled.params.values())
        self.assertIn("a" * 64, commit_compiled.params.values())
        self.assertIn("committed", commit_compiled.params.values())
        self.assertIn(99, commit_compiled.params.values())

    def test_import_batch_confirmation_uses_row_lock(self):
        from sqlalchemy.dialects import postgresql
        statement = _locked_import_batch_query(99)
        sql = str(statement.compile(dialect=postgresql.dialect())).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("LABORATORY_OPTOCOUPLER_IMPORT_BATCHES", sql)

    def test_import_commit_locks_sample_before_batch(self):
        import asyncio
        from sqlalchemy.dialects import postgresql

        candidate = SimpleNamespace(id=99, sample_id=17)
        locked_sample = SimpleNamespace(id=17)
        locked_batch = SimpleNamespace(id=99, sample_id=17)

        class FakeDB:
            def __init__(self):
                self.results = [candidate, locked_sample, locked_batch]
                self.statements = []

            async def scalar(self, statement):
                self.statements.append(statement)
                return self.results.pop(0)

        db = FakeDB()
        batch, sample = asyncio.run(_lock_import_batch_after_sample(db, 99))
        self.assertIs(batch, locked_batch)
        self.assertIs(sample, locked_sample)
        self.assertEqual(len(db.statements), 3)
        sql = [
            str(statement.compile(dialect=postgresql.dialect())).upper()
            for statement in db.statements
        ]
        self.assertNotIn("FOR UPDATE", sql[0])
        self.assertIn("SAMPLES", sql[1])
        self.assertIn("FOR UPDATE", sql[1])
        self.assertIn("LABORATORY_OPTOCOUPLER_IMPORT_BATCHES", sql[2])
        self.assertIn("FOR UPDATE", sql[2])

    def test_import_commit_rejects_batch_sample_change_while_waiting(self):
        import asyncio
        from fastapi import HTTPException

        class FakeDB:
            def __init__(self):
                self.results = [
                    SimpleNamespace(id=99, sample_id=17),
                    SimpleNamespace(id=17),
                    SimpleNamespace(id=99, sample_id=18),
                ]

            async def scalar(self, statement):
                return self.results.pop(0)

        with self.assertRaises(HTTPException) as raised:
            asyncio.run(_lock_import_batch_after_sample(FakeDB(), 99))
        self.assertEqual(raised.exception.status_code, 409)

    def test_import_context_locks_equipment_method_and_approved_specification(self):
        from sqlalchemy.dialects import postgresql
        statements = (
            _locked_import_specification_query(2, "R1"),
            _locked_import_method_query(4),
            _locked_import_equipment_query(3),
        )
        expected_tables = (
            "IC_OPTOCOUPLER_SPECIFICATIONS",
            "CONTROLLED_DOCUMENTS",
            "EQUIPMENT",
        )
        for statement, table in zip(statements, expected_tables, strict=True):
            sql = str(statement.compile(dialect=postgresql.dialect())).upper()
            self.assertIn("FOR UPDATE", sql)
            self.assertIn(table, sql)

    def test_import_context_acquires_shared_source_locks_in_consistent_order(self):
        from pathlib import Path

        source = (Path(__file__).parents[1] / "app" / "api" / "laboratory_opto_imports.py").read_text()
        start = source.index("async def _validate_batch_context(")
        end = source.index("\n\ndef _validate_import_rows", start)
        context = source[start:end]
        positions = [
            context.index("_locked_import_specification_query("),
            context.index("_locked_import_method_query("),
            context.index("DocumentVersion.document_id"),
            context.index("_locked_import_equipment_query("),
        ]
        self.assertEqual(positions, sorted(positions))

    def test_import_context_locks_customer_sample(self):
        from sqlalchemy.dialects import postgresql
        statement = _locked_import_sample_query(17)
        sql = str(statement.compile(dialect=postgresql.dialect())).upper()
        self.assertIn("FOR UPDATE", sql)
        self.assertIn("FROM SAMPLES", sql)

    def test_csv_utf8_bom_and_custom_column_mapping(self):
        source = "序列号,测试项目,测量值,单位,原始读数,环境温度\nU001,VCE,1.42,V,\"1.40;1.42;1.43\",25\n".encode("utf-8-sig")
        headers, rows = _read_export_file("tester.csv", source)
        parsed = _map_export_rows(headers, rows, {
            "unit_identifier": "序列号",
            "parameter_code": "测试项目",
            "measured_value": "测量值",
            "unit": "单位",
            "raw_readings": "原始读数",
            "ambient_temperature_c": "环境温度",
        })
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["unit_identifier"], "U001")
        self.assertEqual(parsed[0]["parameter_code"], "VCE")
        self.assertEqual(parsed[0]["measured_value"], 1.42)
        self.assertEqual(parsed[0]["raw_readings"], [1.4, 1.42, 1.43])
        self.assertEqual(parsed[0]["test_conditions"]["ambient_temperature_c"], 25.0)
        self.assertEqual(parsed[0]["errors"], [])

    def test_raw_reading_range_inconsistency_is_a_warning_not_a_verdict_override(self):
        warnings = _detect_import_row_warnings(1.8, [1.2, 1.3, 1.4])
        self.assertEqual(len(warnings), 1)
        self.assertIn("超出", warnings[0])
        self.assertEqual(_detect_import_row_warnings(1.3, [1.2, 1.3, 1.4]), [])
        self.assertEqual(_detect_import_row_warnings(1.3, []), [])

    def test_blank_source_lines_do_not_shift_original_row_numbers(self):
        source = "unit_identifier,parameter_code,measured_value,unit\nU001,VCE,1.4,V\n\nU002,VCE,1.5,V\n".encode("utf-8")
        headers, rows = _read_export_file("with_blank.csv", source)
        parsed = _map_export_rows(headers, rows, {})
        self.assertEqual([item["source_row"] for item in parsed], [2, 4])

    def test_csv_gb18030_chinese_headers_and_tab_delimiter(self):
        source = "序列号\t测试项目\t测量值\t单位\nU009\tCTR\t120\t%\n".encode("gb18030")
        headers, rows = _read_export_file("legacy-chinese-export.csv", source)
        self.assertEqual(headers, ["序列号", "测试项目", "测量值", "单位"])
        self.assertEqual(rows, [["U009", "CTR", "120", "%"]])

    def test_semicolon_csv_supports_decimal_comma(self):
        source = 'unit_identifier;parameter_code;measured_value;unit;raw_readings\nU003;VCE;1,42;V;"1,40;1,42;1,43"\n'.encode("utf-8")
        headers, rows = _read_export_file("locale.csv", source)
        parsed = _map_export_rows(headers, rows, {})
        self.assertEqual(parsed[0]["measured_value"], 1.42)
        self.assertEqual(parsed[0]["raw_readings"], [1.4, 1.42, 1.43])

    def test_retest_import_can_repeat_only_the_explicitly_linked_original_result(self):
        rows = _map_export_rows(
            ["unit_identifier", "parameter_code", "measured_value", "unit"],
            [["U010", "VCE", 1.5, "V"]],
            {},
        )
        spec = SimpleNamespace(acceptance_limits={"VCE": {"unit": "V", "lower": 1.0, "upper": 2.0}}, required_test_parameters=["VCE"])
        sample = SimpleNamespace(quantity=1)
        checked = _validate_import_rows(rows, spec, sample, {("U010", "VCE")}, ("U010", "VCE"))
        self.assertTrue(checked[0]["valid"])
        self.assertEqual(checked[0]["verdict"], "pass")

    def test_retest_import_does_not_bypass_other_existing_result_duplicates(self):
        rows = _map_export_rows(
            ["unit_identifier", "parameter_code", "measured_value", "unit"],
            [["U010", "VCE", 1.5, "V"]],
            {},
        )
        spec = SimpleNamespace(acceptance_limits={"VCE": {"unit": "V", "lower": 1.0, "upper": 2.0}}, required_test_parameters=["VCE"])
        sample = SimpleNamespace(quantity=1)
        checked = _validate_import_rows(rows, spec, sample, {("U010", "VCE"), ("U011", "CTR")}, ("U011", "CTR"))
        self.assertFalse(checked[0]["valid"])
        self.assertTrue(any("已存在" in error for error in checked[0]["errors"]))

    def test_import_verdict_is_recomputed_not_trusted_from_preview(self):
        rows = _map_export_rows(
            ["unit_identifier", "parameter_code", "measured_value", "unit"],
            [["U010", "VCE", 1.5, "V"]],
            {},
        )
        spec = SimpleNamespace(
            acceptance_limits={"VCE": {"unit": "V", "lower": 1.0, "upper": 2.0}},
            required_test_parameters=["VCE"],
        )
        sample = SimpleNamespace(quantity=1)
        rows[0]["verdict"] = "fail"
        forged_fail = _validate_import_rows(rows, spec, sample, set())
        self.assertEqual(forged_fail[0]["verdict"], "pass")
        self.assertTrue(forged_fail[0]["valid"])

        rows[0]["measured_value"] = 3.0
        rows[0]["verdict"] = "pass"
        forged_pass = _validate_import_rows(rows, spec, sample, set())
        self.assertEqual(forged_pass[0]["verdict"], "fail")
        self.assertEqual(forged_pass[0]["failure_category"], "electrical")
        self.assertTrue(forged_pass[0]["valid"])

    def test_source_verdict_mismatch_is_blocked_against_approved_limits(self):
        rows = _map_export_rows(
            ["unit_identifier", "parameter_code", "measured_value", "unit", "verdict"],
            [["U010", "VCE", 3.0, "V", "PASS"]],
            {},
        )
        self.assertEqual(rows[0]["source_verdict"], "pass")
        spec = SimpleNamespace(acceptance_limits={"VCE": {"unit": "V", "lower": 1.0, "upper": 2.0}}, required_test_parameters=["VCE"])
        sample = SimpleNamespace(quantity=1)
        checked = _validate_import_rows(rows, spec, sample, set())
        self.assertEqual(checked[0]["verdict"], "fail")
        self.assertFalse(checked[0]["valid"])
        self.assertTrue(any("判定不一致" in error for error in checked[0]["errors"]))

    def test_csv_rejects_excessive_columns_and_cell_text(self):
        from fastapi import HTTPException

        too_many_columns = (",".join(f"c{i}" for i in range(201)) + "\\n" + ",".join("x" for _ in range(201))).encode()
        with self.assertRaises(HTTPException):
            _read_export_file("wide.csv", too_many_columns)

        oversized_cell = ("unit_identifier,parameter_code,measured_value,unit\\n" + "U001,VCE," + ("9" * 10001) + ",V\\n").encode()
        with self.assertRaises(HTTPException):
            _read_export_file("large-cell.csv", oversized_cell)

    def test_xlsx_container_rejects_duplicate_component_names(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("xl/workbook.xml", "<workbook/>")
            archive.writestr("xl/workbook.xml", "<workbook/>")
        with self.assertRaises(ValueError):
            _validate_xlsx_container(buffer.getvalue())

    def test_xlsx_container_rejects_unsafe_component_paths(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("xl/workbook.xml", "<workbook/>")
            archive.writestr("xl/../outside.xml", "unexpected")
        with self.assertRaises(ValueError):
            _validate_xlsx_container(buffer.getvalue())

    def test_xlsx_container_rejects_windows_traversal_and_drive_paths(self):
        for unsafe_name in (r"xl\..\outside.xml", "C:/outside.xml"):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w") as archive:
                archive.writestr("[Content_Types].xml", "<Types/>")
                archive.writestr("xl/workbook.xml", "<workbook/>")
                archive.writestr(unsafe_name, "unexpected")
            with self.subTest(unsafe_name=unsafe_name):
                with self.assertRaises(ValueError):
                    _validate_xlsx_container(buffer.getvalue())

    def test_xlsx_export_is_parsed(self):
        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["unit_identifier", "parameter_code", "measured_value", "unit"])
        sheet.append(["U002", "VCE", 1.5, "V"])
        buffer = io.BytesIO()
        workbook.save(buffer)
        headers, rows = _read_export_file("tester.xlsx", buffer.getvalue())
        parsed = _map_export_rows(headers, rows, {})
        self.assertEqual(parsed[0]["unit_identifier"], "U002")
        self.assertEqual(parsed[0]["measured_value"], 1.5)
        self.assertEqual(parsed[0]["errors"], [])
        self.assertEqual(parsed[0]["source_row"], 2)

    def test_legacy_xls_export_is_parsed(self):
        import xlwt

        workbook = xlwt.Workbook()
        sheet = workbook.add_sheet("Measurements")
        for column, value in enumerate(("unit_identifier", "parameter_code", "measured_value", "unit")):
            sheet.write(0, column, value)
        for column, value in enumerate(("U003", "VCE", 1.75, "V")):
            sheet.write(1, column, value)
        buffer = io.BytesIO()
        workbook.save(buffer)

        headers, rows = _read_export_file("legacy-export.xls", buffer.getvalue())
        parsed = _map_export_rows(headers, rows, {})
        self.assertEqual(parsed[0]["unit_identifier"], "U003")
        self.assertEqual(parsed[0]["measured_value"], 1.75)
        self.assertEqual(parsed[0]["errors"], [])
        self.assertEqual(parsed[0]["source_row"], 2)

    def test_missing_required_column_is_rejected(self):
        with self.assertRaises(Exception):
            _map_export_rows(["unit_identifier", "parameter_code"], [["U001", "VCE"]], {})

    def test_duplicate_or_blank_source_headers_are_rejected(self):
        from fastapi import HTTPException

        for headers in (
            ["unit_identifier", "parameter_code", "measured_value", "unit", "UNIT"],
            ["unit_identifier", "parameter_code", "measured_value", ""],
            ["unit_identifier", "parameter_code", "measured_value", " measured_value "],
        ):
            with self.subTest(headers=headers):
                with self.assertRaises(HTTPException) as raised:
                    _map_export_rows(headers, [], {})
                self.assertEqual(raised.exception.status_code, 422)

    def test_non_finite_test_conditions_are_rejected(self):
        with self.assertRaises(ValueError):
            _parse_conditions({"ambient_temperature_c": float("nan")}, {})

    def test_boolean_test_conditions_are_not_coerced_to_numeric_values(self):
        for value in (True, False):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "布尔值"):
                    _parse_conditions(None, {"ambient_temperature_c": value})
                with self.assertRaisesRegex(ValueError, "布尔值"):
                    _parse_conditions({"ambient_temperature_c": value}, {})
        self.assertEqual(
            _parse_conditions('{"ambient_temperature_c": 25}', {}),
            {"ambient_temperature_c": 25.0},
        )

    def test_template_mapping_requires_all_mandatory_columns(self):
        mapping = {"unit_identifier": "序列号", "parameter_code": "项目", "measured_value": "结果", "unit": "单位"}
        self.assertEqual(_validate_template_mapping(mapping, "xlsx"), mapping)
        with self.assertRaises(ValueError):
            _validate_template_mapping({"unit_identifier": "序列号"}, "xlsx")

    def test_template_mapping_rejects_duplicate_source_headers(self):
        mapping = {"unit_identifier": "序列号", "parameter_code": "序列号", "measured_value": "结果", "unit": "单位"}
        with self.assertRaises(ValueError):
            _validate_template_mapping(mapping, "csv")

    def test_import_preview_mapping_rejects_duplicate_source_headers_after_defaults(self):
        from fastapi import HTTPException

        effective = dict(DEFAULT_MAPPING, parameter_code="unit_identifier")
        normalized = [_normalize_header(value) for value in effective.values()]
        self.assertNotEqual(len(normalized), len(set(normalized)))
        with self.assertRaises(HTTPException) as raised:
            _validate_preview_column_mapping(effective)
        self.assertEqual(raised.exception.status_code, 422)

    def test_source_verdict_normalization(self):
        self.assertEqual(_normalize_source_verdict("PASS"), "pass")
        self.assertEqual(_normalize_source_verdict("NG"), "fail")
        self.assertEqual(_normalize_source_verdict("不合格"), "fail")
        with self.assertRaises(ValueError):
            _normalize_source_verdict("UNKNOWN")

    def test_retest_target_must_be_latest_failure_in_linear_chain(self):
        from fastapi import HTTPException

        _ensure_retest_target_is_latest_failure(None)
        with self.assertRaises(HTTPException) as raised:
            _ensure_retest_target_is_latest_failure(27)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertIn("最近一次复测失败记录", str(raised.exception.detail))

    def test_retest_import_time_fallback_must_not_precede_original_failure(self):
        from datetime import datetime, timezone, timedelta
        from fastapi import HTTPException

        original = datetime(2026, 12, 1, 10, 0, tzinfo=timezone(timedelta(hours=8)))
        fallback_commit_time = datetime(2026, 12, 1, 1, 59, tzinfo=timezone.utc)
        with self.assertRaises(HTTPException) as raised:
            _validate_retest_time_order(fallback_commit_time.isoformat(), original)
        self.assertEqual(raised.exception.status_code, 409)

    def test_retest_timestamp_order_is_revalidated_using_utc_instants(self):
        from datetime import datetime, timezone, timedelta
        from fastapi import HTTPException

        original = datetime(2026, 12, 1, 10, 0, tzinfo=timezone(timedelta(hours=8)))
        _validate_retest_time_order("2026-12-01T02:00:00+00:00", original)
        _validate_retest_time_order("2026-12-01T10:00:00+08:00", original)
        with self.assertRaises(HTTPException) as earlier:
            _validate_retest_time_order("2026-12-01T01:59:59+00:00", original)
        self.assertEqual(earlier.exception.status_code, 409)
        with self.assertRaises(HTTPException) as missing_original:
            _validate_retest_time_order("2026-12-01T11:00:00+08:00", None)
        self.assertEqual(missing_original.exception.status_code, 409)
        with self.assertRaises(HTTPException):
            _validate_retest_time_order("2026-12-01T11:00:00", original)
        with self.assertRaises(HTTPException):
            _validate_retest_time_order("not-a-timestamp", original)

    def test_source_timestamp_requires_explicit_timezone_and_preserves_offset(self):
        from datetime import datetime, timezone, timedelta

        self.assertEqual(
            _parse_source_timestamp("2026-12-01T14:30:00+08:00"),
            "2026-12-01T14:30:00+08:00",
        )
        self.assertEqual(
            _parse_source_timestamp("2026-12-01T06:30:00Z"),
            "2026-12-01T06:30:00+00:00",
        )
        self.assertEqual(
            _parse_source_timestamp(datetime(2026, 12, 1, 14, 30, tzinfo=timezone(timedelta(hours=8)))),
            "2026-12-01T14:30:00+08:00",
        )
        for invalid in ("2026-12-01 14:30:00", "2026-12-01T14:30:00", "not-a-timestamp"):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    _parse_source_timestamp(invalid)

    def test_invalid_raw_reading_is_rejected(self):
        with self.assertRaises(ValueError):
            _parse_raw_readings("1.0,not-a-number")
        with self.assertRaises(ValueError):
            _parse_raw_readings("1.0,nan")

    def test_import_commit_integrity_rechecks_original_bytes_and_preview_rows(self):
        import hashlib
        from fastapi import HTTPException

        source = b"unit_identifier,parameter_code,measured_value,unit\nU001,VCE,1.4,V\n"
        digest = hashlib.sha256(source).hexdigest()
        headers, raw_rows = _read_export_file("source.csv", source)
        parsed = _map_export_rows(headers, raw_rows, {})
        parsed[0]["valid"] = True
        batch = SimpleNamespace(
            original_filename="source.csv", file_format="csv", file_size=len(source),
            raw_file_data=source, sha256=digest,
            source_headers=headers, column_mapping={},
            parsed_rows=parsed, row_count=1, valid_count=1, invalid_count=0,
            template_id=None, template_snapshot={},
        )
        _verify_import_batch_integrity(batch)

        batch.file_size += 1
        with self.assertRaises(HTTPException) as metadata_mismatch:
            _verify_import_batch_integrity(batch)
        self.assertEqual(metadata_mismatch.exception.status_code, 409)
        batch.file_size = len(source)

        batch.file_format = "xlsx"
        with self.assertRaises(HTTPException) as format_mismatch:
            _verify_import_batch_integrity(batch)
        self.assertEqual(format_mismatch.exception.status_code, 409)
        batch.file_format = "csv"

        batch.raw_file_data = b"tampered export"
        with self.assertRaises(HTTPException) as ctx:
            _verify_import_batch_integrity(batch)
        self.assertEqual(ctx.exception.status_code, 409)

        batch.raw_file_data = source
        batch.parsed_rows[0]["measured_value"] = 99.0
        with self.assertRaises(HTTPException) as ctx:
            _verify_import_batch_integrity(batch)
        self.assertEqual(ctx.exception.status_code, 409)

        batch.parsed_rows[0]["measured_value"] = 1.4
        batch.valid_count = 0
        with self.assertRaises(HTTPException) as ctx:
            _verify_import_batch_integrity(batch)
        self.assertEqual(ctx.exception.status_code, 409)

        batch.valid_count = 1
        batch.parsed_rows[0]["source_row"] = 1
        with self.assertRaises(HTTPException) as ctx:
            _verify_import_batch_integrity(batch)
        self.assertEqual(ctx.exception.status_code, 409)

        empty_source = b"unit_identifier,parameter_code,measured_value,unit\n"
        empty_batch = SimpleNamespace(
            original_filename="source.csv", file_format="csv",
            file_size=len(empty_source), raw_file_data=empty_source,
            sha256=hashlib.sha256(empty_source).hexdigest(),
            source_headers=["unit_identifier", "parameter_code", "measured_value", "unit"],
            column_mapping={}, parsed_rows=[], row_count=0, valid_count=0,
            invalid_count=0, template_id=None, template_snapshot={},
        )
        with self.assertRaises(HTTPException) as empty_rows:
            _verify_import_batch_integrity(empty_batch)
        self.assertEqual(empty_rows.exception.status_code, 409)

    def test_template_snapshot_binds_batch_to_exact_mapping_and_digest(self):
        import hashlib
        import json
        from fastapi import HTTPException

        mapping = {"unit_identifier": "序列号", "parameter_code": "项目", "measured_value": "结果", "unit": "单位"}
        canonical = json.dumps(mapping, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        batch = SimpleNamespace(
            template_id=12, column_mapping=mapping,
            template_snapshot={"id": 12, "version": 3, "column_mapping": mapping, "column_mapping_sha256": digest},
        )
        _validate_template_snapshot(batch)

        batch.template_snapshot["id"] = 13
        with self.assertRaises(HTTPException) as mismatch:
            _validate_template_snapshot(batch)
        self.assertEqual(mismatch.exception.status_code, 409)

        batch.template_snapshot["id"] = 12
        batch.template_snapshot["column_mapping"] = dict(mapping, unit="mA")
        with self.assertRaises(HTTPException):
            _validate_template_snapshot(batch)

        batch.template_snapshot["column_mapping"] = mapping
        batch.template_snapshot["column_mapping_sha256"] = "0" * 64
        with self.assertRaises(HTTPException):
            _validate_template_snapshot(batch)

    def test_batch_without_template_rejects_unexpected_template_snapshot(self):
        from fastapi import HTTPException
        batch = SimpleNamespace(template_id=None, template_snapshot={"id": 12})
        with self.assertRaises(HTTPException) as mismatch:
            _validate_template_snapshot(batch)
        self.assertEqual(mismatch.exception.status_code, 409)

    def test_original_export_download_header_preserves_utf8_filename_safely(self):
        header = _attachment_content_disposition("光耦检测结果.xlsx")
        self.assertIn('filename="test-results.xlsx"', header)
        self.assertIn("filename*=UTF-8''", header)
        self.assertIn("%E5%85%89%E8%80%A6", header)
        self.assertNotIn("\\r", header)
        self.assertNotIn("\\n", header)
        self.assertNotIn('"光耦', header)

    def test_original_source_download_integrity_accepts_matching_digest(self):
        import hashlib
        from fastapi import HTTPException
        source = b"unit_identifier,parameter_code,measured_value,unit\\nU001,VCE,1.4,V\\n"
        self.assertEqual(_verified_source_content(source, hashlib.sha256(source).hexdigest()), source)

    def test_original_source_download_blocks_tampered_bytes(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            _verified_source_content(b"tampered", "0" * 64)
        self.assertEqual(ctx.exception.status_code, 409)

    def test_unsupported_extension_is_rejected(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            _read_export_file("tester.pdf", b"%PDF")
        self.assertEqual(ctx.exception.status_code, 415)


    def test_xlsx_container_rejects_non_zip_payload(self):
        with self.assertRaises(ValueError):
            _validate_xlsx_container(b"not-an-xlsx")

    def test_xlsx_container_rejects_zip_missing_workbook_parts(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("readme.txt", "not a workbook")
        with self.assertRaises(ValueError):
            _validate_xlsx_container(buffer.getvalue())

    def test_xlsx_container_accepts_minimal_workbook_structure(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("xl/workbook.xml", "<workbook/>")
        _validate_xlsx_container(buffer.getvalue())

    def test_xlsx_container_rejects_excessive_archive_expansion(self):
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("xl/workbook.xml", "<workbook/>")
            archive.writestr("xl/large.xml", "A" * (2 * 1024 * 1024))
        with self.assertRaises(ValueError):
            _validate_xlsx_container(buffer.getvalue())


if __name__ == "__main__":
    unittest.main()


class LaboratoryOptocouplerImportEquipmentReadinessTests(unittest.TestCase):
    def test_import_requires_explicit_current_calibration_and_maintenance(self):
        from datetime import datetime, timezone, timedelta
        from fastapi import HTTPException

        now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
        _validate_import_equipment_readiness(
            status="available", calibration_due_at=now + timedelta(seconds=1),
            maintenance_due_at=now + timedelta(seconds=1), now=now,
        )
        invalid = (
            {"status": "available", "calibration_due_at": None, "maintenance_due_at": None},
            {"status": "available", "calibration_due_at": now, "maintenance_due_at": None},
            {"status": "available", "calibration_due_at": now + timedelta(days=1), "maintenance_due_at": now},
            {"status": "maintenance", "calibration_due_at": now + timedelta(days=1), "maintenance_due_at": None},
        )
        for values in invalid:
            with self.subTest(values=values):
                with self.assertRaises(HTTPException) as raised:
                    _validate_import_equipment_readiness(**values, now=now)
                self.assertEqual(raised.exception.status_code, 409)

    def test_import_equipment_readiness_normalizes_legacy_naive_utc_timestamps(self):
        from datetime import datetime, timezone, timedelta
        now = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
        _validate_import_equipment_readiness(
            status="available", calibration_due_at=datetime(2026, 12, 17, 10, 0),
            maintenance_due_at=datetime(2026, 12, 18, 10, 0), now=now,
        )


def test_import_batch_history_supports_paging_and_legacy_route():
    from app.api.laboratory_opto_imports import router

    paths = {route.path for route in router.routes}
    assert "/api/laboratory/optocoupler-tests/imports" in paths
    assert "/api/laboratory/optocoupler-tests/imports/paged" in paths

class LaboratoryOptocouplerImportDownloadAuditTests(unittest.TestCase):
    def test_source_download_audit_captures_file_and_import_traceability(self):
        batch = SimpleNamespace(
            original_filename="ATE-final-test.xlsx", file_format="xlsx",
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            file_size=16384, sha256="b" * 64, sample_id=12, product_id=4,
            equipment_id=8, method_document_id=22, method_version="C",
            specification_revision="R3", template_id=5, row_count=40,
            valid_count=38, invalid_count=2, status="committed",
            committed_by=17, committed_at=__import__("datetime").datetime(
                2026, 12, 18, 8, 30, tzinfo=__import__("datetime").timezone.utc
            ),
        )
        details = _opto_import_source_download_audit_details(batch)
        self.assertEqual(details["filename"], "ATE-final-test.xlsx")
        self.assertEqual(details["sha256"], "b" * 64)
        self.assertEqual(details["file_size"], 16384)
        self.assertEqual(details["sample_id"], 12)
        self.assertEqual(details["equipment_id"], 8)
        self.assertEqual(details["method_version"], "C")
        self.assertEqual(details["specification_revision"], "R3")
        self.assertEqual((details["row_count"], details["valid_count"], details["invalid_count"]), (40, 38, 2))
        self.assertEqual(details["status"], "committed")
        self.assertEqual(details["committed_by"], 17)
        self.assertEqual(details["committed_at"], "2026-12-18T08:30:00+00:00")

    def test_source_download_audit_handles_uncommitted_preview_batch(self):
        batch = SimpleNamespace(
            original_filename="preview.csv", file_format="csv", content_type="text/csv",
            file_size=120, sha256="c" * 64, sample_id=2, product_id=3,
            equipment_id=None, method_document_id=4, method_version="A",
            specification_revision="R1", template_id=None, row_count=3,
            valid_count=2, invalid_count=1, status="previewed",
            committed_by=None, committed_at=None,
        )
        details = _opto_import_source_download_audit_details(batch)
        self.assertIsNone(details["committed_by"])
        self.assertIsNone(details["committed_at"])
        self.assertEqual(details["status"], "previewed")
