"""Liveness and readiness endpoints."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from sqlalchemy import select, text

from app.core.config import settings
from app.version import __version__
from app.db import SessionLocal, engine
from app.models.identity import Role
from app.api.report_settings import router as report_settings_router
from app.api.laboratory_feedback import router as laboratory_feedback_router
from app.api.personnel import router as personnel_router
from app.api.equipment import router as equipment_router
from app.api.semiconductor import router as semiconductor_router
from app.api.semiconductor_quality import router as semiconductor_quality_router
from app.api.optocoupler import router as optocoupler_router
from app.api.laboratory_governance import router as laboratory_governance_router
from app.api.laboratory_confidentiality import router as laboratory_confidentiality_router
from app.api.laboratory_scope import router as laboratory_scope_router
from app.api.laboratory_complaints import router as laboratory_complaints_router
from app.api.laboratory_opto_tests import router as laboratory_opto_tests_router
from app.api.laboratory_opto_summary import router as laboratory_opto_summary_router
from app.api.laboratory_opto_reports import router as laboratory_opto_reports_router
from app.api.laboratory_opto_corrections import router as laboratory_opto_corrections_router
from app.api.laboratory_opto_imports import router as laboratory_opto_imports_router
from app.api.laboratory_reliability import router as laboratory_reliability_router
from app.api.laboratory_external_providers import router as laboratory_external_providers_router
from app.api.laboratory_external_assessments import router as laboratory_external_assessments_router
from app.api.laboratory_proficiency_testing import router as laboratory_proficiency_testing_router
from app.api.external_test_results import router as external_test_results_router

DEFAULT_ROLES = [
    ("admin", "系统管理员", ["*"]),
    ("quality_manager", "质量负责人", ["reports.create", "reports.read", "reports.deliver", "reports.settings.manage", "personnel.read", "personnel.manage", "contracts.manage", "users.read", "documents.manage", "documents.read", "documents.approve", "nonconformities.manage", "nonconformities.read", "audit.read", "contracts.read", "contracts.review", "samples.read", "equipment.read", "equipment.manage", "templates.read", "templates.manage", "tasks.read", "tasks.manage", "system_validation.manage", "system_validation.read", "system_validation.approve", "data.read", "data.correct", "ic.read", "ic.manage", "ic.execute", "ic.specifications.approve", "laboratory.impartiality.manage", "laboratory.impartiality.read", "laboratory.impartiality.review", "laboratory.confidentiality.manage", "laboratory.confidentiality.read", "laboratory.confidentiality.review", "laboratory.scope.manage", "laboratory.scope.read", "laboratory.scope.approve", "laboratory.methods.read", "laboratory.methods.manage", "laboratory.methods.review", "laboratory.uncertainty.read", "laboratory.uncertainty.manage", "laboratory.uncertainty.review", "laboratory.quality_objectives.read", "laboratory.risk.read", "laboratory.opto_tests.read", "laboratory.reliability.read", "laboratory.reliability.manage", "laboratory.reliability.execute", "laboratory.opto_import_templates.read", "laboratory.opto_import_templates.manage", "laboratory.complaints.manage", "laboratory.complaints.read", "laboratory.complaints.review", "laboratory.complaints.close", "laboratory.complaints.reopen", "laboratory.audit.read", "laboratory.audit.manage", "laboratory.audit.approve", "laboratory.management_review.read", "laboratory.management_review.manage", "laboratory.management_review.approve", "laboratory.quality_objectives.read", "laboratory.quality_objectives.manage", "laboratory.risk.read", "laboratory.risk.manage", "laboratory.risk.review", "laboratory.environment.read", "laboratory.environment.manage", "laboratory.environment.review", "laboratory.providers.read", "laboratory.providers.manage", "laboratory.providers.approve", "laboratory.providers.evaluate", "laboratory.external_results.submit", "laboratory.external_results.review", "laboratory.external_assessments.manage", "laboratory.external_assessments.read", "laboratory.pt_ilc.manage", "laboratory.pt_ilc.read", "laboratory.feedback.create", "laboratory.feedback.read", "laboratory.feedback.manage"]),
    ("technical_reviewer", "技术审核人", ["laboratory.scope.read", "laboratory.scope.approve", "laboratory.methods.read", "laboratory.methods.review", "laboratory.uncertainty.read", "laboratory.uncertainty.review", "laboratory.environment.read", "laboratory.environment.review", "laboratory.opto_tests.read", "laboratory.reliability.read", "laboratory.impartiality.read", "laboratory.impartiality.review", "laboratory.confidentiality.read", "laboratory.confidentiality.review", "laboratory.complaints.read", "laboratory.complaints.review", "laboratory.providers.read", "laboratory.providers.evaluate", "laboratory.external_assessments.read", "laboratory.pt_ilc.read", "laboratory.pt_ilc.evaluate", "laboratory.pt_ilc.review", "laboratory.external_results.submit", "laboratory.external_results.review", "ic.read", "users.read", "tasks.review", "reports.review", "reports.read", "contracts.read", "samples.read", "documents.read", "equipment.read", "templates.read", "tasks.read", "data.read", "laboratory.feedback.create"]),
    ("report_approver", "报告批准人", ["ic.read", "reports.approve", "reports.read", "laboratory.feedback.create"]),
    ("technician", "检测人员", ["samples.read", "tasks.execute", "tasks.read", "data.record", "contracts.read", "documents.read", "equipment.read", "templates.read", "ic.read", "ic.execute", "laboratory.opto_tests.read", "laboratory.opto_import_templates.read", "laboratory.opto_tests.execute", "laboratory.reliability.read", "laboratory.reliability.execute", "laboratory.pt_ilc.read", "laboratory.pt_ilc.submit", "laboratory.complaints.read", "laboratory.complaints.investigate", "laboratory.feedback.create"]),
    ("sample_manager", "样品管理员", ["samples.manage", "samples.read", "contracts.read", "laboratory.complaints.manage", "laboratory.complaints.read", "laboratory.feedback.create"]),
]


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Schema changes are applied explicitly by Alembic before the API starts.
    async with SessionLocal() as session:
        for key, name, permissions in DEFAULT_ROLES:
            role = await session.scalar(select(Role).where(Role.key == key))
            if role is None:
                session.add(Role(key=key, name=name, permissions=permissions))
            elif key != "admin":
                role.permissions = permissions
        await session.commit()
    yield
    await engine.dispose()


app = FastAPI(title=settings.app_name, version=__version__, lifespan=lifespan)

from app.api.identity import router as identity_router
from app.api.core import router as core_router
from app.api.quality import router as quality_router
from app.api.quality_management import router as quality_management_router
from app.api.quality_objectives import router as quality_objectives_router
from app.api.laboratory_risk import router as laboratory_risk_router
from app.api.management_review_actions import router as management_review_actions_router
from app.api.method_validations import router as method_validations_router
from app.api.measurement_uncertainty import router as measurement_uncertainty_router
from app.api.audit_finding_links import router as audit_finding_links_router
from app.api.environmental_conditions import router as environmental_conditions_router
from app.api.document_read_assignments import router as document_read_assignments_router
from app.api.method_change_impacts import router as method_change_impacts_router
app.include_router(identity_router)
app.include_router(report_settings_router)
app.include_router(laboratory_feedback_router)
app.include_router(core_router)
app.include_router(quality_router)
app.include_router(quality_management_router)
app.include_router(quality_objectives_router)
app.include_router(laboratory_risk_router)
app.include_router(management_review_actions_router)
app.include_router(method_validations_router)
app.include_router(measurement_uncertainty_router)
app.include_router(audit_finding_links_router)
app.include_router(environmental_conditions_router)
app.include_router(document_read_assignments_router)
app.include_router(method_change_impacts_router)
app.include_router(personnel_router)
app.include_router(equipment_router)
app.include_router(semiconductor_router)
app.include_router(semiconductor_quality_router)
app.include_router(optocoupler_router)
app.include_router(laboratory_governance_router)
app.include_router(laboratory_confidentiality_router)
app.include_router(laboratory_scope_router)
app.include_router(laboratory_complaints_router)
app.include_router(laboratory_opto_tests_router)
app.include_router(laboratory_opto_summary_router)
app.include_router(laboratory_opto_reports_router)
app.include_router(laboratory_opto_corrections_router)
app.include_router(laboratory_opto_imports_router)
app.include_router(laboratory_reliability_router)
app.include_router(laboratory_external_providers_router)
app.include_router(laboratory_external_assessments_router)
app.include_router(laboratory_proficiency_testing_router)
app.include_router(external_test_results_router)


@app.get("/health/live", tags=["health"])
async def liveness() -> dict[str, str]:
    return {"status": "alive"}


@app.get("/health/ready", tags=["health"])
async def readiness() -> dict[str, str]:
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Database unavailable") from exc
    return {"status": "ready"}
