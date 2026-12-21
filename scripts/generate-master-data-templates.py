#!/usr/bin/env python3
"""Generate blank Excel master-data migration templates from the backend module."""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1] / "backend"
sys.path.insert(0, str(BACKEND_ROOT))

from app.master_data_templates import main


if __name__ == "__main__":
    raise SystemExit(main())
