#!/usr/bin/env python3
"""Invoke the authenticated CAPA reminder sweep from cron or Windows Task Scheduler.

Required environment:
  LIMS_BASE_URL       e.g. https://lims.example.internal
  LIMS_ACCESS_TOKEN   service account token with nonconformities.manage
"""
import json
import os
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def main() -> int:
    base_url = os.environ.get("LIMS_BASE_URL", "").strip().rstrip("/")
    token = os.environ.get("LIMS_ACCESS_TOKEN", "").strip()
    if not base_url.startswith("https://"):
        print("LIMS_BASE_URL must be an HTTPS URL", file=sys.stderr)
        return 2
    if not token:
        print("LIMS_ACCESS_TOKEN is required", file=sys.stderr)
        return 2
    request = Request(
        base_url + "/api/capa-reminders/sweep",
        data=b"{}",
        headers={
            "Authorization": "Bearer " + token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=30) as response:
            result = json.loads(response.read().decode("utf-8"))
            print(json.dumps(result, ensure_ascii=False))
            return 0
    except HTTPError as exc:
        print(f"CAPA reminder sweep failed: HTTP {exc.code}", file=sys.stderr)
        return 1
    except (URLError, TimeoutError, ValueError) as exc:
        print(f"CAPA reminder sweep failed: {type(exc).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
