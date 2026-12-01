"""Read-only aggregation for customer-submitted optocoupler samples."""
from collections import defaultdict
from statistics import fmean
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
