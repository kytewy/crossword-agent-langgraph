"""Grade predicted crossword answers against ground truth.

Two metrics, computed in a single pass so they cannot disagree:

- `exact_match` -- share of entries whose normalized answer matches.
- `solved` -- whether every entry in the puzzle is correct.

Normalization is load-bearing, not cosmetic. The corpus stores multi-word
answers without separators (`GUINEAPIG`), so a model replying `GUINEA PIG` is
right but fails a naive string compare. Both sides are stripped to `A-Z`.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Mapping

from agent.domain.puzzle import Puzzle

_NON_ALPHA = re.compile(r"[^A-Z]")


def normalize(answer: str) -> str:
    """Reduce an answer to bare uppercase letters for comparison."""
    return _NON_ALPHA.sub("", (answer or "").upper())


def count_flips(
    post: Mapping[str, Any], pre: Mapping[str, Any], to_correct: bool
) -> int:
    """Count entries whose correctness flipped to `to_correct` across repair."""
    return sum(
        1
        for k, v in post.items()
        if v["correct"] == to_correct
        and (pre.get(k) or {}).get("correct", False) != to_correct
    )


def _exact_match(predicted: str, expected: str) -> bool:
    """Report whether a prediction matches the expected answer."""
    return bool(predicted) and predicted == expected


def score_puzzle(puzzle: Puzzle, predictions: Mapping[str, str]) -> Dict[str, Any]:
    """Score a puzzle's predictions.

    `predictions` maps entry keys (`A1`, `D2`) to raw answer strings. A key that
    is missing counts as incorrect rather than being skipped -- skipping would
    quietly inflate `exact_match` for a model that answered only what it knew.
    """
    per_entry: Dict[str, Dict[str, Any]] = {}
    correct = 0

    for entry in puzzle.entries:
        predicted = normalize(predictions.get(entry.key, ""))
        expected = normalize(entry.answer)
        is_correct = _exact_match(predicted, expected)
        correct += int(is_correct)
        per_entry[entry.key] = {
            "clue": entry.clue,
            "predicted": predicted,
            "expected": expected,
            "correct": is_correct,
            "missing": entry.key not in predictions,
        }

    total = len(puzzle.entries)
    return {
        "puzzle_id": puzzle.id,
        "theme": puzzle.theme,
        "difficulty": puzzle.difficulty,
        "interlock_density": puzzle.interlock_density,
        "total": total,
        "correct": correct,
        "exact_match": (correct / total) if total else 0.0,
        "solved": total > 0 and correct == total,
        "per_entry": per_entry,
    }
