"""Machine-readable trial acceptance summary PASS/FAIL behavior."""
import json
import subprocess
import sys
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "summarize-trial-acceptance.py"


def test_summary_marks_complete_business_run_as_pass(tmp_path):
    junit = tmp_path / "junit.xml"
    junit.write_text(
        '<testsuites tests="2" failures="0" errors="0" skipped="0">'
        '<testsuite tests="2" failures="0" errors="0" skipped="0"/>'
        '</testsuites>',
        encoding="utf-8",
    )
    steps = tmp_path / "business-steps.json"
    steps.write_text(
        json.dumps(
            {
                "evidence_type": "SYNTHETIC_TRIAL_ACCEPTANCE_NOT_REAL_LAB_VALIDATION",
                "overall_status": "PASS",
                "steps": [
                    {"step": "委托与收样", "status": "PASS"},
                    {"step": "检测与报告", "status": "PASS"},
                ],
            }
        ),
        encoding="utf-8",
    )
    summary = tmp_path / "summary.json"
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(junit), str(summary), str(steps), "0"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    data = json.loads(summary.read_text(encoding="utf-8"))
    assert data["result"] == "PASS"
    assert data["business_steps_status"] == "PASS"
    assert data["passed"] == 2


def test_summary_writes_fail_evidence_when_junit_is_missing_or_business_step_failed(tmp_path):
    junit = tmp_path / "missing-junit.xml"
    steps = tmp_path / "business-steps.json"
    steps.write_text(
        json.dumps(
            {
                "evidence_type": "SYNTHETIC_TRIAL_ACCEPTANCE_NOT_REAL_LAB_VALIDATION",
                "overall_status": "FAIL",
                "steps": [{"step": "报告批准", "status": "FAIL", "error": "approval denied"}],
            }
        ),
        encoding="utf-8",
    )
    summary = tmp_path / "summary.json"
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(junit), str(summary), str(steps), "1"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 1
    data = json.loads(summary.read_text(encoding="utf-8"))
    assert data["result"] == "FAIL"
    assert data["business_step_failures"] == 1
    assert data["runner_exit_code"] == 1
    assert "not produced" in data["junit_parse_error"]
