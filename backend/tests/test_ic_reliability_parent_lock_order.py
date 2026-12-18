"""Regression coverage for IC reliability parent-lot lock ordering."""

from pathlib import Path


def test_reliability_study_transitions_lock_lot_before_study():
    source = Path(__file__).resolve().parents[1] / "app" / "api" / "semiconductor_quality.py"
    content = source.read_text(encoding="utf-8")

    for function_name, expected_status in (
        ("start_reliability_study", 'item.status != "planned"'),
        ("add_reliability_observation", 'study.status != "in_progress"'),
    ):
        start = content.index(f"async def {function_name}(")
        end = content.index("\n\n@router.", start)
        route = content[start:end]
        lot_lock = route.index("select(ICLot).where(ICLot.id == study_snapshot.lot_id).with_for_update()")
        study_lock = route.index("_locked_reliability_study_for_lot_query(lot_id=lot.id, study_id=study_id)")
        status_check = route.index(expected_status)
        assert lot_lock < study_lock < status_check


def test_reliability_study_lock_is_scoped_to_locked_parent_lot():
    source = Path(__file__).resolve().parents[1] / "app" / "api" / "semiconductor_quality.py"
    content = source.read_text(encoding="utf-8")
    start = content.index("def _locked_reliability_study_for_lot_query(")
    end = content.index("\n\n", start)
    helper = content[start:end]
    assert "ICReliabilityStudy.id == study_id" in helper
    assert "ICReliabilityStudy.lot_id == lot_id" in helper
    assert ".with_for_update()" in helper


def test_reliability_study_completion_locks_parent_lot_before_child():
    source = Path(__file__).resolve().parents[1] / "app" / "api" / "semiconductor_quality.py"
    content = source.read_text(encoding="utf-8")
    start = content.index("async def complete_reliability_study(")
    end = content.index("\n\n@router.", start)
    route = content[start:end]
    lot_lock = route.index("select(ICLot).where(ICLot.id == study_snapshot.lot_id).with_for_update()")
    study_lock = route.index("_locked_reliability_study_for_lot_query(lot_id=lot.id, study_id=study_id)")
    completion_write = route.index('item.status, item.completed_at = "completed"')
    assert lot_lock < study_lock < completion_write
