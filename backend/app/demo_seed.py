"""Create clearly synthetic master data in an isolated demonstration database only."""

import asyncio
import os
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.engine import make_url

from app.db import SessionLocal, engine
from app.models.core import Contract, Customer, TestTemplate
from app.models.identity import AuditLog, Role, User


DEMO_CUSTOMER_CODE = "DEMO-OPTO-001"
DEMO_CONTRACT_CODE = "DEMO-CONTRACT-001"
DEMO_TEMPLATE_CODE = "DEMO-CTR-FINAL-001"


async def seed_demo_data() -> None:
    if os.getenv("LIMS_DEMO_MODE") != "1":
        raise SystemExit(
            "Refusing demo seed: LIMS_DEMO_MODE=1 is required. "
            "Use the isolated .env.demo / lims-demo Compose project."
        )

    database_name = make_url(os.getenv("DATABASE_URL", "")).database
    if database_name != "lims_demo":
        raise SystemExit(
            "Refusing demo seed: DATABASE_URL must target the isolated lims_demo database."
        )

    async with SessionLocal() as session:
        admin = await session.scalar(
            select(User).where(User.is_active.is_(True), User.roles.any(Role.key == "admin")).order_by(User.id).limit(1)
        )
        if admin is None:
            raise SystemExit("Create the demo administrator first with app.bootstrap_admin.")

        customer = await session.scalar(
            select(Customer).where(Customer.customer_code == DEMO_CUSTOMER_CODE)
        )
        if customer is None:
            customer = Customer(
                customer_code=DEMO_CUSTOMER_CODE,
                name="【演示】虚构光耦客户（非真实客户）",
                contact_name="演示联系人",
                email=None,
                phone=None,
                address="演示地址，不对应真实地点",
            )
            session.add(customer)
            await session.flush()
            session.add(
                AuditLog(
                    actor_user_id=admin.id,
                    action="demo.customer.seed",
                    entity_type="customer",
                    entity_id=str(customer.id),
                    details={"demo_only": True, "seed": "app.demo_seed"},
                    created_at=datetime.now(timezone.utc),
                )
            )

        contract = await session.scalar(
            select(Contract).where(Contract.contract_code == DEMO_CONTRACT_CODE)
        )
        if contract is None:
            contract = Contract(
                contract_code=DEMO_CONTRACT_CODE,
                customer_id=customer.id,
                scope="【演示】光电耦合器终检流程演示；不构成真实委托或合同。",
                method_requirements={"demo_only": True, "acceptance_limits": "not_provided"},
                created_by=admin.id,
            )
            session.add(contract)
            await session.flush()
            session.add(
                AuditLog(
                    actor_user_id=admin.id,
                    action="demo.contract.seed",
                    entity_type="contract",
                    entity_id=str(contract.id),
                    details={"demo_only": True, "review_status": "pending"},
                    created_at=datetime.now(timezone.utc),
                )
            )

        template = await session.scalar(
            select(TestTemplate).where(TestTemplate.template_code == DEMO_TEMPLATE_CODE)
        )
        if template is None:
            template = TestTemplate(
                template_code=DEMO_TEMPLATE_CODE,
                name="【演示】光耦终检模板（无真实限值）",
                test_type="final",
                parameters={"demo_only": True, "description": "演示字段；未配置测量限值"},
                acceptance_criteria={"demo_only": True, "limits_configured": False},
                is_active=False,
                created_by=admin.id,
            )
            session.add(template)
            await session.flush()
            session.add(
                AuditLog(
                    actor_user_id=admin.id,
                    action="demo.test_template.seed",
                    entity_type="test_template",
                    entity_id=str(template.id),
                    details={"demo_only": True, "acceptance_limits": "not_provided"},
                    created_at=datetime.now(timezone.utc),
                )
            )

        await session.commit()

    await engine.dispose()
    print("DEMO ONLY: synthetic customer, pending contract and inactive no-limit template are available.")
    print("No sample, measurement, result, report, calibration or validation evidence was created.")


if __name__ == "__main__":
    asyncio.run(seed_demo_data())
