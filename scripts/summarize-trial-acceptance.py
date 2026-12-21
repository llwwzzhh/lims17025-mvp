#!/usr/bin/env python3
"""Convert pytest JUnit XML into a machine-readable trial acceptance summary."""
from __future__ import annotations
import json
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

if len(sys.argv) != 3:
    raise SystemExit("usage: summarize-trial-acceptance.py JUNIT_XML SUMMARY_JSON")
source, destination = map(Path, sys.argv[1:])
root = ET.parse(source).getroot()
suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))
counts = {key: sum(int(suite.attrib.get(key, 0)) for suite in suites) for key in ("tests", "failures", "errors", "skipped")}
result = {
    "evidence_type": "SYNTHETIC_TRIAL_ACCEPTANCE_NOT_REAL_LAB_VALIDATION",
    "generated_at_utc": datetime.now(timezone.utc).isoformat(),
    **counts,
    "passed": counts["tests"] - counts["failures"] - counts["errors"] - counts["skipped"],
    "result": "PASS" if counts["tests"] > 0 and counts["failures"] == 0 and counts["errors"] == 0 and counts["skipped"] == 0 else "FAIL",
    "source": source.name,
}
destination.parent.mkdir(parents=True, exist_ok=True)
destination.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(json.dumps(result, ensure_ascii=False, indent=2))
if result["result"] != "PASS":
    raise SystemExit(1)
