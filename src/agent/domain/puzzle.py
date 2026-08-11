"""Load crossword puzzles and render them for the solver.

The corpus in `data/raw/` ships each puzzle with its grid already solved and with
clue entries that carry a `number` but no coordinates. This module recovers the
coordinates using the standard crossword numbering rule -- scan top-left to
bottom-right and number every cell that starts an across or a down run -- then
cross-checks each derived run against the declared answer so a parser change can
never silently mis-associate a clue with a position.

Nothing here renders answer letters into solver-facing text: `render_prompt`
masks the grid, which is the whole point given the corpus stores it solved.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, replace
from functools import cache, lru_cache
from pathlib import Path
from typing import Any, Dict, List, Literal, Tuple

Direction = Literal["across", "down"]

BLOCK_CHAR = "."
FILL_CHAR = "_"

# parents[3]: domain/ -> agent/ -> src/ -> repo root.
_DEFAULT_DATA_DIR = Path(__file__).resolve().parents[3] / "data" / "raw"


def data_dir() -> Path:
    """Return the directory holding the raw puzzle JSON files."""
    return Path(os.environ.get("CROSSWORD_DATA_DIR", _DEFAULT_DATA_DIR))


def slot_key(direction: str, number: int) -> str:
    """Return the `A1`/`D2`-style key for a clue number and direction."""
    return f"{'A' if direction == 'across' else 'D'}{number}"


@dataclass(frozen=True)
class Entry:
    """A single across or down slot, with its position recovered from the grid."""

    number: int
    direction: Direction
    row: int
    col: int
    length: int
    clues: Tuple[str, ...]
    answer: str

    @property
    def key(self) -> str:
        """Return a JSON-safe identifier such as `A1` or `D2`."""
        return slot_key(self.direction, self.number)

    @property
    def clue(self) -> str:
        """Return the primary clue text.

        23 slots in the corpus are listed twice with different wording, so an
        entry can carry several clues. Callers wanting just one get the first.
        """
        return self.clues[0]


@dataclass(frozen=True)
class Puzzle:
    """A parsed puzzle: metadata, the solved grid, and positioned entries."""

    id: str
    theme: str
    difficulty: str
    size: int
    interlock_density: float | None
    grid: Tuple[Tuple[str | None, ...], ...]
    entries: Tuple[Entry, ...]

    @property
    def across(self) -> Tuple[Entry, ...]:
        """Return the across entries, ordered by clue number."""
        return tuple(e for e in self.entries if e.direction == "across")

    @property
    def down(self) -> Tuple[Entry, ...]:
        """Return the down entries, ordered by clue number."""
        return tuple(e for e in self.entries if e.direction == "down")

    def entry(self, key: str) -> Entry | None:
        """Return the entry with the given `A1`-style key, or None."""
        return next((e for e in self.entries if e.key == key), None)


def _filled(grid: List[List[str | None]], row: int, col: int) -> bool:
    """Report whether the cell exists and holds a letter rather than a block."""
    if row < 0 or row >= len(grid):
        return False
    if col < 0 or col >= len(grid[row]):
        return False
    return grid[row][col] not in (None, "")


def _read_run(grid: List[List[str | None]], row: int, col: int, drow: int, dcol: int) -> str:
    """Read the word starting at (row, col) in the given direction."""
    word = ""
    while _filled(grid, row, col):
        word += str(grid[row][col])
        row += drow
        col += dcol
    return word


def _run_starts(grid: List[List[str | None]], row: int, col: int) -> Tuple[bool, bool]:
    """Report whether the cell starts an across run and/or a down run.

    A run starts where the cell is filled, the previous cell in that direction
    is not, and the next one is -- the standard crossword numbering rule.
    """
    if not _filled(grid, row, col):
        return False, False
    starts_across = not _filled(grid, row, col - 1) and _filled(grid, row, col + 1)
    starts_down = not _filled(grid, row - 1, col) and _filled(grid, row + 1, col)
    return starts_across, starts_down


def _derive_runs(
    grid: List[List[str | None]],
) -> Tuple[Dict[int, Tuple[str, int, int]], Dict[int, Tuple[str, int, int]]]:
    """Walk the grid, assigning clue numbers and reading off each run.

    Returns two maps of clue number to `(word, row, col)`, one per direction.
    """
    across: Dict[int, Tuple[str, int, int]] = {}
    down: Dict[int, Tuple[str, int, int]] = {}
    number = 0

    for row in range(len(grid)):
        for col in range(len(grid[row])):
            starts_across, starts_down = _run_starts(grid, row, col)
            if not (starts_across or starts_down):
                continue

            number += 1
            if starts_across:
                across[number] = (_read_run(grid, row, col, 0, 1), row, col)
            if starts_down:
                down[number] = (_read_run(grid, row, col, 1, 0), row, col)

    return across, down


def _matched_run(
    puzzle_id: str,
    direction: str,
    number: int,
    declared_answer: str,
    derived: Dict[str, Dict[int, Tuple[str, int, int]]],
) -> Tuple[int, int]:
    """Return the `(row, col)` of a declared entry's grid run, failing loudly.

    Raises:
        ValueError: if the declared entry has no matching run in the grid, or
            the run's letters disagree with the declared answer. A silent
            mismatch would score every entry against the wrong position.
    """
    found = derived[direction].get(number)
    if found is None:
        raise ValueError(f"{puzzle_id}: {direction} {number} has no run in the grid")
    word, row, col = found
    if word != declared_answer:
        raise ValueError(
            f"{puzzle_id}: {direction} {number} grid spells {word!r} "
            f"but the answer is {declared_answer!r}"
        )
    return row, col


def parse_puzzle(record: Dict[str, Any]) -> Puzzle:
    """Build a `Puzzle` from one raw corpus record.

    Raises:
        ValueError: if a declared entry disagrees with the grid; see
            `_matched_run`.
    """
    data = record["data"]
    grid: List[List[str | None]] = data["grid"]
    across_runs, down_runs = _derive_runs(grid)
    derived = {"across": across_runs, "down": down_runs}

    # Keyed by (direction, number): 23 puzzles list the same slot twice under
    # different wording. Merging keeps one entry per grid position and hands the
    # solver both clues, instead of emitting two contradictory-looking lines.
    merged: Dict[Tuple[str, int], Entry] = {}
    for direction in ("across", "down"):
        for declared in data.get(direction, []):
            number = declared["number"]
            row, col = _matched_run(
                record["id"], direction, number, declared["answer"], derived
            )

            slot = (direction, number)
            existing = merged.get(slot)
            if existing is not None:
                if declared["clue"] not in existing.clues:
                    merged[slot] = replace(existing, clues=(*existing.clues, declared["clue"]))
                continue

            merged[slot] = Entry(
                number=number,
                direction=direction,  # type: ignore[arg-type]
                row=row,
                col=col,
                length=declared["length"],
                clues=(declared["clue"],),
                answer=declared["answer"],
            )

    entries = sorted(merged.values(), key=lambda e: (e.direction, e.number))
    return Puzzle(
        id=record["id"],
        theme=data.get("theme", "unknown"),
        difficulty=data.get("difficulty", "unknown"),
        size=data.get("size", len(grid)),
        interlock_density=record.get("interlock_density"),
        grid=tuple(tuple(row) for row in grid),
        entries=tuple(entries),
    )


@cache
def load_puzzle(puzzle_id: str) -> Puzzle:
    """Load and parse a single puzzle by id.

    Cached: `Puzzle` is frozen and every graph node re-loads by id, so parsing
    happens once per process. Like `list_puzzle_ids`, this reads
    `CROSSWORD_DATA_DIR` on first use only.
    """
    path = data_dir() / f"{puzzle_id}.json"
    if not path.exists():
        raise FileNotFoundError(f"no puzzle {puzzle_id!r} in {data_dir()}")
    with path.open(encoding="utf-8") as handle:
        return parse_puzzle(json.load(handle))


@lru_cache(maxsize=1)
def list_puzzle_ids() -> Tuple[str, ...]:
    """Return every puzzle id in the corpus, sorted."""
    return tuple(sorted(p.stem for p in data_dir().glob("*.json")))


def render_masked_grid(puzzle: Puzzle) -> str:
    """Render the grid shape with every letter hidden.

    Filled cells become `_` and blocks become `.`, so the solver sees the
    structure and the crossings without seeing any of the answers.
    """
    return "\n".join(
        " ".join(BLOCK_CHAR if cell in (None, "") else FILL_CHAR for cell in row)
        for row in puzzle.grid
    )


def render_entry(entry: Entry) -> List[str]:
    """Render one slot as one or more aligned lines.

    A slot with several clues keeps them under a single number, indented to line
    up, so the extra wording reads as another hint for the same answer.
    """
    head = f"  {entry.number} (r{entry.row},c{entry.col}, len {entry.length}): "
    lines = [head + entry.clues[0]]
    lines += [" " * len(head) + clue for clue in entry.clues[1:]]
    return lines


def render_prompt(puzzle: Puzzle) -> str:
    """Render the solver-facing description of the puzzle.

    The theme line reaches every call site (Eval 16, prompt unification).
    An earlier theme-everywhere attempt (Eval 9) measured below the floor on
    its own; this one ships as part of the unified prompt set, re-measured.
    """
    lines = [
        f"Theme: {puzzle.theme}",
        f"Grid ({puzzle.size}x{puzzle.size}, {FILL_CHAR} = fill, {BLOCK_CHAR} = block):",
        render_masked_grid(puzzle),
        "",
        "ACROSS",
    ]
    for entry in puzzle.across:
        lines += render_entry(entry)
    lines += ["", "DOWN"]
    for entry in puzzle.down:
        lines += render_entry(entry)
    return "\n".join(lines)
