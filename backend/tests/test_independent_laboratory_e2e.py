"""Real PostgreSQL/API smoke test for the independent-laboratory intake workflow.

Run explicitly after Alembic upgrade with LIMS_RUN_E2E=1. The ordinary unit-test
job intentionally skips this because it runs before the CI migration step.
"""
from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

pytestmark = pytest.mark.skipif(
    os.getenv("LIMS_RUN_E2E") != "1",
    reason="requires a migrated disposable PostgreSQL database",
)


def test_customer_contract_sample_receipt_workflow_through_authenticated_api():
    from app.core.security import hash_password
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool
    from app.core.config import settings
    from app.main import DEFAULT_ROLES, app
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

    asyncio.run(seed_identities())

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

        customer_response = client.post(
            "/api/customers",
            headers=admin,
            json={
                "customer_code": f"E2E-CUST-{suffix}",
                "name": "Independent IC Customer",
                "contact_name": "Lab Contact",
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
                "scope": "Optocoupler final electrical and reliability testing",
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
            "manufacturer": "IC Customer",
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

        # Controlled method: author, archive the original PDF, then obtain an independent approval.
        method_code = f"SOP-OPTO-E2E-{suffix}"
        document_response = client.post(
            "/api/documents",
            headers=admin,
            json={
                "document_code": method_code,
                "title": "Optocoupler electrical test method",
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
                "name": "Manual CTR measurement instrument",
                "model": "E2E-METER",
                "serial_number": f"SN-{suffix}",
                "location": "Independent semiconductor laboratory",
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

        complete_response = client.post(
            f"/api/tasks/{task_id}/complete",
            headers=technician,
            json={"completion_evidence": "Original CTR record verified and task execution evidence checked."},
        )
        assert complete_response.status_code == 200, complete_response.text
        assert complete_response.json()["status"] == "completed"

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
                "recipient_name": "Customer QA",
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

        assert client.get("/api/contracts", headers=admin).status_code == 200
        assert client.get("/api/samples", headers={"Authorization": f"Bearer {tokens['reviewer']}"}).status_code == 200
