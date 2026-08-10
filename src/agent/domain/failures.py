"""Classify wrong answers into failure modes.

Deterministic on purpose. The categories are exact predicates over the grid, so
computing them in code makes the counts trustworthy; both the grade node's
`repair_summary` and the eval report count from this one classifier. Rendering
(labels, tables, analyst samples) lives in `agent.evals.failures`.

Every wrong entry gets exactly one category, so the shares always sum to 100%.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping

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
