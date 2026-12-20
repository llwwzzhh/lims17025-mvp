"""Real PostgreSQL/API smoke test for the independent-laboratory intake workflow.

Run explicitly after Alembic upgrade with LIMS_RUN_E2E=1. The ordinary unit-test
job intentionally skips this because it runs before the CI migration step.
"""
from __future__ import annotations

import asyncio
import os
import uuid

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
    }
    usernames = {key: f"e2e_{key}_{suffix}" for key in passwords}

    seed_engine = create_async_engine(settings.database_url, poolclass=NullPool)
    SeedSession = async_sessionmaker(seed_engine, expire_on_commit=False)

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
            ):
                db.add(User(
                    username=usernames[key],
                    full_name=f"E2E {key}",
                    password_hash=hash_password(passwords[key]),
                    is_active=True,
                    roles=[roles[role_key]],
                ))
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

        assert client.get("/api/contracts", headers=admin).status_code == 200
        assert client.get("/api/samples", headers={"Authorization": f"Bearer {tokens['reviewer']}"}).status_code == 200
