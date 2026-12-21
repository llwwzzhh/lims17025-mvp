"""Read-only aggregation for customer-submitted optocoupler samples."""
from collections import defaultdict
from statistics import fmean, median, stdev
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import require_permission
from app.db import get_db
from app.models.core import Sample
from app.models.identity import User
from app.models.optocoupler import LaboratoryOptocouplerTestRecord

router = APIRouter(
    prefix="/api/laboratory/optocoupler-tests",
    tags=["independent laboratory optocoupler testing"],
)


def build_sample_test_summary(records: list[LaboratoryOptocouplerTestRecord]) -> dict[str, Any]:
    """Aggregate immutable original observations without changing their individual verdicts."""
    groups: dict[str, list[LaboratoryOptocouplerTestRecord]] = defaultdict(list)
    for record in records:
        groups[record.parameter_code].append(record)

    parameters = []
    for code, items in sorted(groups.items()):
        values = [item.measured_value for item in items]
        units = {item.unit for item in items}
        boundaries = {(item.lower_limit, item.upper_limit) for item in items}
        parameters.append({
            "parameter_code": code,
            "unit": items[0].unit if len(units) == 1 else "mixed",
            "record_count": len(items),
            "unit_count": len({item.unit_identifier for item in items}),
            "pass_count": sum(item.verdict == "pass" for item in items),
            "fail_count": sum(item.verdict == "fail" for item in items),
            "mean": fmean(values),
            "minimum": min(values),
            "maximum": max(values),
            "limits_consistent": len(boundaries) == 1,
            "lower_limit": items[0].lower_limit if len(boundaries) == 1 else None,
            "upper_limit": items[0].upper_limit if len(boundaries) == 1 else None,
        })

    return {
        "record_count": len(records),
        "unit_count": len({item.unit_identifier for item in records}),
        "pass_count": sum(item.verdict == "pass" for item in records),
        "fail_count": sum(item.verdict == "fail" for item in records),
        "parameters": parameters,
    }


def build_optocoupler_trends(records: list[LaboratoryOptocouplerTestRecord]) -> dict[str, Any]:
    """Build comparable time-series cohorts without mixing methods, units or spec revisions."""
    groups: dict[tuple[str, str, str, str], list[LaboratoryOptocouplerTestRecord]] = defaultdict(list)
    for record in records:
        key = (record.parameter_code, record.unit, record.specification_revision, record.method_version)
        groups[key].append(record)

    cohorts = []
    for (parameter_code, unit, specification_revision, method_version), items in sorted(groups.items()):
        ordered = sorted(items, key=lambda item: (item.measured_at, item.id))
        values = [float(item.measured_value) for item in ordered]
        cohorts.append({
            "parameter_code": parameter_code,
            "unit": unit,
            "specification_revision": specification_revision,
            "method_version": method_version,
            "record_count": len(ordered),
            "minimum": min(values),
            "maximum": max(values),
            "mean": fmean(values),
            "median": median(values),
            "standard_deviation": stdev(values) if len(values) >= 2 else None,
            "standard_deviation_status": "available" if len(values) >= 2 else "insufficient_sample",
            "trend_points": [
                {
                    "record_id": item.id,
                    "unit_identifier": item.unit_identifier,
                    "measured_at": item.measured_at.isoformat() if item.measured_at else None,
                    "measured_value": float(item.measured_value),
                    "verdict": item.verdict,
                }
                for item in ordered
            ],
        })

    return {"record_count": len(records), "cohort_count": len(cohorts), "cohorts": cohorts}


def build_optocoupler_batch_comparison(
    rows: list[tuple[LaboratoryOptocouplerTestRecord, Sample]],
) -> dict[str, Any]:
    """Compare lots only inside identical parameter/unit/specification/method cohorts."""
    groups: dict[tuple[str, str, str, str, str], list[tuple[LaboratoryOptocouplerTestRecord, Sample]]] = defaultdict(list)
    for record, sample in rows:
        lot_key = sample.lot_number.strip() if sample.lot_number and sample.lot_number.strip() else f"unassigned-sample-{sample.id}"
        key = (record.parameter_code, record.unit, record.specification_revision, record.method_version, lot_key)
        groups[key].append((record, sample))

    cohorts: dict[tuple[str, str, str, str], list[dict[str, Any]]] = defaultdict(list)
    for (parameter_code, unit, specification_revision, method_version, lot_key), items in sorted(groups.items()):
        records = [item[0] for item in items]
        samples = {item[1].id: item[1] for item in items}
        values = [float(record.measured_value) for record in records]
        cohorts[(parameter_code, unit, specification_revision, method_version)].append({
            "lot_number": None if lot_key.startswith("unassigned-sample-") else lot_key,
            "sample_ids": sorted(samples),
            "sample_codes": sorted(sample.sample_code for sample in samples.values()),
            "record_count": len(records),
            "unit_count": len({record.unit_identifier for record in records}),
            "pass_count": sum(record.verdict == "pass" for record in records),
            "fail_count": sum(record.verdict == "fail" for record in records),
            "minimum": min(values),
            "maximum": max(values),
            "mean": fmean(values),
            "median": median(values),
            "standard_deviation": stdev(values) if len(values) >= 2 else None,
        })

    comparable = []
    for (parameter_code, unit, specification_revision, method_version), lots in sorted(cohorts.items()):
        comparable.append({
            "parameter_code": parameter_code,
            "unit": unit,
            "specification_revision": specification_revision,
            "method_version": method_version,
            "lots": lots,
            "lot_count": len(lots),
            "comparison_status": "comparable" if len(lots) >= 2 else "single_lot",
        })
    return {
        "record_count": sum(len(items) for items in groups.values()),
        "cohort_count": len(comparable),
        "cohorts": comparable,
    }


@router.get("/summary")
async def get_customer_sample_optocoupler_summary(
    sample_id: Annotated[int, Query(gt=0)],
    _: Annotated[User, Depends(require_permission("laboratory.opto_tests.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> dict[str, Any]:
    sample = await db.get(Sample, sample_id)
    if sample is None:
        raise HTTPException(404, "Customer laboratory sample not found")

    records = list((await db.scalars(
        select(LaboratoryOptocouplerTestRecord)
        .where(LaboratoryOptocouplerTestRecord.sample_id == sample_id)
        .order_by(
            LaboratoryOptocouplerTestRecord.parameter_code,
            LaboratoryOptocouplerTestRecord.unit_identifier,
            LaboratoryOptocouplerTestRecord.measured_at,
            LaboratoryOptocouplerTestRecord.id,
        )
    )).all())
    return {
        "sample_id": sample.id,
        "sample_code": sample.sample_code,
        "model": sample.model,
        **build_sample_test_summary(records),
    }


@router.get("/trends")
async def get_customer_sample_optocoupler_trends(
    _: Annotated[User, Depends(require_permission("laboratory.opto_tests.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    sample_id: Annotated[int | None, Query(gt=0)] = None,
    product_id: Annotated[int | None, Query(gt=0)] = None,
    parameter_code: Annotated[str | None, Query(min_length=1, max_length=60)] = None,
    specification_revision: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
    method_version: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 2000,
) -> dict[str, Any]:
    if sample_id is None and product_id is None:
        raise HTTPException(400, "Provide sample_id or product_id to scope trend analysis")
    if sample_id is not None and await db.get(Sample, sample_id) is None:
        raise HTTPException(404, "Customer laboratory sample not found")

    statement = select(LaboratoryOptocouplerTestRecord)
    if sample_id is not None:
        statement = statement.where(LaboratoryOptocouplerTestRecord.sample_id == sample_id)
    if product_id is not None:
        statement = statement.where(LaboratoryOptocouplerTestRecord.product_id == product_id)
    if parameter_code is not None:
        statement = statement.where(LaboratoryOptocouplerTestRecord.parameter_code == parameter_code)
    if specification_revision is not None:
        statement = statement.where(LaboratoryOptocouplerTestRecord.specification_revision == specification_revision)
    if method_version is not None:
        statement = statement.where(LaboratoryOptocouplerTestRecord.method_version == method_version)
    records = list((await db.scalars(
        statement.order_by(
            LaboratoryOptocouplerTestRecord.measured_at,
            LaboratoryOptocouplerTestRecord.id,
        ).limit(limit)
    )).all())
    return {
        "sample_id": sample_id,
        "product_id": product_id,
        "filters": {
            "parameter_code": parameter_code,
            "specification_revision": specification_revision,
            "method_version": method_version,
            "limit": limit,
        },
        **build_optocoupler_trends(records),
    }


@router.get("/batch-comparison")
async def get_customer_sample_optocoupler_batch_comparison(
    _: Annotated[User, Depends(require_permission("laboratory.opto_tests.read"))],
    db: Annotated[AsyncSession, Depends(get_db)],
    product_id: Annotated[int, Query(gt=0)],
    parameter_code: Annotated[str | None, Query(min_length=1, max_length=60)] = None,
    specification_revision: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
    method_version: Annotated[str | None, Query(min_length=1, max_length=40)] = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 3000,
) -> dict[str, Any]:
    statement = (
        select(LaboratoryOptocouplerTestRecord, Sample)
        .join(Sample, Sample.id == LaboratoryOptocouplerTestRecord.sample_id)
        .where(LaboratoryOptocouplerTestRecord.product_id == product_id)
    )
    if parameter_code is not None:
        statement = statement.where(LaboratoryOptocouplerTestRecord.parameter_code == parameter_code)
    if specification_revision is not None:
        statement = statement.where(LaboratoryOptocouplerTestRecord.specification_revision == specification_revision)
    if method_version is not None:
        statement = statement.where(LaboratoryOptocouplerTestRecord.method_version == method_version)
    rows = list((await db.execute(
        statement.order_by(
            LaboratoryOptocouplerTestRecord.measured_at,
            LaboratoryOptocouplerTestRecord.id,
        ).limit(limit)
    )).all())
    return {
        "product_id": product_id,
        "filters": {
            "parameter_code": parameter_code,
            "specification_revision": specification_revision,
            "method_version": method_version,
            "limit": limit,
        },
        **build_optocoupler_batch_comparison(rows),
    }
