"""Classify wrong answers into failure modes.

Deterministic on purpose. The categories are exact predicates over the grid, so
computing them in code makes the table trustworthy; the LLM analyst reads these
counts rather than producing them.

Every wrong entry gets exactly one category, so the shares always sum to 100%.
"""

from __future__ import annotations

import collections
from typing import Any, Dict, Iterable, List, Mapping

from agent.domain.puzzle import Puzzle
from agent.domain.validate import cells_for, conflicted_cells

MISSING = "missing"
WRONG_LENGTH = "wrong_length"
CROSSING_CONFLICT = "crossing_conflict"
UNDETECTABLE = "undetectable"

# Display order for tables. Classification precedence is a different order --
# the guard chain in _category (missing, then wrong_length, then
# crossing_conflict, then undetectable) assigns each wrong entry exactly one
# category, most mechanical first.
CATEGORIES = (WRONG_LENGTH, CROSSING_CONFLICT, UNDETECTABLE, MISSING)

LABELS = {
    WRONG_LENGTH: "Wrong length",
    CROSSING_CONFLICT: "Length OK, conflicts at a crossing",
    UNDETECTABLE: "Undetectable (plausible, fits, still wrong)",
    MISSING: "Missing / empty",
}


def _placeable(puzzle: Puzzle, per_entry: Mapping[str, Any]) -> Dict[str, str]:
    """Map entries to their predictions, keeping only answers that fit their slot."""
    placeable: Dict[str, str] = {}
    for entry in puzzle.entries:
        predicted = (per_entry.get(entry.key) or {}).get("predicted", "")
        if len(predicted) == entry.length:
            placeable[entry.key] = predicted
    return placeable


def _category(entry, predicted: str, conflicted) -> str:
    """Assign exactly one failure category, most mechanical first."""
    if not predicted:
        return MISSING
    if len(predicted) != entry.length:
        return WRONG_LENGTH
    if any(cell in conflicted for cell in cells_for(entry)):
        return CROSSING_CONFLICT
    return UNDETECTABLE


def classify_failures(puzzle: Puzzle, per_entry: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Return one classified record per wrong entry in a scored puzzle."""
    conflicted = conflicted_cells(puzzle.entries, _placeable(puzzle, per_entry))

    rows: List[Dict[str, Any]] = []
    for entry in puzzle.entries:
        info = per_entry.get(entry.key)
        if not info or info.get("correct"):
            continue
        predicted = info.get("predicted", "")
        category = _category(entry, predicted, conflicted)

        rows.append(
            {
                "puzzle": puzzle.id,
                "key": entry.key,
                "category": category,
                "clue": entry.clue,
                "expected": entry.answer,
                "predicted": predicted,
                "exp_len": entry.length,
                "pred_len": len(predicted),
                "difficulty": puzzle.difficulty,
                "theme": puzzle.theme,
            }
        )
    return rows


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
