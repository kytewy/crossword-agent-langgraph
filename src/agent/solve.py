"""Solve a whole crossword in a single model call.

One call per puzzle, given the masked grid and every clue at once, so the model
can reason about crossings. Structured output keeps answer extraction out of
regex territory.
"""

from __future__ import annotations

import os
from typing import Dict, List, Literal, Mapping, Sequence, Tuple

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from agent.puzzle import Puzzle, render_prompt
from agent.validate import Invalid, pattern_for

DEFAULT_MODEL = os.environ.get("SOLVER_MODEL", "gpt-5.4-mini")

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


REPAIR_PROMPT = """Some of your answers broke a rule of the grid.

Fix only the answers listed below. Keep the same rules: UPPERCASE A-Z only, no
spaces or punctuation, and exactly the stated length. Where known letters from
crossing answers are shown, your answer must match them in those positions.

Critical: do NOT force your previous answer to fit. Truncating or padding a word
is always wrong -- JALAPEN is not a word, and PICKLE is not the answer merely
because PICKLES was one letter too long. Think again about what the clue means
and name a different word that is naturally the required length. If your first
answer was a synonym of the right idea but the wrong size, the correct answer is
usually a different word for that same idea, not a mangled version of yours.
"""


def build_repair_messages(
    puzzle: Puzzle,
    invalid: Sequence[Invalid],
    confirmed: Mapping[Tuple[int, int], str],
) -> List[Dict[str, str]]:
    """Build a focused retry message naming each violation.

    Only the failing slots are sent. Restating the constraint concretely -- the
    length it needed against the length it got -- is the whole point: the
    baseline errors were near-misses like MARTEN for a 5-letter STOAT.
    """
    blocks = []
    for item in invalid:
        entry = puzzle.entry(item.key)
        if entry is None:
            continue
        lines = [f"{item.key} (len {entry.length}): {item.reason}."]
        pattern = pattern_for(entry, confirmed)
        if any(ch != "_" for ch in pattern.split()):
            lines.append(f"    known letters from crossings: {pattern}")
        lines += [f"    clue: {clue}" for clue in entry.clues]
        blocks.append("\n".join(lines))

    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": render_prompt(puzzle)},
        {
            "role": "user",
            "content": f"{REPAIR_PROMPT}\nFix these {len(blocks)} answers.\n\n"
            + "\n\n".join(blocks),
        },
    ]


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
    return _to_predictions(solution)  # type: ignore[arg-type]


async def repair_puzzle(
    puzzle: Puzzle,
    invalid: Sequence[Invalid],
    confirmed: Mapping[Tuple[int, int], str],
    model: str = DEFAULT_MODEL,
) -> Dict[str, str]:
    """Re-ask the model for the failing answers only.

    Returns just the revised entries; the caller merges them so answers the
    model was not asked about are never disturbed.
    """
    llm = ChatOpenAI(model=model).with_structured_output(Solution)
    solution = await llm.ainvoke(build_repair_messages(puzzle, invalid, confirmed))
    revised = _to_predictions(solution)  # type: ignore[arg-type]
    asked = {i.key for i in invalid}
    return {k: v for k, v in revised.items() if k in asked}
