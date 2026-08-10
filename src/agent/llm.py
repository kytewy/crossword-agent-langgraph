"""Every LLM call the agent makes: solve, propose candidates, arbitrate.

The initial solve is one call for the whole puzzle -- masked grid and every
clue at once, so the model can reason about crossings. Repair adds at most two
call sites per round: `propose_candidates` batches up to 10 options per failing
slot, and `arbitrate_cells` settles only the slots the mechanical filter in
`agent.domain.candidates` could not. Structured output keeps answer extraction out of
regex territory throughout.
"""

from __future__ import annotations

import os
from typing import Dict, List, Literal, Mapping, Sequence, Set, Tuple, TypeVar

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from agent.domain.candidates import KEPT, Pool
from agent.domain.puzzle import Direction, Entry, Puzzle, render_prompt, slot_key
from agent.domain.validate import Cell, Violation, cells_for, entry_pattern
from agent.prompts import (
    ARBITRATE_PROMPT,
    CANDIDATES_PROMPT,
    PROPOSE_PROMPT,
    SYSTEM_PROMPT,
)

# gpt-5.4 beat gpt-5.4-mini on the two-run protocol: mean exact-match 0.939 vs
# 0.867, solved 13-16/40 vs 5-6/40. Pre-repair accuracy had been frozen at
# ~0.775 across six prompt/structure configs and moved only with the model.
DEFAULT_MODEL = os.environ.get("SOLVER_MODEL", "gpt-5.4")


class Answer(BaseModel):
    """One filled-in slot."""

    number: int = Field(description="The clue number")
    direction: Direction = Field(description="Which clue list this belongs to")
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


SchemaT = TypeVar("SchemaT", bound=BaseModel)


async def ask_structured(
    model: str, schema: type[SchemaT], messages: List[Dict[str, str]], call: str
) -> SchemaT:
    """Make one structured-output LLM call, failing loudly on a None parse.

    `with_structured_output` returns None when the model refuses or the parse
    fails. Left unguarded that surfaces as an AttributeError, which the eval
    runner would record as a model failure with a useless traceback -- this
    names the real cause in results.json instead. The same `call` label names
    the span in LangSmith traces.
    """
    llm = ChatOpenAI(model=model).with_structured_output(schema)
    result = await llm.ainvoke(messages, config={"run_name": call})
    if result is None:
        raise ValueError(f"model returned no structured output for {call}")
    return result


def _to_predictions(solution: Solution) -> Dict[str, str]:
    """Convert structured answers into `A1`/`D2` keyed predictions."""
    return {slot_key(a.direction, a.number): a.answer for a in solution.answers}


async def solve_puzzle(puzzle: Puzzle, model: str = DEFAULT_MODEL) -> Dict[str, str]:
    """Solve a puzzle and return predictions keyed by entry."""
    solution = await ask_structured(model, Solution, build_messages(puzzle), "solve")
    return _to_predictions(solution)


# ---------------------------------------------------------------------------
# Candidate-pool repair: propose wide (model), filter exactly (machine),
# arbitrate only what stays contested. See agent/candidates.py for the rules.
# ---------------------------------------------------------------------------

# Must agree with the "up to 10" wording in PROPOSE_PROMPT (agent/prompts.py),
# whose text is frozen against the probe's measurements.
MAX_PROPOSALS_PER_SLOT = 10

def _entry_pattern(entry: Entry, letters: Mapping[Cell, str]) -> str:
    """Render an entry's known crossing letters as `C _ _ E N _ E`."""
    return " ".join(entry_pattern(entry, letters, unknown="_"))


class CandidateItem(BaseModel):
    """One proposed answer with the model's confidence in it."""

    entry: str = Field(description="Uppercase A-Z answer, no spaces or punctuation")
    confidence: Literal["high", "medium", "low"] = Field(
        description="How confident you are that this is the correct answer"
    )


class SlotCandidates(BaseModel):
    """Up to 10 candidates for one slot."""

    number: int = Field(description="The clue number")
    direction: Direction = Field(description="Which clue list")
    candidates: List[CandidateItem] = Field(
        description="Up to 10 different plausible answers, best first"
    )


class CandidateSet(BaseModel):
    """Candidates for every slot that was asked about."""

    slots: List[SlotCandidates] = Field(description="One item per requested slot")


def slot_proposals(result: CandidateSet, cap: int) -> Dict[str, List[Tuple[str, str]]]:
    """Convert a CandidateSet into ranked `(answer, confidence)` lists per slot key."""
    return {
        slot_key(s.direction, s.number): [(c.entry, c.confidence) for c in s.candidates[:cap]]
        for s in result.slots
    }


def _crossing_facts(
    puzzle: Puzzle, entry: Entry, unsettled: Set[str]
) -> List[Tuple[int, str]]:
    """Collect `(position, fact)` pairs for every cell the entry shares."""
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
    return facts


def _crossing_lines(puzzle: Puzzle, entry: Entry, unsettled: Set[str]) -> List[str]:
    """Render an entry's intersections as explicit letter-equality facts.

    The grid coordinates imply these, but the model has to derive them from
    ASCII geometry; stating them outright is free. Crossers that are being
    decided in the same call are flagged -- their letters are pinned nowhere,
    so the two answers must be chosen to agree.
    """
    facts = _crossing_facts(puzzle, entry, unsettled)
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
    result = await ask_structured(
        model, CandidateSet, build_propose_messages(puzzle, invalid, letters, tried), "propose"
    )
    asked = {i.key for i in invalid}
    proposals = slot_proposals(result, MAX_PROPOSALS_PER_SLOT)
    return {k: v for k, v in proposals.items() if k in asked}


def _pool_lines(pool: Pool) -> List[str]:
    """Render a pool's surviving candidates and its ruled-out entries with reasons."""
    if pool.viable:
        ranked = ", ".join(c.answer for c in pool.viable)
        lines = [f"    surviving candidates (ranked): {ranked}"]
    else:
        lines = ["    surviving candidates: none"]
    rejected = [c for c in pool.candidates if c.status != KEPT]
    if rejected:
        why = ", ".join(f"{c.answer} ({c.reason})" for c in rejected)
        lines.append(f"    ruled out: {why}")
    return lines


def _arbitrate_block(
    puzzle: Puzzle,
    entry: Entry,
    pool: Pool,
    letters: Mapping[Cell, str],
    unsettled: Set[str],
) -> str:
    """Render one contested slot for the arbitrate prompt."""
    lines = [f"{entry.key} (len {entry.length}):"]
    pattern = _entry_pattern(entry, letters)
    if any(ch != "_" for ch in pattern.split()):
        lines.append(f"    known letters from crossings: {pattern}")
    lines += _crossing_lines(puzzle, entry, unsettled)
    lines += _pool_lines(pool)
    lines += [f"    clue: {clue}" for clue in entry.clues]
    return "\n".join(lines)


def build_arbitrate_messages(
    puzzle: Puzzle,
    contested: Sequence[str],
    pools: Mapping[str, Pool],
    letters: Mapping[Cell, str],
) -> List[Dict[str, str]]:
    """Build the arbitration request for slots the machine could not settle."""
    unsettled = set(contested)
    blocks = [
        _arbitrate_block(puzzle, entry, pools[key], letters, unsettled)
        for key in contested
        if (entry := puzzle.entry(key)) is not None
    ]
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
    solution = await ask_structured(
        model, Solution, build_arbitrate_messages(puzzle, contested, pools, letters), "arbitrate"
    )
    revised = _to_predictions(solution)
    asked = set(contested)
    return {k: v for k, v in revised.items() if k in asked}


# ---------------------------------------------------------------------------
# Candidates-first solve: the initial call lists ranked fallbacks per slot,
# which later seed the repair pools so round-1 propose calls become rare.
# Gated on the recall probe in scripts/probe_candidates.py, which shares
# CANDIDATES_PROMPT -- see the editing rules in agent/prompts.py.
# ---------------------------------------------------------------------------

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
    result = await ask_structured(
        model, CandidateSet, build_candidates_messages(puzzle, per_slot), "solve"
    )
    predictions: Dict[str, str] = {}
    alternates: Dict[str, List[Tuple[str, str]]] = {}
    for key, cands in slot_proposals(result, per_slot).items():
        if cands:
            predictions[key] = cands[0][0]
            alternates[key] = cands
    return predictions, alternates
