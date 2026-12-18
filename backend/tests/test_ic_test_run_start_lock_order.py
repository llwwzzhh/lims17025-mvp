"""Regression coverage for serialized IC test-run start and lot hold transitions."""

from pathlib import Path


def test_start_test_run_locks_run_then_parent_lot_before_mutation():
    source = Path(__file__).resolve().parents[1] / "app" / "api" / "semiconductor.py"
    content = source.read_text(encoding="utf-8")
    start = content.index("async def start_test_run(")
    end = content.index("\n\n@router.", start)
    route = content[start:end]

    run_lock = route.index("select(ICTestRun).where(ICTestRun.id == run_id).with_for_update()")
    lot_lock = route.index("select(ICLot).where(ICLot.id == item.lot_id).with_for_update()")
    status_write = route.index('item.status = "in_progress"')
    lot_status_write = route.index('lot.status = "in_testing"')

    assert run_lock < lot_lock < status_write < lot_status_write
    assert "db.get(ICLot, item.lot_id)" not in route
    assert 'lot.status not in {"received", "in_testing", "tested"}' in route


def test_result_and_completion_reject_released_or_scrapped_lots():
    source = Path(__file__).resolve().parents[1] / "app" / "api" / "semiconductor.py"
    content = source.read_text(encoding="utf-8")

    result_start = content.index("async def add_test_result(")
    result_end = content.index("\n\n@router.", result_start)
    result_route = content[result_start:result_end]
    assert 'run_lot.status not in {"received", "in_testing", "tested"}' in result_route
    assert result_route.index("with_for_update()") < result_route.index("run_lot.status not in")

    complete_start = content.index("async def complete_test_run(")
    complete_end = content.index("\n\n@router.", complete_start)
    complete_route = content[complete_start:complete_end]
    assert 'lot.status not in {"received", "in_testing", "tested"}' in complete_route
    assert complete_route.index("with_for_update()") < complete_route.index("lot.status not in")
    assert complete_route.index("lot.status not in") < complete_route.index('lot.status = "tested"')
