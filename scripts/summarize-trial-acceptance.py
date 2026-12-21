#!/usr/bin/env python3
"""Create PASS/FAIL acceptance evidence even when a trial run fails."""
from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path


def main() -> int:
    if len(sys.argv) not in (3, 5):
        raise SystemExit(
            "usage: summarize-trial-acceptance.py JUNIT_XML SUMMARY_JSON [BUSINESS_STEPS_JSON RUNNER_EXIT_CODE]"
        )
    source, destination = map(Path, sys.argv[1:3])
    steps_path = Path(sys.argv[3]) if len(sys.argv) == 5 else None
    runner_exit_code = int(sys.argv[4]) if len(sys.argv) == 5 else 0

    counts = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    parse_error = None
    if source.is_file():
        try:
            root = ET.parse(source).getroot()
            suites = [root] if root.tag == "testsuite" else list(root.iter("testsuite"))
            counts = {
                key: sum(int(suite.attrib.get(key, 0)) for suite in suites)
                for key in counts
            }
        except (ET.ParseError, OSError, ValueError) as exc:
            parse_error = f"{type(exc).__name__}: {exc}"
            counts["errors"] = 1
    else:
        parse_error = "JUnit XML was not produced."

    business_steps = None
    steps_status = "NOT_STARTED"
    step_failures = 0
    if steps_path is not None and steps_path.is_file():
        try:
            business_steps = json.loads(steps_path.read_text(encoding="utf-8"))
            steps_status = str(business_steps.get("overall_status", "UNKNOWN"))
            step_failures = sum(
                1 for step in business_steps.get("steps", [])
                if step.get("status") != "PASS"
            )
            if steps_status != "PASS" and step_failures == 0:
                step_failures = 1
        except (json.JSONDecodeError, OSError, AttributeError) as exc:
            steps_status = "INVALID"
            step_failures = 1
            business_steps = {"error": f"{type(exc).__name__}: {exc}"}

    passed = max(
        0,
        counts["tests"] - counts["failures"] - counts["errors"] - counts["skipped"],
    )
    passed_all = (
        counts["tests"] > 0
        and counts["failures"] == 0
        and counts["errors"] == 0
        and counts["skipped"] == 0
        and runner_exit_code == 0
        and steps_status == "PASS"
        and step_failures == 0
        and parse_error is None
    )
    result = {
        "evidence_type": "SYNTHETIC_TRIAL_ACCEPTANCE_NOT_REAL_LAB_VALIDATION",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        **counts,
        "passed": passed,
        "business_steps_status": steps_status,
        "business_step_failures": step_failures,
        "business_steps": business_steps,
        "runner_exit_code": runner_exit_code,
        "junit_parse_error": parse_error,
        "result": "PASS" if passed_all else "FAIL",
        "source": source.name,
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if passed_all else 1


if __name__ == "__main__":
    raise SystemExit(main())
