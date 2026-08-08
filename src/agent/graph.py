"""Crossword eval graph: solve a puzzle, then grade it.

    START -> solve -> score -> END

Input is a puzzle id; the graph loads it from the corpus so callers (Studio, the
API, the batch runner) only pass a short string.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict

from langgraph.graph import StateGraph
from langgraph.runtime import Runtime
from typing_extensions import TypedDict

from agent.puzzle import load_puzzle
from agent.score import score_puzzle
from agent.solve import DEFAULT_MODEL, solve_puzzle
from agent.tracing import annotate_current_run


class Context(TypedDict, total=False):
    """Runtime knobs, settable per run or per assistant."""

    model: str


@dataclass
class State:
    """Graph state: a puzzle id in, predictions and a score out."""

    puzzle_id: str = ""
    model: str = ""
    predictions: Dict[str, str] = field(default_factory=dict)
    score: Dict[str, Any] | None = None


def _model_for(runtime: Runtime[Context], state: State) -> str:
    """Resolve the model id from state, then runtime context, then the default."""
    return state.model or (runtime.context or {}).get("model") or DEFAULT_MODEL


async def solve(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Run the solver over the puzzle named in state."""
    if not state.puzzle_id:
        raise ValueError("puzzle_id is required, e.g. {'puzzle_id': 'easy__animals__000'}")

    puzzle = load_puzzle(state.puzzle_id)
    model = _model_for(runtime, state)

    # Tag the trace for runs that did not come from the batch runner (Studio, the
    # raw API), which cannot know the slices until the puzzle is loaded.
    annotate_current_run(puzzle, model)

    predictions = await solve_puzzle(puzzle, model=model)
    return {"predictions": predictions, "model": model}


async def score(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Grade the predictions against ground truth."""
    puzzle = load_puzzle(state.puzzle_id)
    return {"score": score_puzzle(puzzle, state.predictions)}


graph = (
    StateGraph(State, context_schema=Context)
    .add_node(solve)
    .add_node(score)
    .add_edge("__start__", "solve")
    .add_edge("solve", "score")
    .compile(name="Crossword Eval")
)
