#!/usr/bin/env python3
"""Synthetic, CI-only API/list-query latency and concurrency baseline."""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import os
import statistics
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import httpx
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.core.config import settings
from app.core.security import create_access_token, hash_password
from app.db import SessionLocal, engine
from app.main import app
from app.models.core import Contract, Customer, Equipment, Sample, TestTask, TestTemplate
from app.models.identity import Role, User


ENDPOINTS = {
    "customers": "/api/customers",
    "contracts": "/api/contracts",
    "samples": "/api/samples",
    "equipment": "/api/equipment",
    "test_templates": "/api/test-templates",
    "tasks": "/api/tasks",
}
PERMISSIONS = [
    "contracts.read", "samples.read", "equipment.read", "templates.read", "tasks.read",
]


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(len(ordered) * fraction) - 1)], 2)


async def seed_synthetic_data(row_count: int) -> tuple[str, dict[str, int]]:
    prefix = "PERF-" + uuid.uuid4().hex[:12].upper()
    async with SessionLocal() as session:
        role = Role(key=f"perf-reader-{uuid.uuid4().hex[:10]}", name="CI Performance Reader", permissions=PERMISSIONS)
        user = User(
            username=f"perf-{uuid.uuid4().hex[:12]}",
            full_name="CI Synthetic Performance User",
            password_hash=hash_password(uuid.uuid4().hex + uuid.uuid4().hex),
            is_active=True,
            roles=[role],
        )
        session.add(user)
        await session.flush()

        customers = [
            Customer(customer_code=f"{prefix}-C-{i:05d}", name=f"【性能测试合成】客户 {i:05d}")
            for i in range(row_count)
        ]
        session.add_all(customers)
        await session.flush()

        contracts = [
            Contract(
                contract_code=f"{prefix}-K-{i:05d}",
                customer_id=customers[i].id,
                scope="CI synthetic performance fixture; not a real contract.",
                review_status="accepted",
                review_checklist={"synthetic_fixture": True},
                reviewed_by=user.id,
                reviewed_at=datetime.now(timezone.utc),
                created_by=user.id,
            )
            for i in range(row_count)
        ]
        session.add_all(contracts)
        await session.flush()

        samples = [
            Sample(
                sample_code=f"{prefix}-S-{i:05d}",
                customer_id=customers[i].id,
                contract_id=contracts[i].id,
                model="DEMO-OPTO-PERF",
                quantity=1,
                receipt_status="pending",
                status="received",
                received_at=datetime.now(timezone.utc),
                created_by=user.id,
            )
            for i in range(row_count)
        ]
        equipment = [
            Equipment(
                equipment_code=f"{prefix}-E-{i:05d}",
                name=f"【性能测试合成】设备 {i:05d}",
                status="out_of_service",
                created_by=user.id,
            )
            for i in range(row_count)
        ]
        template = TestTemplate(
            template_code=f"{prefix}-T-00001",
            name="【性能测试合成】光耦终检模板",
            test_type="final",
            parameters={"synthetic_fixture": True},
            acceptance_criteria={"synthetic_fixture": True},
            is_active=True,
            created_by=user.id,
        )
        session.add_all(samples + equipment + [template])
        await session.flush()
        tasks = [
            TestTask(
                task_code=f"{prefix}-TASK-{i:05d}",
                sample_id=samples[i].id,
                template_id=template.id,
                status="planned",
                created_by=user.id,
            )
            for i in range(row_count)
        ]
        session.add_all(tasks)
        await session.commit()
        return create_access_token(user.id), {
            "customers": len(customers), "contracts": len(contracts), "samples": len(samples),
            "equipment": len(equipment), "test_templates": 1, "tasks": len(tasks),
        }


async def benchmark(row_count: int, requests: int, concurrency: int, output: Path) -> dict:
    if os.getenv("LIMS_PERF_ALLOW_DB_WRITE") != "1":
        raise SystemExit("Refusing synthetic DB writes: set LIMS_PERF_ALLOW_DB_WRITE=1 only in a disposable CI database.")
    database_url = make_url(settings.database_url)
    if database_url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise SystemExit("Refusing performance seed: database host must be loopback.")
    if database_url.database not in {"lims", "lims_perf"}:
        raise SystemExit("Refusing performance seed: database name must be the disposable CI database 'lims' or 'lims_perf'.")

    started_at = datetime.now(timezone.utc).isoformat()
    async with SessionLocal() as session:
        postgres_version = str((await session.execute(text("SELECT version()"))).scalar_one())
    token, row_counts = await seed_synthetic_data(row_count)
    headers = {"Authorization": f"Bearer {token}"}
    transport = httpx.ASGITransport(app=app)
    results: dict[str, dict] = {}

    async with httpx.AsyncClient(transport=transport, base_url="http://lims-performance.local", headers=headers, timeout=15.0) as client:
        for name, path in ENDPOINTS.items():
            warmup = await client.get(path)
            if warmup.status_code != 200:
                raise RuntimeError(f"{name} warmup failed: HTTP {warmup.status_code}: {warmup.text[:300]}")
            latencies: list[float] = []
            failures: list[str] = []
            semaphore = asyncio.Semaphore(concurrency)

            async def one_request() -> None:
                async with semaphore:
                    start = time.perf_counter()
                    response = await client.get(path)
                    elapsed = (time.perf_counter() - start) * 1000
                    if response.status_code != 200:
                        failures.append(f"HTTP {response.status_code}")
                        return
                    payload = response.json()
                    if not isinstance(payload, list):
                        failures.append("response was not a list")
                        return
                    latencies.append(elapsed)

            await asyncio.gather(*(one_request() for _ in range(requests)))
            if failures or len(latencies) != requests:
                raise RuntimeError(f"{name} benchmark failed: {failures[:5]}")
            results[name] = {
                "path": path,
                "rows_returned": len(warmup.json()),
                "requests": len(latencies),
                "concurrency": concurrency,
                "p50_ms": percentile(latencies, 0.50),
                "p95_ms": percentile(latencies, 0.95),
                "p99_ms": percentile(latencies, 0.99),
                "mean_ms": round(statistics.mean(latencies), 2),
                "max_ms": round(max(latencies), 2),
            }

    report = {
        "started_at_utc": started_at,
        "database": database_url.database,
        "postgres_version": postgres_version,
        "synthetic_rows": row_count,
        "seed_counts": row_counts,
        "requests_per_endpoint": requests,
        "concurrency_per_endpoint": concurrency,
        "total_measured_requests": requests * len(ENDPOINTS),
        "results": results,
        "interpretation": "CI runner baseline only. Do not extrapolate directly to a production host; repeat on the target host with representative data, storage and network.",
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark critical LIMS list APIs using synthetic CI-only data.")
    parser.add_argument("--rows", type=int, default=200)
    parser.add_argument("--requests", type=int, default=40)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--output", type=Path, default=Path("../artifacts/performance-baseline.json"))
    args = parser.parse_args()
    if args.rows < 10 or args.requests < 10 or args.concurrency < 1 or args.concurrency > args.requests:
        parser.error("Use rows >= 10, requests >= 10, and 1 <= concurrency <= requests.")
    async def run() -> int:
        try:
            await benchmark(args.rows, args.requests, args.concurrency, args.output)
            return 0
        finally:
            await engine.dispose()
    return asyncio.run(run())


if __name__ == "__main__":
    raise SystemExit(main())
