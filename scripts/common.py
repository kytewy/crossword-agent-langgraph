"""Shared scaffolding for the eval scripts.

Importing this module has two side effects the scripts rely on, so it must be
imported before anything from `agent`:

- `src/` goes on `sys.path`, making `agent.*` importable from a bare
  `python scripts/<name>.py` run.
- `.env` is loaded. `langgraph dev` and pytest do this themselves, but nothing
  does it for a bare script run -- and it must happen before anything reads
  OPENAI_API_KEY.
"""

from __future__ import annotations

import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Dict

from dotenv import load_dotenv

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
load_dotenv(REPO_ROOT / ".env")

# Windows consoles/pipes default to cp1252, which cannot print the reports'
# arrows and check marks; the files were always UTF-8, only printing crashed.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001 - printing must never sink a sweep
    pass


def usage_totals(usage_cb) -> Dict[str, Dict[str, int]]:
    """Extract per-model token totals from a usage-metadata callback."""
    return {
        model: {
            "input_tokens": u.get("input_tokens", 0),
            "output_tokens": u.get("output_tokens", 0),
            "total_tokens": u.get("total_tokens", 0),
        }
        for model, u in (usage_cb.usage_metadata or {}).items()
    }


def make_run_dir(base: Path, suffix: str = "") -> Path:
    """Create and return a UTC-timestamped output directory under `base`."""
    out = base / (datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + suffix)
    out.mkdir(parents=True, exist_ok=True)
    return out
