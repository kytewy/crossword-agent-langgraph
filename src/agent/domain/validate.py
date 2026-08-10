"""Check predicted answers against the puzzle's own constraints.

No ground truth involved: these are the rules an answer must satisfy to be
placeable at all, so the results can drive a repair pass without leaking the
answer key. The three violation kinds are enumerated on `validate`.

Analysis of the baseline run found 96.7% of wrong answers violate one of these
checks -- 79% wrong length, 17% right length but disagreeing with a crosser --
which is what makes a corrective retry worth the extra call.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, Iterator, List, Mapping, Set, Tuple

from agent.domain.puzzle import Entry, Puzzle
from agent.domain.score import normalize

Cell = Tuple[int, int]


@dataclass(frozen=True)
class Violation:
    """One answer that cannot be placed, and why.

    `reason` is pasted verbatim into the repair prompt -- it is phrased to the
    model ("you gave ..."), so do not reword it casually.
    """

    key: str
    reason: str
    predicted: str
    expected_length: int

    @property
    def provably_wrong(self) -> bool:
        """True when the answer can never fit its slot, whatever the crossers do.

        Only wrong length (kind 2) qualifies, and it is the only kind that gets
        banned: a missing answer (kind 1) has nothing to ban, and a crossing
        conflict (kind 3) condemns a pair, not either word.
        """
        return bool(self.predicted) and len(self.predicted) != self.expected_length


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


def _placed(
    entries: Iterable[Entry], answers: Mapping[str, str]
) -> Iterator[Tuple[Entry, str]]:
    """Yield `(entry, answer)` for entries that have a placeable answer."""
    for entry in entries:
        answer = answers.get(entry.key)
        if answer is not None:
            yield entry, answer


def conflicted_cells(entries: Iterable[Entry], answers: Mapping[str, str]) -> Set[Cell]:
    """Return the cells where two placeable answers claim different letters.

    Voting, not pairwise comparison: every answer writes its letters into the
    cells it covers, and a cell holding two different letters is a conflict.
    E.g. A1 CAT puts C at (0,0), D1 BONE puts B there -> (0,0) is conflicted,
    and downstream both words get flagged.

    `answers` maps entry keys to answers already known to fit their slots;
    entries absent from the map contribute no claims.
    """
    letters_by_cell: Dict[Cell, Set[str]] = defaultdict(set)
    for entry, answer in _placed(entries, answers):
        for cell, letter in zip(cells_for(entry), answer):
            letters_by_cell[cell].add(letter)
    return {cell for cell, letters in letters_by_cell.items() if len(letters) > 1}


def known_letters(
    puzzle: Puzzle,
    predictions: Mapping[str, str],
    result: ValidationResult,
) -> Dict[Cell, str]:
    """Map each cell covered by a validated answer to its letter.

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


def _placement_violation(entry: Entry, raw_answer: str | None) -> Violation | None:
    """Return the kind-1/kind-2 violation for one entry, or None if placeable."""
    # normalize strips non-A-Z, so charset problems arrive below as kind 1 or 2.
    answer = normalize(raw_answer or "")
    # 1. no answer: slot skipped, or nothing left after normalization.
    if not answer:
        return Violation(entry.key, "no answer given", raw_answer or "", entry.length)
    # 2. wrong length: provably wrong in itself -- the only kind check_answers bans.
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
    """Kind 3: flag every placed answer that touches a conflicted cell.

    Entries on both sides of a crossing conflict are flagged, since which one is
    wrong is not knowable from the grid alone -- the retry re-decides.
    """
    violations: List[Violation] = []
    for entry, answer in _placed(entries, placed):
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
    """Validate predictions against the grid's own rules.

    Three kinds of violation, checked in order, one finding per entry:
    1. no answer    -- slot missing, or the answer normalized to "" (A-Z only)
    2. wrong length -- normalized length != slot length; provably wrong, banned
    3. crossing     -- disagrees with a crosser at a shared cell (both flagged)
    """
    result = ValidationResult()
    placed: Dict[str, str] = {}

    # Kinds 1 and 2: can the answer be placed at all?
    for entry in puzzle.entries:
        raw_answer = predictions.get(entry.key)
        violation = _placement_violation(entry, raw_answer)
        if violation is not None:
            result.invalid.append(violation)
        else:
            placed[entry.key] = normalize(raw_answer or "")

    # Kind 3: crossings, only among placed answers -- an unplaceable answer
    # must not smear letters onto innocent crossers.
    conflicted = conflicted_cells(puzzle.entries, placed)
    result.invalid.extend(_crossing_violations(puzzle.entries, placed, conflicted))

    result.invalid.sort(key=lambda i: i.key)
    return result
