"""Classify wrong answers into failure modes.

Deterministic on purpose. The categories are exact predicates over the grid, so
computing them in code makes the counts trustworthy; both the grade node's
`repair_summary` and the eval report count from this one classifier. Rendering
(labels, tables, analyst samples) lives in `agent.evals.failures`.

Every wrong entry gets exactly one category, so the shares always sum to 100%.
"""

from __future__ import annotations

from typing import Any, Dict, List, Mapping, Sequence

from agent.domain.candidates import KEPT
from agent.domain.puzzle import Puzzle
from agent.domain.score import normalize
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

# Where the correct answer got lost, judged from the repair log. Splits every
# wrong entry into a generation failure (the truth was never among the
# candidates) or a selection failure (it was in hand and the pick went
# elsewhere) -- which decides whether to improve proposing or choosing.
LOST_AT_PICK = "lost_at_pick"
DELETED_BY_FILTER = "deleted_by_filter"
NEVER_GENERATED = "never_generated"
NOT_REPAIRED = "not_repaired"
TRUTH_OUTCOMES = (LOST_AT_PICK, DELETED_BY_FILTER, NEVER_GENERATED, NOT_REPAIRED)


def _pooled_candidates(
    trace: Sequence[Mapping[str, Any]] | None, key: str
) -> List[Mapping[str, Any]] | None:
    """Collect every pool candidate recorded for one slot; None if never pooled."""
    pooled = False
    cands: List[Mapping[str, Any]] = []
    for rnd in trace or []:
        pool = (rnd.get("pools") or {}).get(key)
        if pool is None:
            continue
        pooled = True
        cands += pool
    return cands if pooled else None


def truth_in_trace(
    trace: Sequence[Mapping[str, Any]] | None, key: str, expected: str
) -> str:
    """Say how close the repair loop came to the correct answer for one slot.

    `lost_at_pick`: the truth survived the filter in some round and lost the
    selection anyway. `deleted_by_filter`: proposed, but a mechanical rule
    removed it (a validated-but-wrong crosser can pin a contradicting letter).
    `never_generated`: the slot was repaired, the truth never appeared.
    `not_repaired`: no pool ever existed -- the error was invisible to the
    grid's own checks, so repair never fired for it.
    """
    cands = _pooled_candidates(trace, key)
    if cands is None:
        return NOT_REPAIRED
    target = normalize(expected)
    verdicts = [c.get("verdict") for c in cands if c.get("answer") == target]
    if KEPT in verdicts:
        return LOST_AT_PICK
    return DELETED_BY_FILTER if verdicts else NEVER_GENERATED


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


def classify_failures(
    puzzle: Puzzle,
    per_entry: Mapping[str, Any],
    trace: Sequence[Mapping[str, Any]] | None = None,
) -> List[Dict[str, Any]]:
    """Return one classified record per wrong entry in a scored puzzle.

    With a repair `trace`, each record also says how close the loop came to
    the correct answer (`truth_seen`); without one the field is omitted.
    """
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
                **(
                    {"truth_seen": truth_in_trace(trace, entry.key, entry.answer)}
                    if trace is not None
                    else {}
                ),
                # Stamped by annotate_row before classification; absent when
                # replaying rows that predate the lexicon tagging.
                **(
                    {"expected_in_lexicon": info["expected_in_lexicon"]}
                    if "expected_in_lexicon" in info
                    else {}
                ),
            }
        )
    return rows
