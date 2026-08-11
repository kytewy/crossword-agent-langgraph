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
    LOST_AT_PICK,
    MISSING,
    NEVER_GENERATED,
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


def render_missed_picks(rows: Iterable[Dict[str, Any]], limit: int = 12) -> str:
    """List the slots where the correct answer was in hand and lost anyway.

    Empty when the run recorded no such case (or predates truth tracking).
    """
    picks = [r for r in rows if r.get("truth_seen") == LOST_AT_PICK]
    if not picks:
        return ""
    lines = ["in hand but lost, slot by slot:"]
    for r in picks[:limit]:
        # Backticks keep `easy__animals__000` verbatim -- bare double
        # underscores get eaten as bold markers by markdown formatters.
        lines.append(
            f"- `{r['puzzle']} {r['key']}`: expected {r['expected']}, "
            f"kept {r['predicted'] or '(blank)'}"
        )
    if len(picks) > limit:
        lines.append(f"- ... and {len(picks) - limit} more")
    return "\n".join(lines)


def _lexicon_tag(row: Dict[str, Any]) -> str:
    """Tag a failure row by its truth's lexicon membership, when known."""
    if "expected_in_lexicon" not in row:
        return ""
    return " [lexicon]" if row["expected_in_lexicon"] else " [not in lexicon]"


def render_never_generated(rows: Iterable[Dict[str, Any]], limit: int = 12) -> str:
    """List the slots whose correct answer never appeared among the candidates.

    The lexicon tag says which are reachable by pattern offers ([lexicon]) and
    which only the model can produce ([not in lexicon]).
    """
    missed = [r for r in rows if r.get("truth_seen") == NEVER_GENERATED]
    if not missed:
        return ""
    lines = ["never generated, slot by slot:"]
    for r in missed[:limit]:
        lines.append(
            f"- `{r['puzzle']} {r['key']}`: expected {r['expected']}, "
            f"got {r['predicted'] or '(blank)'}{_lexicon_tag(r)}"
        )
    if len(missed) > limit:
        lines.append(f"- ... and {len(missed) - limit} more")
    return "\n".join(lines)


def sample_failures(rows: Iterable[Dict[str, Any]], per_category: int = 6) -> List[Dict[str, Any]]:
    """Take a spread of examples across categories for the analyst prompt."""
    rows = list(rows)
    picked: List[Dict[str, Any]] = []
    for category in CATEGORIES:
        picked += [r for r in rows if r["category"] == category][:per_category]
    return picked
