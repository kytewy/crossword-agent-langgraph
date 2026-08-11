"""Answer "was the right answer ever in hand?" for already-recorded runs.

Reads `eval_results/<run>/results.json` -- no puzzle loading, no model calls --
and classifies every wrong entry with `truth_in_trace` over the persisted
repair trace. New sweeps print the same breakdown in report.md; this script
exists so past runs can answer the question retroactively.

    uv run python scripts/missed_picks.py                          # every run on disk
    uv run python scripts/missed_picks.py eval_results/20260810T223611Z
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path
from typing import List

import common  # isort: skip -- puts src/ on sys.path; must precede `agent` imports

from agent.domain.failures import LOST_AT_PICK, TRUTH_OUTCOMES, truth_in_trace

LABELS = {
    "lost_at_pick": "in hand, lost at the pick",
    "deleted_by_filter": "deleted by the filter",
    "never_generated": "asked, never generated",
    "not_repaired": "never entered repair",
}


def _wrong_entries(rows: List[dict]):
    """Yield `(row, key, info)` for every wrong entry across all puzzles."""
    for row in rows:
        for key, info in (row.get("per_entry") or {}).items():
            if not info.get("correct"):
                yield row, key, info


def _breakdown(rows: List[dict]) -> tuple[Counter, List[str]]:
    """Count truth outcomes over the wrong entries; list the lost-at-pick ones."""
    counts: Counter = Counter()
    lost: List[str] = []
    for row, key, info in _wrong_entries(rows):
        outcome = truth_in_trace(row.get("trace") or [], key, info.get("expected", ""))
        counts[outcome] += 1
        if outcome == LOST_AT_PICK:
            lost.append(
                f"    {row['puzzle_id']} {key}: expected {info.get('expected')}, "
                f"kept {info.get('predicted') or '(blank)'}"
            )
    return counts, lost


def analyze(path: Path) -> None:
    """Print one run's truth breakdown and its lost-at-pick list."""
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("puzzles", [])
    if not any("trace" in row for row in rows):
        print(f"{path.parent.name}  (no repair trace recorded -- predates truth tracking)\n")
        return

    counts, lost = _breakdown(rows)
    print(f"{path.parent.name}  ({data.get('model', '?')}, {sum(counts.values())} wrong entries)")
    for outcome in TRUTH_OUTCOMES:
        print(f"  {LABELS[outcome]:<26}: {counts[outcome]}")
    if lost:
        print("  in hand but lost:")
        print("\n".join(lost))
    print()


def main() -> None:
    """Analyze the runs named on the command line, or every run on disk."""
    runs = [Path(a) for a in sys.argv[1:]] or sorted(
        (common.REPO_ROOT / "eval_results").iterdir()
    )
    for run in runs:
        path = run / "results.json"
        if path.exists():
            analyze(path)


if __name__ == "__main__":
    main()
