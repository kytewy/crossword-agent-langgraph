"""Render failure-mode breakdowns for the report and the analyst.

The classification itself is deterministic domain logic and lives in
`agent.domain.failures`; this module owns the presentation -- labels, markdown
tables, cross-tabs, and the example spread the analyst prompt reads.
"""

from __future__ import annotations

import collections
from typing import Any, Dict, Iterable, List

from agent.domain.failures import (
    CATEGORIES,
    CROSSING_CONFLICT,
    MISSING,
    UNDETECTABLE,
    WRONG_LENGTH,
)

LABELS = {
    WRONG_LENGTH: "Wrong length",
    CROSSING_CONFLICT: "Length OK, conflicts at a crossing",
    UNDETECTABLE: "Undetectable (plausible, fits, still wrong)",
    MISSING: "Missing / empty",
}


def summarize(rows: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Count rows per category, with shares."""
    rows = list(rows)
    counts = collections.Counter(r["category"] for r in rows)
    total = len(rows) or 1
    return {
        category: {
            "label": LABELS[category],
            "count": counts[category],
            "share": counts[category] / total,
        }
        for category in CATEGORIES
    }


def render_table(rows: Iterable[Dict[str, Any]]) -> str:
    """Render the failure-mode breakdown as a markdown table."""
    rows = list(rows)
    summary = summarize(rows)
    lines = ["| Failure mode | Count | Share |", "|---|---:|---:|"]
    for category in CATEGORIES:
        item = summary[category]
        lines.append(f"| {item['label']} | {item['count']} | {item['share']:.1%} |")
    lines.append("")
    lines.append(f"total wrong: {len(rows)}")
    return "\n".join(lines)


def cross_tab(rows: Iterable[Dict[str, Any]], dimension: str = "difficulty") -> str:
    """Render category counts broken down by a slice dimension."""
    rows = list(rows)
    counts = collections.Counter((r[dimension], r["category"]) for r in rows)
    names = sorted({r[dimension] for r in rows})
    header = f"| {dimension} | " + " | ".join(LABELS[c] for c in CATEGORIES) + " |"
    lines = [header, "|---|" + "---:|" * len(CATEGORIES)]
    for name in names:
        cells = " | ".join(str(counts[(name, c)]) for c in CATEGORIES)
        lines.append(f"| {name} | {cells} |")
    return "\n".join(lines)


def sample_failures(rows: Iterable[Dict[str, Any]], per_category: int = 6) -> List[Dict[str, Any]]:
    """Take a spread of examples across categories for the analyst prompt."""
    rows = list(rows)
    picked: List[Dict[str, Any]] = []
    for category in CATEGORIES:
        picked += [r for r in rows if r["category"] == category][:per_category]
    return picked
