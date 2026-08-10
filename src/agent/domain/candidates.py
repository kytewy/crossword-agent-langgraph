"""Candidate pools for repair: filter mechanically, commit what is certain.

Vocabulary:
  proposal      -- one raw (answer, confidence) idea from the model
  Candidate     -- a proposal after judgment: verdict (kept / deleted+why) + rank signals
  Pool          -- every Candidate for one slot; .viable = the ranked survivors
  known letters -- letters pinned by validated crossers; survivors must match them
  ruled_out     -- answers already disproved; matching proposals are deleted on sight

The model proposes candidates wide (its strength: coverage); this module
narrows them exactly (the machine's strength: rules). Two design points carry
the history of the project:

- Exclusion of already-invalidated answers is MECHANICAL. The earlier
  rejected-answer memory asked the model not to repeat itself and was ignored
  28-37 times per sweep; a deleted candidate cannot be chosen.
- The lexicon RANKS and never vetoes. 17.6% of true answers are absent from
  web2 (TACO, SCUBA, GUINEAPIG), so an is_word veto would make slots
  unsolvable; an out-of-dictionary candidate merely ranks last.

Pure functions over dataclasses -- no I/O, no model calls -- so every rule
here is unit-testable offline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Mapping, Sequence, Set, Tuple

from agent.domain.lexicon import Lexicon
from agent.domain.puzzle import Entry, Puzzle
from agent.domain.score import normalize
from agent.domain.validate import Cell, cells_for

CONFIDENCE_ORDER = {"high": 0, "medium": 1, "low": 2}

KEPT = "kept"
DELETED_LENGTH = "deleted_length"
DELETED_TRIED = "deleted_tried"
DELETED_PATTERN = "deleted_pattern"


@dataclass
class Candidate:
    """One proposed answer for a slot, with its filter verdict."""

    answer: str
    confidence: str
    in_lexicon: bool = False
    frequency: float = 0.0
    status: str = KEPT
    reason: str = ""

    def to_log(self) -> dict:
        """Serialize for the repair log: what a human checks, nothing else.

        Ranking internals (`in_lexicon`, `frequency`) are omitted -- they only
        influence order, and the log list preserves rank order. `reason`
        appears only when the candidate was deleted.
        """
        entry = {"answer": self.answer, "confidence": self.confidence, "verdict": self.status}
        if self.reason:
            entry["reason"] = self.reason
        return entry

    @classmethod
    def from_log(cls, entry: dict) -> Candidate:
        """Rebuild from a log entry; ranking internals default harmlessly."""
        return cls(
            answer=entry["answer"],
            confidence=entry.get("confidence", "low"),
            status=entry.get("verdict", KEPT),
            reason=entry.get("reason", ""),
        )


@dataclass
class Pool:
    """All candidates proposed for one slot, viable and rejected alike."""

    key: str
    candidates: List[Candidate] = field(default_factory=list)

    @property
    def viable(self) -> List[Candidate]:
        """Return the surviving candidates, best-ranked first."""
        return [c for c in self.candidates if c.status == KEPT]

def _verdict(
    answer: str, entry: Entry, ruled_out_set: Set[str], pinned: Mapping[int, str]
) -> Tuple[str, str]:
    """Return one candidate's `(status, reason)` under the certain rules.

    Checked in order -- already ruled out, wrong length, contradicts a pinned
    letter -- and the first hit wins. Ruled-out goes before length because
    banned answers are wrong-length by construction, and "already invalidated"
    is the more useful thing to read in the trace.

    Deliberately not shared with validate(): validate judges the committed
    board, comparing every answer against every other and producing the
    prompt-facing reason text. This judges one hypothetical candidate against
    established facts only -- the ban list and the letters pinned by validated
    crossers -- and produces the log's verdict strings. They already share
    cells_for and normalize; merging further would couple frozen prompt text
    to the log schema.
    """
    if answer in ruled_out_set:
        return DELETED_TRIED, "already invalidated in an earlier round"
    if len(answer) != entry.length:
        return DELETED_LENGTH, f"{len(answer)} letters, need {entry.length}"
    clash = next((i for i, ch in pinned.items() if answer[i] != ch), None)
    if clash is not None:
        return DELETED_PATTERN, f"position {clash} must be {pinned[clash]}"
    return KEPT, ""

def build_pool(
    entry: Entry,
    proposals: Iterable[Tuple[str, str]],
    ruled_out: Iterable[str],
    letters: Mapping[Cell, str],
    lexicon: Lexicon,
) -> Pool:
    """Turn one slot's raw proposals into a filtered, ranked Pool.

    `proposals` come straight from the model's structured propose output: each
    is `(answer, confidence)`, where confidence is the model's own high/medium/
    low judgment of how well the answer fits the clue semantically.

    The machine then does its half: hard deletions -- wrong length, previously
    invalidated, contradicting a letter pinned by a validated crosser -- are
    certain rules, applied by code. Survivors are ranked by the model's
    confidence first; the lexicon only breaks ties (real words before
    non-words, then more common before rarer). Deleted candidates stay in the
    pool with their reasons, for the trace and for arbitration context.
    """
    ruled_out_set: Set[str] = {normalize(a) for a in ruled_out}
    seen: Set[str] = set()
    pool = Pool(key=entry.key)

    pinned = {
        i: letters[cell]
        for i, cell in enumerate(cells_for(entry))
        if cell in letters
    }

    for raw_answer, confidence in proposals:
        answer = normalize(raw_answer)
        if not answer or answer in seen:
            continue
        seen.add(answer)
        status, reason = _verdict(answer, entry, ruled_out_set, pinned)
        pool.candidates.append(
            Candidate(
                answer=answer,
                confidence=confidence if confidence in CONFIDENCE_ORDER else "low",
                in_lexicon=lexicon.is_word(answer),
                frequency=lexicon.frequency(answer),
                status=status,
                reason=reason,
            )
        )

    pool.candidates.sort(
        key=lambda c: (
            c.status != KEPT,
            CONFIDENCE_ORDER.get(c.confidence, 2),
            not c.in_lexicon,
            -c.frequency,
        )
    )
    return pool


def _agrees(a_entry: Entry, a_answer: str, b_entry: Entry, b_answer: str) -> bool:
    """Report whether two answers agree at every cell they share."""
    a_cells = {cell: a_answer[i] for i, cell in enumerate(cells_for(a_entry))}
    for i, cell in enumerate(cells_for(b_entry)):
        if cell in a_cells and a_cells[cell] != b_answer[i]:
            return False
    return True


def mechanical_commits(
    puzzle: Puzzle,
    pools: Mapping[str, Pool],
) -> Tuple[Dict[str, str], List[str]]:
    """Commit what the machine can decide; return `(commits, contested_keys)`.

    Two commit rules:
    - a slot whose pool has exactly one viable candidate;
    - two failing slots sharing a cell: the BEST-RANKED cross-pool pairing
      that agrees on every shared cell (rank order = model confidence, then
      lexicon signals; under measurement, see docs/JOURNEY.md Eval 6).

    Contested -- zero viable candidates, crossing pairs with no agreeing
    pairing, or multi-survivor slots with no failing crosser -- goes to
    arbitration.
    """
    commits: Dict[str, str] = {}
    entries = {k: puzzle.entry(k) for k in pools}

    # Single-survivor slots first: their letters then constrain the pairing.
    for key, pool in pools.items():
        if len(pool.viable) == 1:
            commits[key] = pool.viable[0].answer

    undecided = [k for k in pools if k not in commits]
    commits.update(_best_pair_commits(entries, pools, undecided))

    contested = sorted(key for key in pools if key not in commits)
    return commits, contested


def _crossing_pairs(
    entries: Mapping[str, Entry | None], undecided: Sequence[str]
) -> Set[Tuple[str, str]]:
    """Return every pair of undecided slots that share at least one cell."""
    return {
        (a, b)
        for i, a in enumerate(undecided)
        for b in undecided[i + 1 :]
        if entries[a] and entries[b]
        and set(cells_for(entries[a])) & set(cells_for(entries[b]))
    }


def _best_pair_commits(
    entries: Mapping[str, Entry | None],
    pools: Mapping[str, Pool],
    undecided: Sequence[str],
) -> Dict[str, str]:
    """Commit the best-ranked agreeing pairing for each crossing pair.

    Pools are already rank-ordered (model confidence, then lexicon signals),
    so the first agreeing combination -- a-major over the nested loop -- is
    the best joint guess. Pairs with no agreeing combination stay undecided.
    Pair order is sorted for determinism, and a slot committed by one pair is
    not re-decided by a later one.
    """
    commits: Dict[str, str] = {}
    for a, b in sorted(_crossing_pairs(entries, undecided)):
        if a in commits or b in commits:
            continue
        best = next(
            (
                (ca.answer, cb.answer)
                for ca in pools[a].viable
                for cb in pools[b].viable
                if _agrees(entries[a], ca.answer, entries[b], cb.answer)
            ),
            None,
        )
        if best is not None:
            commits[a], commits[b] = best
    return commits
