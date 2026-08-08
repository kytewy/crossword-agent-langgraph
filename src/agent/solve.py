"""Solve a whole crossword in a single model call.

One call per puzzle, given the masked grid and every clue at once, so the model
can reason about crossings. Structured output keeps answer extraction out of
regex territory.
"""

from __future__ import annotations

import os
from typing import Dict, List, Literal

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from agent.puzzle import Puzzle, render_prompt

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
