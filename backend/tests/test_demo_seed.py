"""Safety gates for synthetic demo seeding."""

import asyncio

import pytest

from app.demo_seed import seed_demo_data


def test_demo_seed_requires_explicit_demo_mode(monkeypatch):
    monkeypatch.delenv("LIMS_DEMO_MODE", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://lims:secret@db:5432/lims_demo")
    with pytest.raises(SystemExit, match="LIMS_DEMO_MODE=1"):
        asyncio.run(seed_demo_data())


def test_demo_seed_rejects_non_demo_database(monkeypatch):
    monkeypatch.setenv("LIMS_DEMO_MODE", "1")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://lims:secret@db:5432/lims")
    with pytest.raises(SystemExit, match="isolated lims_demo database"):
        asyncio.run(seed_demo_data())


def test_demo_seed_contains_only_marked_master_data_and_no_lab_evidence():
    import inspect

    source = inspect.getsource(seed_demo_data)
    assert "【演示】" in source
    assert "demo_only" in source
    assert "acceptance_limits" in source
    assert "is_active=False" in source
    for forbidden in (
        "Sample(",
        "OptocouplerTestRecord(",
        "LaboratoryOptocouplerTestRecord(",
        "Report(",
        "Calibration(",
        "MethodValidation(",
        "PersonnelAuthorization(",
    ):
        assert forbidden not in source

def test_demo_seed_identifiers_are_unambiguously_synthetic():
    from app.demo_seed import (
        DEMO_CONTRACT_CODE,
        DEMO_CUSTOMER_CODE,
        DEMO_TEMPLATE_CODE,
    )

    assert DEMO_CUSTOMER_CODE.startswith("DEMO-")
    assert DEMO_CONTRACT_CODE.startswith("DEMO-")
    assert DEMO_TEMPLATE_CODE.startswith("DEMO-")
