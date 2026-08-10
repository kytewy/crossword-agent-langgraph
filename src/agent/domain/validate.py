"""Check predicted answers against the puzzle's own constraints.

No ground truth involved: these are the rules an answer must satisfy to be
placeable at all, so the results can drive a repair pass without leaking the
answer key.

Analysis of the baseline run found 96.7% of wrong answers violate one of these
checks -- 79% wrong length, 17% right length but disagreeing with a crosser --
which is what makes a corrective retry worth the extra call.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Set, Tuple

from agent.domain.puzzle import Entry, Puzzle
from agent.domain.score import normalize

Cell = Tuple[int, int]


@dataclass(frozen=True)
class Violation:
    """One answer that cannot be placed, and why."""

    key: str
    reason: str
    predicted: str
    expected_length: int


@dataclass
class ValidationResult:
    """Outcome of validating a full set of predictions."""

    invalid: List[Violation] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        """Report whether every answer passed."""
        return not self.invalid

    @property
    def invalid_keys(self) -> Set[str]:
        """Return the keys that failed."""
        return {i.key for i in self.invalid}


def cells_for(entry: Entry) -> List[Cell]:
    """Return the grid cells this entry occupies, in answer order."""
    if entry.direction == "across":
        return [(entry.row, entry.col + i) for i in range(entry.length)]
    return [(entry.row + i, entry.col) for i in range(entry.length)]


def entry_pattern(entry: Entry, letters: Mapping[Cell, str], unknown: str = ".") -> str:
    """Render an entry's known crossing letters, one character per cell."""
    return "".join(letters.get(cell, unknown) for cell in cells_for(entry))


def conflicted_cells(entries: Iterable[Entry], answers: Mapping[str, str]) -> Set[Cell]:
    """Return the cells where two placeable answers claim different letters.

    `answers` maps entry keys to answers already known to fit their slots;
    entries absent from the map contribute no claims.
    """
    claims: Dict[Cell, Set[str]] = {}
    for entry in entries:
        answer = answers.get(entry.key)
        if answer is None:
            continue
        for cell, letter in zip(cells_for(entry), answer):
            claims.setdefault(cell, set()).add(letter)
    return {cell for cell, letters in claims.items() if len(letters) > 1}


def working_letters(
    puzzle: Puzzle,
    predictions: Mapping[str, str],
    result: ValidationResult,
) -> Dict[Cell, str]:
    """Return the letters contributed by answers that passed validation.

    Entries that failed contribute nothing, which is the point: a pattern built
    for a failing entry must come from its crossers, never from its own rejected
    guess -- a cell map that included the failing entry's own claims would echo
    its mistake back as established fact.
    """
    letters: Dict[Cell, str] = {}
    failing = result.invalid_keys
    for entry in puzzle.entries:
        if entry.key in failing:
            continue
        answer = normalize(predictions.get(entry.key, ""))
        if len(answer) != entry.length:
            continue
        for cell, letter in zip(cells_for(entry), answer):
            letters[cell] = letter
    return letters


def _placement_violation(entry: Entry, raw: str | None) -> Violation | None:
    """Return the charset/length violation for one entry, or None if placeable."""
    answer = normalize(raw or "")
    if not answer:
        return Violation(entry.key, "no answer given", raw or "", entry.length)
    if len(answer) != entry.length:
        return Violation(
            entry.key,
            f"you gave {answer}, which is {len(answer)} letters. "
            f"Need exactly {entry.length}",
            answer,
            entry.length,
        )
    return None


def _crossing_violations(
    entries: Iterable[Entry], placed: Mapping[str, str], conflicted: Set[Cell]
) -> List[Violation]:
    """Flag every placed answer that touches a conflicted cell.

    Entries on both sides of a crossing conflict are flagged, since which one is
    wrong is not knowable from the grid alone -- the retry re-decides.
    """
    violations: List[Violation] = []
    for entry in entries:
        answer = placed.get(entry.key)
        if answer is None:
            continue
        clashes = [c for c in cells_for(entry) if c in conflicted]
        if clashes:
            spots = ", ".join(f"r{r},c{c}" for r, c in clashes)
            violations.append(
                Violation(
                    entry.key,
                    f"you gave {answer}, which disagrees with a crossing answer at {spots}",
                    answer,
                    entry.length,
                )
            )
    return violations


def validate(puzzle: Puzzle, predictions: Mapping[str, str]) -> ValidationResult:
    """Validate predictions against charset, length, and crossing agreement.

    Checks run in order, one finding per entry: an answer of the wrong length is
    reported as such rather than also being blamed for the crossings it breaks.
    """
    result = ValidationResult()
    placed: Dict[str, str] = {}

    for entry in puzzle.entries:
        raw = predictions.get(entry.key)
        violation = _placement_violation(entry, raw)
        if violation is not None:
            result.invalid.append(violation)
        else:
            placed[entry.key] = normalize(raw or "")

    # Crossings, considered only among answers that could actually be placed.
    conflicted = conflicted_cells(puzzle.entries, placed)
    result.invalid.extend(_crossing_violations(puzzle.entries, placed, conflicted))

    result.invalid.sort(key=lambda i: i.key)
    return result
