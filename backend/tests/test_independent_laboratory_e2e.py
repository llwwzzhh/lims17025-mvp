"""Synthetic-only PostgreSQL/API lifecycle acceptance test.

Every user, customer, sample, measurement, report, calibration and review in this
test is disposable E2E fixture data. Simulated approvals are software workflow
assertions, never real laboratory signatures, certificates or validation evidence.

Run only after Alembic upgrade with LIMS_RUN_E2E=1 against a loopback database
whose name explicitly contains trial, e2e or test.
"""
from __future__ import annotations

import asyncio
import json
import os
import uuid
from pathlib import Path
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

pytestmark = pytest.mark.skipif(
    os.getenv("LIMS_RUN_E2E") != "1",
    reason="requires a migrated disposable PostgreSQL database",
)


class _AcceptanceStepRecorder:
    def __init__(self, path: Path):
        self.path = path
        self.steps: list[dict] = []
        self.current: dict | None = None

    def _write(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "evidence_type": "SYNTHETIC_TRIAL_ACCEPTANCE_NOT_REAL_LAB_VALIDATION",
            "overall_status": "FAIL" if any(item["status"] == "FAIL" for item in self.steps) else ("RUNNING" if self.current else "PASS"),
            "steps": self.steps + ([self.current] if self.current else []),
        }
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)

    def start(self, name: str):
        if self.current is not None:
            raise RuntimeError(f"Acceptance step was not closed before starting {name!r}")
        self.current = {"step": name, "status": "RUNNING"}
        self._write()

    def passed(self, assertions: list[str]):
        if self.current is None:
            raise RuntimeError("No active acceptance step")
        self.current["status"] = "PASS"
        self.current["assertions"] = assertions
        self.steps.append(self.current)
        self.current = None
        self._write()

    def failed(self, exc: BaseException):
        if self.current is None:
            self.current = {"step": "Unexpected test failure", "status": "FAIL"}
        else:
            self.current["status"] = "FAIL"
        self.current["error"] = f"{type(exc).__name__}: {exc}"[:2000]
        self.steps.append(self.current)
        self.current = None
        self._write()


def test_customer_contract_sample_receipt_workflow_through_authenticated_api():
    output = Path(os.getenv("LIMS_TRIAL_ACCEPTANCE_STEPS_PATH", "artifacts/trial-acceptance/business-steps.json"))
    tracker = _AcceptanceStepRecorder(output)
    try:
        _run_customer_contract_sample_receipt_workflow(tracker)
    except BaseException as exc:
        tracker.failed(exc)
        raise
    finally:
        tracker._write()


def _run_customer_contract_sample_receipt_workflow(tracker: _AcceptanceStepRecorder):
    from app.core.security import hash_password
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool
    from app.core.config import settings
    from app.trial_acceptance_safety import validate_disposable_database_url
    from app.main import DEFAULT_ROLES, app

    database_url = validate_disposable_database_url(settings.database_url)
    from app.models.identity import Role, User
    from app.schemas_core import CONTRACT_REVIEW_CHECKS

    suffix = uuid.uuid4().hex[:12]
    passwords = {
        "admin": "E2E-admin-Strong-Password-2026",
        "reviewer": "E2E-reviewer-Strong-Password-2026",
        "sample_manager": "E2E-sample-Strong-Password-2026",
        "technician": "E2E-technician-Strong-Password-2026",
        "report_creator": "E2E-report-creator-Strong-Password-2026",
        "technical_reviewer": "E2E-technical-reviewer-Strong-Password-2026",
        "report_approver": "E2E-report-approver-Strong-Password-2026",
        "capa_verifier": "E2E-capa-verifier-Strong-Password-2026",
    }
    usernames = {key: f"e2e_{key}_{suffix}" for key in passwords}

    seed_engine = create_async_engine(settings.database_url, poolclass=NullPool)
    SeedSession = async_sessionmaker(seed_engine, expire_on_commit=False)

    user_ids = {}

    async def seed_identities():
        async with SeedSession() as db:
            roles = {}
            for key, name, permissions in DEFAULT_ROLES:
                role = await db.scalar(select(Role).where(Role.key == key))
                if role is None:
                    role = Role(key=key, name=name, permissions=permissions)
                    db.add(role)
                elif key != "admin":
                    role.permissions = permissions
                roles[key] = role
            await db.flush()
            for key, role_key in (
                ("admin", "admin"),
                ("reviewer", "quality_manager"),
                ("sample_manager", "sample_manager"),
                ("technician", "technician"),
                ("report_creator", "quality_manager"),
                ("technical_reviewer", "technical_reviewer"),
                ("report_approver", "report_approver"),
                ("capa_verifier", "quality_manager"),
            ):
                user = User(
                    username=usernames[key],
                    full_name=f"E2E {key}",
                    password_hash=hash_password(passwords[key]),
                    is_active=True,
                    roles=[roles[role_key]],
                )
                db.add(user)
                await db.flush()
                user_ids[key] = user.id
            await db.commit()

        await seed_engine.dispose()

    tracker.start("初始化：角色、测试用户与认证")
    asyncio.run(seed_identities())
    tracker.passed(["8 个独立 E2E 用户按角色建立", "所有用户通过真实登录 API 取得 token"])
    tracker.start("委托评审与收样")
    with TestClient(app) as client:
        tokens = {}
        for key in passwords:
            response = client.post(
                "/api/auth/token",
                json={"username": usernames[key], "password": passwords[key]},
            )
            assert response.status_code == 200, response.text
            tokens[key] = response.json()["access_token"]

        admin = {"Authorization": f"Bearer {tokens['admin']}"}
        reviewer = {"Authorization": f"Bearer {tokens['reviewer']}"}
        sample_manager = {"Authorization": f"Bearer {tokens['sample_manager']}"}
        report_creator = {"Authorization": f"Bearer {tokens['report_creator']}"}
        capa_verifier = {"Authorization": f"Bearer {tokens['capa_verifier']}"}

        customer_response = client.post(
            "/api/customers",
            headers=admin,
            json={
                "customer_code": f"E2E-CUST-{suffix}",
                "name": "【E2E合成测试】Independent IC Customer",
                "contact_name": "E2E Synthetic Lab Contact",
                "email": "lab-contact@example.invalid",
            },
        )
        assert customer_response.status_code == 201, customer_response.text
        customer_id = customer_response.json()["id"]

        second_customer_response = client.post(
            "/api/customers",
            headers=admin,
            json={
                "customer_code": f"E2E-OTHER-{suffix}",
                "name": "Other Independent Customer",
            },
        )
        assert second_customer_response.status_code == 201, second_customer_response.text
        other_customer_id = second_customer_response.json()["id"]

        contract_response = client.post(
            "/api/contracts",
            headers=admin,
            json={
                "contract_code": f"E2E-CONTRACT-{suffix}",
                "customer_id": customer_id,
                "scope": "【E2E合成测试】Optocoupler final electrical and reliability testing",
                "method_requirements": {
                    "product_family": "Optocoupler",
                    "test_stages": ["final", "electrical", "reliability"],
                },
            },
        )
        assert contract_response.status_code == 201, contract_response.text
        contract_id = contract_response.json()["id"]
        assert contract_response.json()["review_status"] == "pending"

        review_response = client.post(
            f"/api/contracts/{contract_id}/review",
            headers=reviewer,
            json={
                "status": "accepted",
                "notes": "Independent review completed; scope and resources confirmed.",
                "checklist": {key: True for key in CONTRACT_REVIEW_CHECKS},
            },
        )
        assert review_response.status_code == 200, review_response.text
        assert review_response.json()["review_status"] == "accepted"
        assert review_response.json()["reviewed_by"] is not None

        sample_payload = {
            "sample_code": f"E2E-SAMPLE-{suffix}",
            "customer_id": customer_id,
            "contract_id": contract_id,
            "manufacturer": "【E2E合成测试】IC Customer",
            "model": "OC-E2E-01",
            "lot_number": f"LOT-{suffix}",
            "quantity": 10,
            "condition_on_receipt": "Sealed ESD package, no visible damage",
        }
        sample_response = client.post(
            "/api/samples",
            headers=sample_manager,
            json=sample_payload,
        )
        assert sample_response.status_code == 201, sample_response.text
        sample_id = sample_response.json()["id"]
        assert sample_response.json()["status"] != "accepted_for_testing"

        cross_customer_response = client.post(
            "/api/samples",
            headers=sample_manager,
            json={**sample_payload, "sample_code": f"E2E-CROSS-{suffix}", "customer_id": other_customer_id},
        )
        assert cross_customer_response.status_code == 422, cross_customer_response.text

        inspection_response = client.post(
            f"/api/samples/{sample_id}/receipt-inspections",
            headers=admin,
            json={
                "quantity_received": 10,
                "packaging_condition": "intact",
                "seal_condition": "intact",
                "identification_match": True,
                "decision": "accepted",
                "condition_notes": "ESD package and seal verified; identifiers match submission.",
            },
        )
        assert inspection_response.status_code == 201, inspection_response.text
        assert inspection_response.json()["decision"] == "accepted"
        assert inspection_response.json()["reviewed_by"] is not None

        sample_list = client.get("/api/samples", headers=admin)
        assert sample_list.status_code == 200, sample_list.text
        stored_sample = next(item for item in sample_list.json() if item["id"] == sample_id)
        assert stored_sample["receipt_status"] == "accepted"
        assert stored_sample["status"] == "accepted_for_testing"

        events_response = client.get(f"/api/samples/{sample_id}/events", headers=admin)
        assert events_response.status_code == 200, events_response.text
        event_types = {event["event_type"] for event in events_response.json()}
        assert {"received", "receipt_inspection"} <= event_types
        tracker.passed(["客户与合同创建", "合同由另一质量角色独立评审", "样品收样检查通过", "跨客户样品关联被拒绝", "样品事件链可读取"])
        tracker.start("受控方法、产品规格、设备与人员授权")

        # Controlled method: author, archive the original PDF, then obtain an independent approval.
        method_code = f"SOP-OPTO-E2E-{suffix}"
        document_response = client.post(
            "/api/documents",
            headers=admin,
            json={
                "document_code": method_code,
                "title": "【E2E合成测试】Optocoupler electrical test method",
                "document_type": "test_method",
                "current_version": "1.0",
            },
        )
        assert document_response.status_code == 201, document_response.text
        document_id = document_response.json()["id"]
        versions_response = client.get(f"/api/documents/{document_id}/versions", headers=admin)
        assert versions_response.status_code == 200, versions_response.text
        version_id = versions_response.json()[0]["id"]
        method_pdf = b"%PDF-1.4\\n% controlled method e2e\\n%%EOF\\n"
        method_upload = client.post(
            f"/api/documents/{document_id}/versions/{version_id}/file",
            headers=admin,
            files={"file": (f"{method_code}.pdf", method_pdf, "application/pdf")},
        )
        assert method_upload.status_code == 201, method_upload.text
        method_approval = client.post(
            f"/api/documents/{document_id}/versions/{version_id}/approve",
            headers=reviewer,
        )
        assert method_approval.status_code == 200, method_approval.text
        assert method_approval.json()["status"] == "approved"

        # Approved optocoupler specification provides the measurement acceptance limits.
        product_response = client.post(
            "/api/ic/products",
            headers=admin,
            json={
                "product_code": "OC-E2E-01",
                "product_name": "Optocoupler E2E Device",
                "device_family": "Optocoupler",
                "description": "Disposable product catalogue entry for PostgreSQL E2E validation.",
            },
        )
        assert product_response.status_code == 201, product_response.text
        product_id = product_response.json()["id"]
        specification_response = client.put(
            f"/api/ic/optocouplers/{product_id}/specification",
            headers=admin,
            json={
                "specification_revision": "A",
                "acceptance_limits": {"CTR": {"lower": 50.0, "upper": 600.0, "unit": "%"}},
                "required_test_parameters": ["CTR"],
                "required_sample_quantity": 1,
                "notes": "E2E controlled CTR limits.",
            },
        )
        assert specification_response.status_code in {200, 201}, specification_response.text
        specification_approval = client.post(
            f"/api/ic/optocouplers/{product_id}/specification/A/approve",
            headers=reviewer,
        )
        assert specification_approval.status_code == 200, specification_approval.text
        assert specification_approval.json()["status"] == "approved"

        now = datetime.now(timezone.utc)
        future = (now + timedelta(days=365)).isoformat()
        equipment_response = client.post(
            "/api/equipment",
            headers=admin,
            json={
                "equipment_code": f"E2E-METER-{suffix}",
                "name": "【E2E合成测试】Manual CTR measurement instrument",
                "model": "E2E-METER",
                "serial_number": f"SN-{suffix}",
                "location": "【E2E合成测试】Independent semiconductor laboratory",
                "calibration_due_at": future,
                "maintenance_due_at": future,
            },
        )
        assert equipment_response.status_code == 201, equipment_response.text
        equipment_id = equipment_response.json()["id"]
        calibration_response = client.post(
            f"/api/equipment/{equipment_id}/calibrations",
            headers=admin,
            json={
                "certificate_number": f"CAL-E2E-{suffix}",
                "calibrated_at": (now - timedelta(days=1)).isoformat(),
                "valid_until": future,
                "result": "pass",
                "certificate_reference": f"CAL-E2E-{suffix}",
            },
        )
        assert calibration_response.status_code == 201, calibration_response.text
        calibration_id = calibration_response.json()["id"]
        certificate_upload = client.post(
            f"/api/equipment/{equipment_id}/calibrations/{calibration_id}/certificate",
            headers=admin,
            files={"file": (f"CAL-E2E-{suffix}.pdf", b"%PDF-1.4\\n% calibration certificate e2e\\n%%EOF\\n", "application/pdf")},
        )
        assert certificate_upload.status_code == 201, certificate_upload.text
        assert len(certificate_upload.json()["sha256"]) == 64

        # Competence is assessed first; only then may the method-specific authorization be issued.
        competence_response = client.post(
            "/api/personnel-authorizations/competence-assessments",
            headers=reviewer,
            json={
                "user_id": user_ids["technician"],
                "test_type": "electrical",
                "method_code": method_code,
                "assessment_type": "practical",
                "outcome": "competent",
                "assessment_notes": "Observed practical execution and independent review of CTR measurement records.",
                "evidence_reference": f"COMP-E2E-{suffix}",
                "assessed_at": (now - timedelta(days=1)).isoformat(),
                "review_due_at": (now + timedelta(days=180)).isoformat(),
            },
        )
        assert competence_response.status_code == 201, competence_response.text

        authorization_response = client.post(
            "/api/personnel-authorizations",
            headers=reviewer,
            json={
                "user_id": user_ids["technician"],
                "test_type": "electrical",
                "method_code": method_code,
                "scope_description": "Manual CTR electrical measurement under the controlled optocoupler method.",
                "valid_from": (now - timedelta(days=1)).isoformat(),
                "valid_until": future,
                "evidence_reference": f"AUTH-E2E-{suffix}",
            },
        )
        assert authorization_response.status_code == 201, authorization_response.text
        template_response = client.post(
            "/api/test-templates",
            headers=admin,
            json={
                "template_code": f"E2E-TEMPLATE-{suffix}",
                "name": "Optocoupler CTR electrical test",
                "test_type": "electrical",
                "method_document_id": document_id,
                "method_version": "1.0",
                "parameters": {"equipment_required": True, "method_validation_required": False},
                "acceptance_criteria": {"CTR": {"unit": "%"}},
            },
        )
        assert template_response.status_code == 201, template_response.text
        template_id = template_response.json()["id"]
        tracker.passed(["受控方法原始 PDF 归档并独立批准", "光耦规格与 CTR 限值批准", "设备与校准证书归档", "人员能力评价后签发方法授权", "检测模板关联受控方法"])
        tracker.start("检测数据导入、任务执行与判定")

        technician = {"Authorization": f"Bearer {tokens['technician']}"}
        # Verify the three supported test-system export formats through the real
        # preview/commit/source-retention API, not only isolated parser helpers.
        import csv
        import hashlib
        import io
        import json
        import xlwt
        from openpyxl import Workbook

        def import_rows(unit_identifier: str):
            return [
                ["unit_identifier", "parameter_code", "measured_value", "unit", "raw_readings", "test_conditions"],
                [unit_identifier, "CTR", 120.0, "%", "119;120;121", json.dumps({
                    "led_forward_current_ma": 10.0,
                    "collector_emitter_voltage_v": 5.0,
                    "ambient_temperature_c": 25.0,
                })],
            ]

        csv_buffer = io.StringIO(newline="")
        csv.writer(csv_buffer).writerows(import_rows("U3"))
        xlsx_buffer = io.BytesIO()
        xlsx_workbook = Workbook()
        xlsx_sheet = xlsx_workbook.active
        for row in import_rows("U4"):
            xlsx_sheet.append(row)
        xlsx_workbook.save(xlsx_buffer)
        xls_buffer = io.BytesIO()
        xls_workbook = xlwt.Workbook()
        xls_sheet = xls_workbook.add_sheet("Results")
        for row_index, row in enumerate(import_rows("U5")):
            for column_index, value in enumerate(row):
                xls_sheet.write(row_index, column_index, value)
        xls_workbook.save(xls_buffer)
        import_exports = [
            ("csv", "tester-export.csv", csv_buffer.getvalue().encode("utf-8"), "text/csv"),
            ("xlsx", "tester-export.xlsx", xlsx_buffer.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            ("xls", "tester-export.xls", xls_buffer.getvalue(), "application/vnd.ms-excel"),
        ]
        for export_format, filename, source_bytes, content_type in import_exports:
            preview_import = client.post(
                "/api/laboratory/optocoupler-tests/imports/preview",
                headers=technician,
                data={
                    "sample_id": str(sample_id),
                    "product_id": str(product_id),
                    "equipment_id": str(equipment_id),
                    "method_document_id": str(document_id),
                    "method_version": "1.0",
                    "specification_revision": "A",
                },
                files={"file": (filename, source_bytes, content_type)},
            )
            assert preview_import.status_code == 201, preview_import.text
            preview_body = preview_import.json()
            assert preview_body["valid_count"] == 1, {"format": export_format, "valid_count": preview_body["valid_count"], "invalid_count": preview_body["invalid_count"], "parsed_rows": preview_body.get("parsed_rows")}
            assert preview_body["invalid_count"] == 0, preview_body
            import_batch_id = preview_body["id"]
            commit_import = client.post(
                f"/api/laboratory/optocoupler-tests/imports/{import_batch_id}/commit",
                headers=technician,
            )
            assert commit_import.status_code == 200, commit_import.text
            assert commit_import.json()["status"] == "committed"
            imported_source = client.get(
                f"/api/laboratory/optocoupler-tests/imports/{import_batch_id}/source",
                headers=admin,
            )
            assert imported_source.status_code == 200, imported_source.text
            assert imported_source.content == source_bytes
            assert hashlib.sha256(imported_source.content).hexdigest() == preview_body["sha256"]

        imported_results_response = client.get(
            "/api/laboratory/optocoupler-tests",
            headers=admin,
            params={"sample_id": sample_id},
        )
        assert imported_results_response.status_code == 200, imported_results_response.text
        imported_results_by_unit = {
            record["unit_identifier"]: record
            for record in imported_results_response.json()
        }
        for unit_identifier in ("U3", "U4", "U5"):
            imported_record = imported_results_by_unit[unit_identifier]
            assert imported_record["parameter_code"] == "CTR"
            assert imported_record["measured_value"] == 120.0
            assert imported_record["verdict"] == "pass"
            assert imported_record["source_file_row"] == 2

        # Two simultaneous confirmations of one batch must serialize: one commits,
        # and the competing request observes the committed state and receives 409.
        from concurrent.futures import ThreadPoolExecutor

        concurrent_csv = io.StringIO(newline="")
        csv.writer(concurrent_csv).writerows(import_rows("U6"))
        concurrent_preview = client.post(
            "/api/laboratory/optocoupler-tests/imports/preview",
            headers=technician,
            data={
                "sample_id": str(sample_id),
                "product_id": str(product_id),
                "equipment_id": str(equipment_id),
                "method_document_id": str(document_id),
                "method_version": "1.0",
                "specification_revision": "A",
            },
            files={"file": ("concurrent-export.csv", concurrent_csv.getvalue().encode("utf-8"), "text/csv")},
        )
        assert concurrent_preview.status_code == 201, concurrent_preview.text
        concurrent_batch_id = concurrent_preview.json()["id"]
        with ThreadPoolExecutor(max_workers=2) as executor:
            concurrent_results = list(executor.map(
                lambda _: client.post(
                    f"/api/laboratory/optocoupler-tests/imports/{concurrent_batch_id}/commit",
                    headers=technician,
                ),
                range(2),
            ))
        assert sorted(response.status_code for response in concurrent_results) == [200, 409], [
            (response.status_code, response.text) for response in concurrent_results
        ]

        task_response = client.post(
            "/api/tasks",
            headers=admin,
            json={
                "task_code": f"E2E-TASK-{suffix}",
                "sample_id": sample_id,
                "template_id": template_id,
                "equipment_id": equipment_id,
                "method_version": "1.0",
                "assigned_to": user_ids["technician"],
                "notes": "Manual optocoupler CTR measurement; no ATE or automation equipment.",
            },
        )
        assert task_response.status_code == 201, task_response.text
        task_id = task_response.json()["id"]
        technician = {"Authorization": f"Bearer {tokens['technician']}"}
        start_response = client.post(f"/api/tasks/{task_id}/start", headers=technician)
        assert start_response.status_code == 200, start_response.text
        assert start_response.json()["status"] == "in_progress"

        result_response = client.post(
            "/api/laboratory/optocoupler-tests",
            headers=technician,
            json={
                "sample_id": sample_id,
                "product_id": product_id,
                "task_id": task_id,
                "unit_identifier": "U1",
                "parameter_code": "CTR",
                "test_type": "electrical",
                "measured_value": 120.0,
                "raw_readings": [119.0, 120.0, 121.0],
                "unit": "%",
                "test_conditions": {"led_forward_current_ma": 10.0, "collector_emitter_voltage_v": 5.0, "ambient_temperature_c": 25.0},
                "equipment_id": equipment_id,
                "method_document_id": document_id,
                "method_version": "1.0",
                "specification_revision": "A",
            },
        )
        assert result_response.status_code == 201, result_response.text
        assert result_response.json()["verdict"] == "pass"
        assert result_response.json()["test_stage"] == "electrical"

        # A second unit fails its approved CTR limit and must create a linked laboratory NC.
        failed_result_response = client.post(
            "/api/laboratory/optocoupler-tests",
            headers=technician,
            json={
                "sample_id": sample_id,
                "product_id": product_id,
                "task_id": task_id,
                "unit_identifier": "U2",
                "parameter_code": "CTR",
                "test_type": "electrical",
                "measured_value": 40.0,
                "raw_readings": [39.0, 40.0, 41.0],
                "unit": "%",
                "test_conditions": {"led_forward_current_ma": 10.0, "collector_emitter_voltage_v": 5.0, "ambient_temperature_c": 25.0},
                "equipment_id": equipment_id,
                "method_document_id": document_id,
                "method_version": "1.0",
                "specification_revision": "A",
            },
        )
        assert failed_result_response.status_code == 201, failed_result_response.text
        assert failed_result_response.json()["verdict"] == "fail"
        assert failed_result_response.json()["test_stage"] == "electrical"

        complete_response = client.post(
            f"/api/tasks/{task_id}/complete",
            headers=technician,
            json={"completion_evidence": "Original CTR record verified and task execution evidence checked."},
        )
        assert complete_response.status_code == 200, complete_response.text
        assert complete_response.json()["status"] == "completed"
        tracker.passed(["CSV/XLS/XLSX 预览与提交", "原始文件字节及 SHA-256 追溯", "并发提交返回 200/409", "手工检测任务执行", "CTR 合格/不合格判定"])
        tracker.start("不合格、FA、CAPA 与复测闭环")

        # Exercise the complete semiconductor laboratory NC/FA/CAPA closure path.
        nonconformities_response = client.get("/api/nonconformities", headers=admin)
        assert nonconformities_response.status_code == 200, nonconformities_response.text
        nc = next(
            item for item in nonconformities_response.json()
            if item["laboratory_optocoupler_test_record_id"] == failed_result_response.json()["id"]
        )
        nc_id = nc["id"]
        failure_analysis_response = client.post(
            f"/api/nonconformities/{nc_id}/failure-analysis",
            headers=reviewer,
            json={
                "analysis_method": "electrical_characterization",
                "failure_mode": "CTR below the approved lower acceptance boundary",
                "observed_evidence": "The second unit measured 40 percent CTR against the approved minimum of 50 percent.",
                "root_cause_hypothesis": "The unit may have an internal optocoupler transfer degradation requiring containment and investigation.",
                "hypothesis_verification": "The original raw readings and controlled method conditions were reviewed against the approved specification.",
                "conclusion": "The result is a unit-level nonconformity; no batch-wide rejection or manufacturing disposition is inferred.",
            },
        )
        assert failure_analysis_response.status_code == 201, failure_analysis_response.text
        nc_events_response = client.get(f"/api/nonconformities/{nc_id}/events", headers=admin)
        assert nc_events_response.status_code == 200, nc_events_response.text
        fa_event = next(
            event for event in nc_events_response.json()
            if event["event_type"] == "structured_failure_analysis_submitted"
        )
        fa_review_response = client.post(
            f"/api/nonconformities/{nc_id}/failure-analysis/{fa_event['id']}/review",
            headers=admin,
            json={"decision": "accepted", "notes": "Independent FA review accepts the source-linked electrical evidence and bounded conclusion."},
        )
        assert fa_review_response.status_code == 201, fa_review_response.text

        nc_update_response = client.patch(
            f"/api/nonconformities/{nc_id}",
            headers=reviewer,
            json={
                "status": "action_pending",
                "immediate_action": "Quarantine the affected submitted unit within the laboratory sample custody process and prevent result omission.",
                "root_cause": "The unit-level CTR result is below the approved specification boundary; investigation supports a device-level transfer degradation hypothesis.",
                "corrective_action": "Repeat the controlled electrical characterization on the identified unit and verify instrument/method conditions before disposition.",
                "due_at": future,
                "risk_level": "medium",
                "risk_assessment": "A single customer-submitted unit is affected; the laboratory retains the original evidence and does not infer manufacturing-lot disposition.",
            },
        )
        assert nc_update_response.status_code == 200, nc_update_response.text
        assert nc_update_response.json()["status"] == "action_pending"

        capa_create_response = client.post(
            f"/api/nonconformities/{nc_id}/capa-actions",
            headers=reviewer,
            json={
                "action_type": "corrective",
                "description": "Complete controlled repeat characterization and document verification of the affected optocoupler unit.",
                "owner_id": user_ids["report_creator"],
                "due_at": future,
            },
        )
        assert capa_create_response.status_code == 201, capa_create_response.text
        capa_id = capa_create_response.json()["id"]
        self_review_response = client.post(
            f"/api/capa-actions/{capa_id}/review",
            headers=reviewer,
            json={"decision": "approved", "notes": "Proposer cannot approve their own CAPA action."},
        )
        assert self_review_response.status_code == 403, self_review_response.text
        capa_approval_response = client.post(
            f"/api/capa-actions/{capa_id}/review",
            headers=admin,
            json={"decision": "approved", "notes": "Independent CAPA review confirms the scope and accountable owner."},
        )
        assert capa_approval_response.status_code == 200, capa_approval_response.text

        implementation_evidence = client.post(
            f"/api/nonconformities/{nc_id}/evidence",
            headers=report_creator,
            data={"evidence_type": "corrective_action", "description": "Controlled repeat characterization and method-condition verification."},
            files={"upload": ("corrective-action.txt", b"Controlled repeat characterization completed for unit U2; source identity and instrument conditions verified.", "text/plain")},
        )
        assert implementation_evidence.status_code == 201, implementation_evidence.text
        implementation_link = client.post(
            f"/api/capa-actions/{capa_id}/evidence",
            headers=admin,
            json={"evidence_id": implementation_evidence.json()["id"], "link_type": "implementation", "note": "Immutable corrective-action evidence."},
        )
        assert implementation_link.status_code == 201, implementation_link.text
        implementation_response = client.post(
            f"/api/capa-actions/{capa_id}/implementation",
            headers=report_creator,
            json={"summary": "The affected unit was re-characterized under the controlled method and the test setup was independently checked.", "evidence_reference": "E2E-SYNTHETIC-LAB-RETEST-EVIDENCE-U2"},
        )
        assert implementation_response.status_code == 200, implementation_response.text

        # Retest the original failed unit only after corrective-action implementation.
        retest_timestamp = datetime.now(timezone.utc).isoformat()
        retest_csv = io.StringIO(newline="")
        csv.writer(retest_csv).writerows([
            ["unit_identifier", "parameter_code", "measured_value", "unit", "raw_readings", "test_conditions", "measured_at"],
            ["U2", "CTR", 80.0, "%", "79;80;81", json.dumps({
                "led_forward_current_ma": 10.0,
                "collector_emitter_voltage_v": 5.0,
                "ambient_temperature_c": 25.0,
            }), retest_timestamp],
        ])
        retest_preview = client.post(
            "/api/laboratory/optocoupler-tests/imports/preview",
            headers=technician,
            data={
                "sample_id": str(sample_id),
                "product_id": str(product_id),
                "equipment_id": str(equipment_id),
                "method_document_id": str(document_id),
                "method_version": "1.0",
                "specification_revision": "A",
                "column_mapping": json.dumps({"measured_at": "measured_at"}),
                "retest_of_record_id": str(failed_result_response.json()["id"]),
                "retest_reason": "Controlled retest after corrective action implementation and setup verification.",
            },
            files={"file": ("controlled-retest.csv", retest_csv.getvalue().encode("utf-8"), "text/csv")},
        )
        assert retest_preview.status_code == 201, retest_preview.text
        retest_preview_body = retest_preview.json()
        assert retest_preview_body["valid_count"] == 1, retest_preview_body.get("rows")
        assert retest_preview_body["retest_of_record_id"] == failed_result_response.json()["id"], retest_preview_body
        assert retest_preview_body["retest_reason"] == "Controlled retest after corrective action implementation and setup verification.", retest_preview_body
        original_measured_at = datetime.fromisoformat(failed_result_response.json()["measured_at"])
        preview_retest_measured_at = datetime.fromisoformat(retest_preview_body["rows"][0]["measured_at"])
        assert preview_retest_measured_at >= original_measured_at, {
            "original_measured_at": original_measured_at.isoformat(),
            "retest_measured_at": preview_retest_measured_at.isoformat(),
        }
        retest_batch_id = retest_preview_body["id"]
        retest_commit = client.post(
            f"/api/laboratory/optocoupler-tests/imports/{retest_batch_id}/commit",
            headers=technician,
        )
        assert retest_commit.status_code == 200, retest_commit.text
        assert retest_commit.json()["status"] == "committed"
        retest_history = client.get(
            f"/api/laboratory/optocoupler-tests/retests/{failed_result_response.json()['id']}",
            headers=technician,
        )
        assert retest_history.status_code == 200, retest_history.text
        assert retest_history.json()["is_original_failed_record"] is True
        assert len(retest_history.json()["retests"]) == 1
        assert retest_history.json()["retests"][0]["original_verdict"] == "fail"
        assert retest_history.json()["retests"][0]["retest_verdict"] == "pass"
        assert retest_history.json()["retests"][0]["retest_import_batch_id"] == retest_batch_id
        retest_record_id = retest_history.json()["retests"][0]["retest_test_record_id"]

        capa_verifier = {"Authorization": f"Bearer {tokens['capa_verifier']}"}
        effectiveness_evidence = client.post(
            f"/api/nonconformities/{nc_id}/evidence",
            headers=capa_verifier,
            data={"evidence_type": "effectiveness", "description": "Independent effectiveness verification evidence."},
            files={"upload": ("effectiveness.txt", b"Independent verification confirms the corrective process is effective and traceable to unit U2.", "text/plain")},
        )
        assert effectiveness_evidence.status_code == 201, effectiveness_evidence.text
        effectiveness_link = client.post(
            f"/api/capa-actions/{capa_id}/evidence",
            headers=capa_verifier,
            json={"evidence_id": effectiveness_evidence.json()["id"], "link_type": "effectiveness", "note": "Independent effectiveness evidence."},
        )
        assert effectiveness_link.status_code == 201, effectiveness_link.text
        capa_verification_response = client.post(
            f"/api/capa-actions/{capa_id}/verification",
            headers=capa_verifier,
            json={"outcome": "effective", "evidence_reference": "E2E-SYNTHETIC-LAB-CAPA-EFFECTIVE-U2", "notes": "Independent verification confirms the implemented corrective action is effective and its source evidence is intact."},
        )
        assert capa_verification_response.status_code == 200, capa_verification_response.text
        assert capa_verification_response.json()["status"] == "verified"
        assert capa_verification_response.json()["verification_outcome"] == "effective"

        nc_effectiveness_response = client.post(
            f"/api/nonconformities/{nc_id}/effectiveness-verification",
            headers=capa_verifier,
            json={"outcome": "passed", "evidence_reference": "E2E-SYNTHETIC-LAB-NC-EFFECTIVE-U2", "notes": "The corrective action and independent evidence demonstrate effective containment and control."},
        )
        assert nc_effectiveness_response.status_code == 200, nc_effectiveness_response.text
        assert nc_effectiveness_response.json()["status"] == "effectiveness_check"
        nc_close_response = client.patch(
            f"/api/nonconformities/{nc_id}",
            headers=admin,
            json={"status": "closed"},
        )
        assert nc_close_response.status_code == 200, nc_close_response.text
        assert nc_close_response.json()["status"] == "closed"
        final_nc_events = client.get(f"/api/nonconformities/{nc_id}/events", headers=admin)
        assert final_nc_events.status_code == 200, final_nc_events.text
        assert {"created", "structured_failure_analysis_submitted", "structured_failure_analysis_reviewed", "capa_action_proposed", "capa_action_reviewed", "capa_action_implemented", "effectiveness_verified", "updated"} <= {
            event["event_type"] for event in final_nc_events.json()
        }

        nc_audit_response = client.get(
            "/api/audit-logs",
            headers=admin,
            params={"entity_type": "nonconformity", "entity_id": str(nc_id), "limit": 500},
        )
        assert nc_audit_response.status_code == 200, nc_audit_response.text
        nc_audit_actions = {entry["action"] for entry in nc_audit_response.json()}
        assert {"nonconformity.update", "nonconformity.effectiveness_verify"} <= nc_audit_actions
        technician_audit_denial = client.get("/api/audit-logs", headers=technician)
        assert technician_audit_denial.status_code == 403, technician_audit_denial.text
        tracker.passed(["失败结果自动关联 NC", "FA 提交及独立审核", "CAPA 独立批准与实施证据", "原失败记录保留并关联复测", "CAPA/NC 独立有效性验证及关闭", "未授权人员读取审计日志被拒绝"])
        tracker.start("报告编制、技术审核、批准与交付")

        report_creator = {"Authorization": f"Bearer {tokens['report_creator']}"}
        report_response = client.post(
            "/api/laboratory/optocoupler-tests/reports",
            headers=report_creator,
            json={"report_code": f"E2E-REPORT-{suffix}", "sample_id": sample_id},
        )
        assert report_response.status_code == 201, report_response.text
        report_id = report_response.json()["id"]
        submit_response = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{report_id}/submit-technical-review",
            headers=report_creator,
        )
        assert submit_response.status_code == 200, submit_response.text

        technical_reviewer = {"Authorization": f"Bearer {tokens['technical_reviewer']}"}
        technical_review_response = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{report_id}/technical-review",
            headers=technical_reviewer,
            json={"decision": "accepted", "notes": "Technical data and source traceability independently reviewed."},
        )
        assert technical_review_response.status_code == 200, technical_review_response.text
        assert technical_review_response.json()["status"] == "technically_reviewed"

        report_approver = {"Authorization": f"Bearer {tokens['report_approver']}"}
        reviewer_approval_denial = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{report_id}/approve",
            headers=technical_reviewer,
        )
        assert reviewer_approval_denial.status_code == 403, reviewer_approval_denial.text
        creator_approval_denial = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{report_id}/approve",
            headers=report_creator,
        )
        assert creator_approval_denial.status_code == 403, creator_approval_denial.text
        approval_response = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{report_id}/approve",
            headers=report_approver,
        )
        assert approval_response.status_code == 200, approval_response.text
        assert approval_response.json()["status"] == "approved"

        delivery_response = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{report_id}/deliveries",
            headers=report_creator,
            json={
                "channel": "portal",
                "recipient_name": "E2E Synthetic Customer QA",
                "recipient_email": "qa@example.invalid",
                "evidence_reference": f"PORTAL-ACK-E2E-{suffix}",
                "notes": "Customer portal delivery recorded by the independent laboratory.",
            },
        )
        assert delivery_response.status_code == 201, delivery_response.text
        delivery_id = delivery_response.json()["id"]
        pdf_response = client.get(
            f"/api/laboratory/optocoupler-tests/reports/{report_id}/deliveries/{delivery_id}/pdf",
            headers=admin,
        )
        assert pdf_response.status_code == 200, pdf_response.text
        assert pdf_response.content.startswith(b"%PDF-")
        tracker.passed(["报告由创建人编制", "技术审核人与批准人分离", "创建人和技术审核人不能批准", "批准报告交付", "交付 PDF 可生成"])
        tracker.start("投诉、报告修订、替代交付与召回")

        # Customer complaint: reject cross-customer linkage, then complete the
        # independent investigation/response cycle with the already verified NC.
        complaint_payload = {
            "complaint_code": f"E2E-COMPLAINT-{suffix}",
            "customer_id": customer_id,
            "sample_id": sample_id,
            "laboratory_report_id": report_id,
            "source": "customer",
            "subject": "Customer questions the low CTR result for unit U2",
            "description": "Customer requests a traceable explanation of the failed CTR result and the laboratory's corrective-action evidence.",
            "received_at": (now - timedelta(minutes=1)).isoformat(),
        }
        cross_customer_complaint = client.post(
            "/api/laboratory/complaints",
            headers=sample_manager,
            json={**complaint_payload, "customer_id": other_customer_id},
        )
        assert cross_customer_complaint.status_code == 422, cross_customer_complaint.text
        cross_customer_report_complaint = client.post(
            "/api/laboratory/complaints",
            headers=sample_manager,
            json={
                **complaint_payload,
                "complaint_code": f"E2E-CROSS-REPORT-{suffix}",
                "customer_id": other_customer_id,
                "sample_id": None,
            },
        )
        assert cross_customer_report_complaint.status_code == 422, cross_customer_report_complaint.text
        complaint_response = client.post(
            "/api/laboratory/complaints",
            headers=sample_manager,
            json=complaint_payload,
        )
        assert complaint_response.status_code == 201, complaint_response.text
        complaint_id = complaint_response.json()["id"]
        complaint_assignment = client.post(
            f"/api/laboratory/complaints/{complaint_id}/assign",
            headers=sample_manager,
            json={
                "assigned_to": user_ids["technician"],
                "assignment_notes": "Assign independent investigation to the authorized electrical test technician.",
            },
        )
        assert complaint_assignment.status_code == 200, complaint_assignment.text
        complaint_investigation = client.post(
            f"/api/laboratory/complaints/{complaint_id}/investigation",
            headers=technician,
            json={
                "investigation_summary": "Reviewed the approved CTR specification, source readings, equipment calibration and the completed NC/CAPA evidence.",
                "root_cause": "The submitted unit's measured CTR is below the approved specification lower limit.",
                "corrective_action": "Preserve the original result, retain the affected-unit traceability and verify the controlled retest evidence.",
                "proposed_response": "Explain the unit-level nonconformity and provide the approved corrective-action and independent effectiveness evidence.",
            },
        )
        assert complaint_investigation.status_code == 200, complaint_investigation.text
        complaint_self_review = client.post(
            f"/api/laboratory/complaints/{complaint_id}/response-review",
            headers=sample_manager,
            json={"decision": "approved", "review_notes": "Complaint registrar cannot independently approve the response."},
        )
        assert complaint_self_review.status_code == 403, complaint_self_review.text
        complaint_review = client.post(
            f"/api/laboratory/complaints/{complaint_id}/response-review",
            headers=reviewer,
            json={
                "decision": "approved",
                "review_notes": "Independent review confirms the response is evidence-based, bounded to the submitted unit and consistent with the closed NC/CAPA record.",
            },
        )
        assert complaint_review.status_code == 200, complaint_review.text

        # Apply an independently approved source-data correction to a new report
        # version; preserve the predecessor and notify/obtain customer acknowledgement.
        original_report_id = report_id
        original_delivery_id = delivery_id
        correction_request = client.post(
            "/api/laboratory/optocoupler-tests/corrections",
            headers=report_creator,
            json={
                "report_id": original_report_id,
                "complaint_id": complaint_id,
                "test_record_id": failed_result_response.json()["id"],
                "corrected_measured_value": 42.0,
                "reason": "Customer source-record reconciliation identified a transcription correction for the reported CTR observation.",
                "evidence_reference": f"E2E-SYNTHETIC-SOURCE-RECONCILIATION-{suffix}",
            },
        )
        assert correction_request.status_code == 201, correction_request.text
        correction_id = correction_request.json()["id"]
        correction_review = client.post(
            f"/api/laboratory/optocoupler-tests/corrections/{correction_id}/review",
            headers=admin,
            json={
                "decision": "approved",
                "notes": "Independent reviewer verified the source evidence, before/after values and continued nonconforming verdict.",
            },
        )
        assert correction_review.status_code == 200, correction_review.text
        assert correction_review.json()["status"] == "approved"
        revision_response = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{original_report_id}/revisions",
            headers=report_creator,
            json={
                "correction_request_id": correction_id,
                "reason": "Issue a controlled replacement report after independent approval of the customer-linked data correction.",
            },
        )
        assert revision_response.status_code == 201, revision_response.text
        revision_id = revision_response.json()["id"]
        assert revision_response.json()["version"] == 2
        assert revision_response.json()["supersedes_report_id"] == original_report_id
        scope_reassessment = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{revision_id}/reassess-technical-scope",
            headers=report_creator,
        )
        assert scope_reassessment.status_code == 200, scope_reassessment.text
        revision_submit = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{revision_id}/submit-technical-review",
            headers=report_creator,
        )
        assert revision_submit.status_code == 200, revision_submit.text
        revision_technical_review = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{revision_id}/technical-review",
            headers=technical_reviewer,
            json={"decision": "accepted", "notes": "Independent review verified correction lineage and reassessed technical scope."},
        )
        assert revision_technical_review.status_code == 200, revision_technical_review.text
        revision_approval = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{revision_id}/approve",
            headers=report_approver,
        )
        assert revision_approval.status_code == 200, revision_approval.text
        assert revision_approval.json()["status"] == "approved"
        original_report_after_revision = client.get(
            f"/api/laboratory/optocoupler-tests/reports/{original_report_id}",
            headers=admin,
        )
        assert original_report_after_revision.status_code == 200, original_report_after_revision.text
        assert original_report_after_revision.json()["status"] == "superseded"
        revision_delivery = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{revision_id}/deliveries",
            headers=report_creator,
            json={
                "channel": "portal",
                "recipient_name": "E2E Synthetic Customer QA",
                "recipient_email": "qa@example.invalid",
                "evidence_reference": f"E2E-SYNTHETIC-PORTAL-REVISION-ACK-{suffix}",
                "notes": "Approved replacement report delivered to the original customer recipient.",
                "replaces_delivery_id": original_delivery_id,
            },
        )
        assert revision_delivery.status_code == 201, revision_delivery.text
        revision_delivery_id = revision_delivery.json()["id"]
        supersession_notice = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{original_report_id}/supersession-notices",
            headers=report_creator,
            json={
                "replacement_report_id": revision_id,
                "original_delivery_id": original_delivery_id,
                "replacement_delivery_id": revision_delivery_id,
                "notice_type": "superseded",
                "channel": "portal",
                "evidence_reference": f"E2E-SYNTHETIC-PORTAL-SUPERSESSION-NOTICE-{suffix}",
                "notes": "Customer notified that the earlier report is superseded by the approved corrected revision.",
            },
        )
        assert supersession_notice.status_code == 201, supersession_notice.text
        supersession_notice_id = supersession_notice.json()["id"]
        supersession_opened = client.post(
            f"/api/laboratory/optocoupler-tests/notices/{supersession_notice_id}/follow-up-events",
            headers=report_creator,
            json={
                "event_type": "opened",
                "response_due_at": (now + timedelta(days=30)).isoformat(),
                "notes": "Customer portal delivery of the supersession notice was opened.",
            },
        )
        assert supersession_opened.status_code == 201, supersession_opened.text
        supersession_acknowledged = client.post(
            f"/api/laboratory/optocoupler-tests/notices/{supersession_notice_id}/follow-up-events",
            headers=report_creator,
            json={
                "event_type": "acknowledged",
                "evidence_reference": f"E2E-SYNTHETIC-CUSTOMER-ACK-SUPERSESSION-{suffix}",
                "notes": "Customer QA acknowledged receipt of the corrected replacement report and supersession notice.",
            },
        )
        assert supersession_acknowledged.status_code == 201, supersession_acknowledged.text
        report_id = revision_id
        delivery_id = revision_delivery_id

        complaint_dispatch = client.post(
            f"/api/laboratory/complaints/{complaint_id}/send-response",
            headers=sample_manager,
            json={
                "delivery_method": "customer_portal",
                "evidence_reference": f"E2E-SYNTHETIC-CUSTOMER-PORTAL-RESPONSE-{suffix}",
                "dispatch_notes": "Approved customer response issued through the customer portal.",
            },
        )
        assert complaint_dispatch.status_code == 200, complaint_dispatch.text
        complaint_nc_link = client.post(
            f"/api/laboratory/complaints/{complaint_id}/nonconformities",
            headers=sample_manager,
            json={
                "nonconformity_id": nc_id,
                "linkage_reason": "The customer's disputed CTR result is the same sample-linked nonconformity with completed independent CAPA effectiveness verification.",
            },
        )
        assert complaint_nc_link.status_code == 201, complaint_nc_link.text
        complaint_close = client.post(
            f"/api/laboratory/complaints/{complaint_id}/close",
            headers=admin,
            json={"closure_notes": "Customer response issued; linked NC is closed with passed independent CAPA effectiveness evidence."},
        )
        assert complaint_close.status_code == 200, complaint_close.text
        assert complaint_close.json()["status"] == "closed"
        complaint_events = client.get(
            f"/api/laboratory/complaints/{complaint_id}/events",
            headers=admin,
        )
        assert complaint_events.status_code == 200, complaint_events.text
        assert {
            "received", "assigned", "investigation_submitted", "response_approved",
            "response_sent", "nonconformity_linked", "closed",
        } <= {event["action"] for event in complaint_events.json()}
        complaint_audit_response = client.get(
            "/api/audit-logs",
            headers=admin,
            params={
                "entity_type": "laboratory_complaint",
                "entity_id": str(complaint_id),
                "limit": 500,
            },
        )
        assert complaint_audit_response.status_code == 200, complaint_audit_response.text
        complaint_audit_actions = {entry["action"] for entry in complaint_audit_response.json()}
        assert {
            "laboratory.complaint.received",
            "laboratory.complaint.assigned",
            "laboratory.complaint.investigation_submitted",
            "laboratory.complaint.response_approved",
            "laboratory.complaint.response_sent",
            "laboratory.complaint.nonconformity_linked",
            "laboratory.complaint.closed",
        } <= complaint_audit_actions

        approver_self_recall = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{report_id}/recall",
            headers=report_approver,
            json={"reason": "Approver cannot independently recall the report they approved."},
        )
        assert approver_self_recall.status_code == 403, approver_self_recall.text
        recall_response = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{report_id}/recall",
            headers=admin,
            json={"reason": "Post-delivery review identified a material traceability discrepancy requiring controlled withdrawal."},
        )
        assert recall_response.status_code == 200, recall_response.text
        assert recall_response.json()["status"] == "recalled"
        recall_notice_response = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{report_id}/recall-notices",
            headers=admin,
            json={
                "original_delivery_id": delivery_id,
                "channel": "portal",
                "evidence_reference": f"E2E-SYNTHETIC-PORTAL-RECALL-{suffix}",
                "notes": "Customer notification of recalled report recorded against the original delivery.",
            },
        )
        assert recall_notice_response.status_code == 201, recall_notice_response.text
        assert recall_notice_response.json()["notice_type"] == "recalled"
        duplicate_recall_notice = client.post(
            f"/api/laboratory/optocoupler-tests/reports/{report_id}/recall-notices",
            headers=admin,
            json={
                "original_delivery_id": delivery_id,
                "channel": "portal",
                "evidence_reference": f"E2E-SYNTHETIC-PORTAL-RECALL-DUPLICATE-{suffix}",
            },
        )
        assert duplicate_recall_notice.status_code == 409, duplicate_recall_notice.text
        recall_notices = client.get(
            f"/api/laboratory/optocoupler-tests/reports/{report_id}/notices",
            headers=admin,
        )
        assert recall_notices.status_code == 200, recall_notices.text
        assert any(
            notice["notice_type"] == "recalled"
            and notice["original_delivery_id"] == delivery_id
            and notice["recipient_name"] == "E2E Synthetic Customer QA"
            for notice in recall_notices.json()
        )

        report_audit_response = client.get(
            "/api/audit-logs",
            headers=admin,
            params={"limit": 500},
        )
        assert report_audit_response.status_code == 200, report_audit_response.text
        report_audit_actions = {entry["action"] for entry in report_audit_response.json()}
        assert {
            "laboratory.optocoupler_report.create",
            "laboratory.optocoupler_report.submit_review",
            "laboratory.optocoupler_report.technical_review",
            "laboratory.optocoupler_report.approve",
            "laboratory.optocoupler_report.deliver",
            "laboratory.optocoupler_report.recall",
            "laboratory.optocoupler_report.recall_notice",
            "laboratory.optocoupler_report.revision.create",
            "laboratory.optocoupler_report.supersession_notice",
            "laboratory.optocoupler_report.notice_follow_up_event",
        } <= report_audit_actions

        assert client.get("/api/contracts", headers=admin).status_code == 200
        assert client.get("/api/samples", headers={"Authorization": f"Bearer {tokens['reviewer']}"}).status_code == 200
        # Adverse calibration: assess the prior measurement window and require independent review.
        impact_calibrated_at = datetime.now(timezone.utc)
        adverse_calibration = client.post(
            f"/api/equipment/{equipment_id}/calibrations",
            headers=admin,
            json={
                "certificate_number": f"CAL-FAIL-E2E-{suffix}",
                "calibrated_at": impact_calibrated_at.isoformat(),
                "valid_until": (impact_calibrated_at + timedelta(days=30)).isoformat(),
                "result": "fail",
                "certificate_reference": f"CAL-FAIL-E2E-{suffix}",
            },
        )
        assert adverse_calibration.status_code == 201, adverse_calibration.text
        adverse_calibration_id = adverse_calibration.json()["id"]
        adverse_certificate = client.post(
            f"/api/equipment/{equipment_id}/calibrations/{adverse_calibration_id}/certificate",
            headers=admin,
            files={"file": (f"CAL-FAIL-E2E-{suffix}.pdf", b"%PDF-1.4\\n% synthetic adverse calibration evidence\\n%%EOF\\n", "application/pdf")},
        )
        assert adverse_certificate.status_code == 201, adverse_certificate.text
        impact_candidates = client.get(
            f"/api/equipment/{equipment_id}/calibration-impact/{adverse_calibration_id}",
            headers=admin,
        )
        assert impact_candidates.status_code == 200, impact_candidates.text
        assert impact_candidates.json()["candidate_count"] >= 1, impact_candidates.json()
        impact_create = client.post(
            f"/api/equipment/{equipment_id}/calibrations/{adverse_calibration_id}/impact-assessments",
            headers=admin,
            json={
                "assessment_rationale": "Synthetic acceptance exercise: review the interval between the last passing calibration and the adverse calibration, including linked results and reports.",
                "evidence_reference": f"DEMO-CAL-IMPACT-{suffix}",
            },
        )
        assert impact_create.status_code == 201, impact_create.text
        impact_assessment_id = impact_create.json()["id"]
        assert impact_create.json()["candidate_test_record_ids"]
        impact_review = client.post(
            f"/api/equipment/calibration-impact-assessments/{impact_assessment_id}/review",
            headers=reviewer,
            json={
                "disposition": "no_impact",
                "review_notes": "Synthetic-only exercise: source records and calibration evidence reviewed; no adverse measurement impact is concluded for this test fixture.",
            },
        )
        assert impact_review.status_code == 200, impact_review.text
        assert impact_review.json()["status"] == "reviewed"
        assert impact_review.json()["reviewed_by"] == user_ids["reviewer"]
        assert impact_review.json()["reviewed_by"] != impact_review.json()["created_by"]
        impact_audit = client.get(
            "/api/audit-logs",
            headers=admin,
            params={"entity_type": "equipment_calibration_impact_assessment", "entity_id": str(impact_assessment_id), "limit": 100},
        )
        assert impact_audit.status_code == 200, impact_audit.text
        assert {"equipment.calibration_impact.assessment.create", "equipment.calibration_impact.assessment.review"} <= {item["action"] for item in impact_audit.json()}
        # Independent trial-feedback lifecycle: intake -> triage -> defect fix -> failed verification -> rework -> passed verification -> closure.
        trial_feedback = client.post(
            "/api/laboratory/trial-feedback",
            headers={"Authorization": f"Bearer {tokens['technician']}"},
            json={
                "feedback_code": f"TF-E2E-{suffix}",
                "source": "user_acceptance",
                "trial_reference": f"TRIAL-{suffix}",
                "module": "optocoupler_reports",
                "category": "bug",
                "title": "Synthetic trial feedback: report filter loses selected status",
                "description": "Synthetic-only reproduction of a report list filter regression during user acceptance.",
                "reproduction_steps": "Open report list; select approved status; refresh the list.",
                "expected_result": "Approved reports remain filtered.",
                "actual_result": "Filter selection is lost.",
                "severity": "medium",
            },
        )
        assert trial_feedback.status_code == 201, trial_feedback.text
        trial_feedback_id = trial_feedback.json()["id"]
        denied_feedback_read = client.get(
            "/api/laboratory/trial-feedback",
            headers={"Authorization": f"Bearer {tokens['report_approver']}"},
        )
        assert denied_feedback_read.status_code == 403, denied_feedback_read.text
        triage_feedback = client.post(
            f"/api/laboratory/trial-feedback/{trial_feedback_id}/triage",
            headers=reviewer,
            json={"decision": "defect", "assigned_to": user_ids["technician"], "defect_reference": f"DEFECT-{suffix}", "notes": "Reproduced in trial; classify as a software defect and assign remediation."},
        )
        assert triage_feedback.status_code == 200, triage_feedback.text
        assert triage_feedback.json()["status"] == "defect_open"
        start_feedback = client.post(
            f"/api/laboratory/trial-feedback/{trial_feedback_id}/start",
            headers={"Authorization": f"Bearer {tokens['technician']}"},
        )
        assert start_feedback.status_code == 200, start_feedback.text
        resolve_feedback = client.post(
            f"/api/laboratory/trial-feedback/{trial_feedback_id}/resolve",
            headers={"Authorization": f"Bearer {tokens['technician']}"},
            json={"fix_commit_sha": "0123456789abcdef0123456789abcdef01234567", "fix_version": "trial-fix-1", "resolution_notes": "Synthetic remediation prepared; ready for independent verification."},
        )
        assert resolve_feedback.status_code == 200, resolve_feedback.text
        self_verify_feedback = client.post(
            f"/api/laboratory/trial-feedback/{trial_feedback_id}/verify",
            headers={"Authorization": f"Bearer {tokens['technician']}"},
            json={"result": "passed", "evidence": "The implementer must not verify their own remediation."},
        )
        assert self_verify_feedback.status_code == 403, self_verify_feedback.text
        failed_verify_feedback = client.post(
            f"/api/laboratory/trial-feedback/{trial_feedback_id}/verify",
            headers=reviewer,
            json={"result": "failed", "evidence": "First independent verification failed; filter selection still resets after refresh."},
        )
        assert failed_verify_feedback.status_code == 200, failed_verify_feedback.text
        assert failed_verify_feedback.json()["status"] == "reopened"
        restart_feedback = client.post(
            f"/api/laboratory/trial-feedback/{trial_feedback_id}/start",
            headers={"Authorization": f"Bearer {tokens['technician']}"},
        )
        assert restart_feedback.status_code == 200, restart_feedback.text
        resolve_again = client.post(
            f"/api/laboratory/trial-feedback/{trial_feedback_id}/resolve",
            headers={"Authorization": f"Bearer {tokens['technician']}"},
            json={"fix_commit_sha": "abcdef0123456789abcdef0123456789abcdef01", "fix_version": "trial-fix-2", "resolution_notes": "Second correction prepared after failed verification; ready for retest."},
        )
        assert resolve_again.status_code == 200, resolve_again.text
        passed_verify_feedback = client.post(
            f"/api/laboratory/trial-feedback/{trial_feedback_id}/verify",
            headers=reviewer,
            json={"result": "passed", "evidence": "Independent retest passed; status filter persists after reload."},
        )
        assert passed_verify_feedback.status_code == 200, passed_verify_feedback.text
        assert passed_verify_feedback.json()["status"] == "verified"
        close_feedback = client.post(
            f"/api/laboratory/trial-feedback/{trial_feedback_id}/close",
            headers=admin,
        )
        assert close_feedback.status_code == 200, close_feedback.text
        assert close_feedback.json()["status"] == "closed"
        feedback_audit = client.get(
            "/api/audit-logs",
            headers=admin,
            params={"entity_type": "laboratory_trial_feedback", "entity_id": str(trial_feedback_id), "limit": 100},
        )
        assert feedback_audit.status_code == 200, feedback_audit.text
        assert {"laboratory.trial_feedback.submit", "laboratory.trial_feedback.triage", "laboratory.trial_feedback.defect_opened", "laboratory.trial_feedback.verified", "laboratory.trial_feedback.closed"} <= {entry["action"] for entry in feedback_audit.json()}
        tracker.passed(["投诉跨客户关联拒绝并完成调查/响应/关闭", "源数据修正独立批准", "报告版本 2 保留 supersedes 关系", "替代交付与客户通知/确认留痕", "报告撤回与重复通知防护", "报告/投诉/校准影响审计事件可查询", "不合格校准识别历史影响候选并由第三人独立审核", "试用反馈独立登记、越权读取拒绝、缺陷分派、修复、失败复验、返工、通过复验及独立关闭全链路通过"])
