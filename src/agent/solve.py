"""Every LLM call the agent makes: solve, propose candidates, arbitrate.

The initial solve is one call for the whole puzzle -- masked grid and every
clue at once, so the model can reason about crossings. Repair adds at most two
call sites per round: `propose_candidates` batches up to 10 options per failing
slot, and `arbitrate_cells` settles only the slots the mechanical filter in
`agent.candidates` could not. Structured output keeps answer extraction out of
regex territory throughout.
"""

from __future__ import annotations

import os
from typing import Dict, List, Literal, Mapping, Sequence, Set, Tuple

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from agent.candidates import KEPT, Pool
from agent.puzzle import Entry, Puzzle, render_prompt
from agent.validate import Cell, Violation, cells_for

# gpt-5.4 beat gpt-5.4-mini on the two-run protocol: mean exact-match 0.939 vs
# 0.867, solved 13-16/40 vs 5-6/40. Pre-repair accuracy had been frozen at
# ~0.775 across six prompt/structure configs and moved only with the model.
DEFAULT_MODEL = os.environ.get("SOLVER_MODEL", "gpt-5.4")

SYSTEM_PROMPT = """You are a master puzzle solver.

You will be given a crossword grid with every letter hidden, plus the across and
down clues. Each clue states its start position (row, column) and its length.

Rules:
- Answer every clue. Never leave one out.
- Give answers in UPPERCASE letters A-Z only: no spaces, hyphens, or punctuation.
  A two-word answer like "guinea pig" is GUINEAPIG.
- An answer must be exactly the stated length.
- Answers that cross must agree on the shared letter. Use those crossings to
  check your work before answering.
"""


class Answer(BaseModel):
    """One filled-in slot."""

    number: int = Field(description="The clue number")
    direction: Literal["across", "down"] = Field(description="Which clue list this belongs to")
    answer: str = Field(description="Uppercase A-Z answer, no spaces or punctuation")


class Solution(BaseModel):
    """Every answer the solver produced for a puzzle."""

    answers: List[Answer] = Field(description="One entry per clue, across and down")


def build_messages(puzzle: Puzzle) -> List[Dict[str, str]]:
    """Build the chat messages for one puzzle."""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"{render_prompt(puzzle)}\n\n"
                f"Answer all {len(puzzle.across)} across and {len(puzzle.down)} down clues."
            ),
        },
    ]


def _parsed(result: object, call: str):
    """Reject a None structured-output result with an attributable error.

    `with_structured_output` returns None when the model refuses or the parse
    fails. Left unguarded that surfaces as an AttributeError, which the eval
    runner would record as a model failure with a useless traceback -- this
    names the real cause in results.json instead.
    """
    if result is None:
        raise ValueError(f"model returned no structured output for {call}")
    return result


def _to_predictions(solution: Solution) -> Dict[str, str]:
    """Convert structured answers into `A1`/`D2` keyed predictions."""
    predictions: Dict[str, str] = {}
    for item in solution.answers:
        key = f"{'A' if item.direction == 'across' else 'D'}{item.number}"
        predictions[key] = item.answer
    return predictions


async def solve_puzzle(puzzle: Puzzle, model: str = DEFAULT_MODEL) -> Dict[str, str]:
    """Solve a puzzle and return predictions keyed by entry."""
    llm = ChatOpenAI(model=model).with_structured_output(Solution)
    solution = await llm.ainvoke(build_messages(puzzle))
    return _to_predictions(_parsed(solution, "solve"))


# ---------------------------------------------------------------------------
# Candidate-pool repair: propose wide (model), filter exactly (machine),
# arbitrate only what stays contested. See agent/candidates.py for the rules.
# ---------------------------------------------------------------------------

def _entry_pattern(entry: Entry, letters: Mapping[Cell, str]) -> str:
    """Render an entry's known crossing letters as `C _ _ E N _ E`."""
    return " ".join(letters.get(cell, "_") for cell in cells_for(entry))


PROPOSE_PROMPT = """Some of your answers broke a rule of the grid. For EACH slot
listed below, propose up to 10 DIFFERENT plausible answers, best ideas first,
each tagged with your confidence (high, medium, or low).

Rules for every proposal: UPPERCASE A-Z only, no spaces or punctuation, and
exactly the stated length. Where known letters from crossing answers are shown,
proposals must match them in those positions.

Critical: do NOT force a previous answer to fit. Truncating or padding a word
is always wrong -- JALAPEN is not a word, and PICKLE is not the answer merely
because PICKLES was one letter too long. A wrong-size synonym means the correct
answer is a different word for the same idea, not a mangled version of yours.

Answers listed as already ruled out have failed before; they will be discarded
automatically, so proposing them again only wastes one of your 10 slots.
"""

ARBITRATE_PROMPT = """Two or more of your answers fight over shared cells, or a
slot has no surviving candidate. For each slot below you are given the clue,
the surviving candidates in ranked order, and everything already ruled out and
why. Choose the answer for each slot that makes the crossings agree.

Where crossings are listed, the two slots must share that letter. A crosser
marked "also being decided" is in this same list: no letter is pinned for it
yet, so choose the two answers jointly to agree at the shared cell.

Prefer a listed candidate; if none of them can be right, give a better answer
of exactly the stated length. Never repeat a ruled-out answer.
"""


class CandidateItem(BaseModel):
    """One proposed answer with the model's confidence in it."""

    entry: str = Field(description="Uppercase A-Z answer, no spaces or punctuation")
    confidence: Literal["high", "medium", "low"] = Field(
        description="How confident you are that this is the correct answer"
    )


class SlotCandidates(BaseModel):
    """Up to 10 candidates for one slot."""

    number: int = Field(description="The clue number")
    direction: Literal["across", "down"] = Field(description="Which clue list")
    candidates: List[CandidateItem] = Field(
        description="Up to 10 different plausible answers, best first"
    )


class CandidateSet(BaseModel):
    """Candidates for every slot that was asked about."""

    slots: List[SlotCandidates] = Field(description="One item per requested slot")


def _crossing_lines(puzzle: Puzzle, entry: Entry, unsettled: Set[str]) -> List[str]:
    """Render an entry's intersections as explicit letter-equality facts.

    The grid coordinates imply these, but the model has to derive them from
    ASCII geometry; stating them outright is free. Crossers that are being
    decided in the same call are flagged -- their letters are pinned nowhere,
    so the two answers must be chosen to agree.
    """
    cells = {cell: i for i, cell in enumerate(cells_for(entry))}
    facts = []
    for other in puzzle.entries:
        if other.direction == entry.direction:
            continue
        for j, cell in enumerate(cells_for(other)):
            if cell in cells:
                note = " (also being decided)" if other.key in unsettled else ""
                facts.append(
                    (cells[cell], f"your letter {cells[cell] + 1} = {other.key} letter {j + 1}{note}")
                )
    if not facts:
        return []
    facts.sort()
    return ["    crossings: " + "; ".join(f for _, f in facts)]


def _slot_block(
    puzzle: Puzzle,
    entry: Entry,
    item: Violation,
    letters: Mapping[Cell, str],
    tried: Mapping[str, Sequence[str]],
    unsettled: Set[str],
) -> str:
    """Render one failing slot for the propose prompt."""
    lines = [f"{item.key} (len {entry.length}): {item.reason}."]
    pattern = _entry_pattern(entry, letters)
    if any(ch != "_" for ch in pattern.split()):
        lines.append(f"    known letters from crossings: {pattern}")
    lines += _crossing_lines(puzzle, entry, unsettled)
    ruled_out = tried.get(item.key) or []
    if ruled_out:
        lines.append(f"    already ruled out: {', '.join(ruled_out)}")
    lines += [f"    clue: {clue}" for clue in entry.clues]
    return "\n".join(lines)


def build_propose_messages(
    puzzle: Puzzle,
    invalid: Sequence[Violation],
    letters: Mapping[Cell, str],
    tried: Mapping[str, Sequence[str]],
) -> List[Dict[str, str]]:
    """Build the batched candidate-expansion request for every failing slot."""
    unsettled = {i.key for i in invalid}
    blocks = [
        _slot_block(puzzle, entry, item, letters, tried, unsettled)
        for item in invalid
        if (entry := puzzle.entry(item.key)) is not None
    ]
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": render_prompt(puzzle)},
        {
            "role": "user",
            "content": f"{PROPOSE_PROMPT}\nPropose candidates for these "
            f"{len(blocks)} slots.\n\n" + "\n\n".join(blocks),
        },
    ]


async def propose_candidates(
    puzzle: Puzzle,
    invalid: Sequence[Violation],
    letters: Mapping[Cell, str],
    tried: Mapping[str, Sequence[str]],
    model: str = DEFAULT_MODEL,
) -> Dict[str, List[Tuple[str, str]]]:
    """Return raw `(answer, confidence)` proposals per failing slot key."""
    llm = ChatOpenAI(model=model).with_structured_output(CandidateSet)
    result = _parsed(
        await llm.ainvoke(build_propose_messages(puzzle, invalid, letters, tried)),
        "propose",
    )
    asked = {i.key for i in invalid}
    proposals: Dict[str, List[Tuple[str, str]]] = {}
    for slot in result.slots:
        key = f"{'A' if slot.direction == 'across' else 'D'}{slot.number}"
        if key in asked:
            proposals[key] = [(c.entry, c.confidence) for c in slot.candidates[:10]]
    return proposals


def build_arbitrate_messages(
    puzzle: Puzzle,
    contested: Sequence[str],
    pools: Mapping[str, Pool],
    letters: Mapping[Cell, str],
) -> List[Dict[str, str]]:
    """Build the arbitration request for slots the machine could not settle."""
    blocks = []
    for key in contested:
        entry = puzzle.entry(key)
        if entry is None:
            continue
        pool = pools[key]
        lines = [f"{key} (len {entry.length}):"]
        pattern = _entry_pattern(entry, letters)
        if any(ch != "_" for ch in pattern.split()):
            lines.append(f"    known letters from crossings: {pattern}")
        lines += _crossing_lines(puzzle, entry, set(contested))
        viable = pool.viable
        if viable:
            ranked = ", ".join(c.answer for c in viable)
            lines.append(f"    surviving candidates (ranked): {ranked}")
        else:
            lines.append("    surviving candidates: none")
        rejected = [c for c in pool.candidates if c.status != KEPT]
        if rejected:
            why = ", ".join(f"{c.answer} ({c.reason})" for c in rejected)
            lines.append(f"    ruled out: {why}")
        lines += [f"    clue: {clue}" for clue in entry.clues]
        blocks.append("\n".join(lines))

    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": render_prompt(puzzle)},
        {
            "role": "user",
            "content": f"{ARBITRATE_PROMPT}\nDecide these {len(blocks)} slots.\n\n"
            + "\n\n".join(blocks),
        },
    ]


async def arbitrate_cells(
    puzzle: Puzzle,
    contested: Sequence[str],
    pools: Mapping[str, Pool],
    letters: Mapping[Cell, str],
    model: str = DEFAULT_MODEL,
) -> Dict[str, str]:
    """Ask the model to settle contested slots; returns answers per key."""
    llm = ChatOpenAI(model=model).with_structured_output(Solution)
    solution = await llm.ainvoke(
        build_arbitrate_messages(puzzle, contested, pools, letters)
    )
    revised = _to_predictions(_parsed(solution, "arbitrate"))
    asked = set(contested)
    return {k: v for k, v in revised.items() if k in asked}


# ---------------------------------------------------------------------------
# Candidates-first solve: the initial call lists ranked fallbacks per slot,
# which later seed the repair pools so round-1 propose calls become rare.
# Gated on the recall probe in scripts/probe_candidates.py, which shares this
# exact prompt -- its measurements only transfer if the text stays identical.
# ---------------------------------------------------------------------------

CANDIDATES_PROMPT = """For EACH slot in the puzzle, propose up to {n} DIFFERENT plausible
answers, best ideas first, each tagged with your confidence (high, medium, or low).

Your FIRST candidate for each slot is your committed answer: taken together, the
first candidates must form a consistent solution, with crossing answers agreeing
on every shared letter. Later candidates are fallbacks -- the answers you would
try next if your first choice proved wrong.

Rules for every candidate: UPPERCASE letters A-Z only, no spaces, hyphens, or
punctuation, and exactly the stated length. A two-word answer like "guinea pig"
is GUINEAPIG.
"""


def build_candidates_messages(puzzle: Puzzle, per_slot: int) -> List[Dict[str, str]]:
    """Build the candidates-first request covering every slot."""
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"{render_prompt(puzzle)}\n\n"
                f"{CANDIDATES_PROMPT.format(n=per_slot)}\n"
                f"Cover all {len(puzzle.across)} across and {len(puzzle.down)} down clues."
            ),
        },
    ]


async def solve_with_candidates(
    puzzle: Puzzle, per_slot: int, model: str = DEFAULT_MODEL
) -> Tuple[Dict[str, str], Dict[str, List[Tuple[str, str]]]]:
    """Solve while listing ranked fallbacks; returns `(predictions, alternates)`.

    Predictions are each slot's first candidate -- the committed answer.
    Alternates keep the full ranked `(answer, confidence)` list, committed
    answer included: a crossing conflict condemns a pair rather than a word,
    so the committed answer stays a legitimate candidate for its own slot.
    """
    llm = ChatOpenAI(model=model).with_structured_output(CandidateSet)
    result = _parsed(await llm.ainvoke(build_candidates_messages(puzzle, per_slot)), "solve")
    predictions: Dict[str, str] = {}
    alternates: Dict[str, List[Tuple[str, str]]] = {}
    for slot in result.slots:
        key = f"{'A' if slot.direction == 'across' else 'D'}{slot.number}"
        cands = [(c.entry, c.confidence) for c in slot.candidates[:per_slot]]
        if cands:
            predictions[key] = cands[0][0]
            alternates[key] = cands
    return predictions, alternates
