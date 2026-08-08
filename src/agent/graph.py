"""Crossword eval graph: solve, validate, repair what failed, then grade.

    START -> solve -> validate -+-(invalid and rounds left)-> repair -> validate -+
                                |                                                 |
                                +------------(clean or capped)--------------------+-> score -> END

The repair loop exists because 96.7% of baseline errors broke a grid rule --
wrong length or a disagreeing crossing -- rather than being unrecoverable
knowledge gaps. Validation never sees ground truth, so the loop is free to run
outside the eval too.

Input is a puzzle id; the graph loads it from the corpus so callers (Studio, the
API, the batch runner) only pass a short string.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal

from langgraph.graph import StateGraph
from langgraph.runtime import Runtime
from typing_extensions import TypedDict

from agent.puzzle import load_puzzle
from agent.score import score_puzzle
from agent.solve import DEFAULT_MODEL, repair_puzzle, solve_puzzle
from agent.tracing import annotate_current_run
from agent.validate import validate as validate_predictions

MAX_REPAIR_ROUNDS = 2


class Context(TypedDict, total=False):
    """Runtime knobs, settable per run or per assistant."""

    model: str
    max_repair_rounds: int


@dataclass
class State:
    """Graph state: a puzzle id in, predictions and a score out."""

    puzzle_id: str = ""
    model: str = ""
    predictions: Dict[str, str] = field(default_factory=dict)
    # Snapshot of the first attempt, kept so the report can show what the repair
    # loop actually bought rather than only the final number.
    first_predictions: Dict[str, str] = field(default_factory=dict)
    invalid: List[Dict[str, Any]] = field(default_factory=list)
    confirmed: Dict[str, str] = field(default_factory=dict)
    repair_rounds: int = 0
    score: Dict[str, Any] | None = None
    score_pre_repair: Dict[str, Any] | None = None


def _model_for(runtime: Runtime[Context], state: State) -> str:
    """Resolve the model id from state, then runtime context, then the default."""
    return state.model or (runtime.context or {}).get("model") or DEFAULT_MODEL


def _max_rounds(runtime: Runtime[Context]) -> int:
    """Resolve the repair round cap."""
    return (runtime.context or {}).get("max_repair_rounds", MAX_REPAIR_ROUNDS)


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
    return {"predictions": predictions, "first_predictions": dict(predictions), "model": model}


async def validate(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Check the current answers against the grid's own constraints."""
    puzzle = load_puzzle(state.puzzle_id)
    result = validate_predictions(puzzle, state.predictions)
    return {
        "invalid": [
            {
                "key": i.key,
                "reason": i.reason,
                "predicted": i.predicted,
                "expected_length": i.expected_length,
            }
            for i in result.invalid
        ],
        # Cell tuples are not JSON keys; store as "r,c" so state stays portable.
        "confirmed": {f"{r},{c}": letter for (r, c), letter in result.confirmed.items()},
    }


async def repair(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Re-ask the model for just the answers that failed validation."""
    from agent.validate import Invalid

    puzzle = load_puzzle(state.puzzle_id)
    invalid = [
        Invalid(i["key"], i["reason"], i["predicted"], i["expected_length"])
        for i in state.invalid
    ]
    confirmed = {
        (int(k.split(",")[0]), int(k.split(",")[1])): v for k, v in state.confirmed.items()
    }

    revised = await repair_puzzle(
        puzzle, invalid, confirmed, model=_model_for(runtime, state)
    )
    return {
        "predictions": {**state.predictions, **revised},
        "repair_rounds": state.repair_rounds + 1,
    }


def needs_repair(state: State, runtime: Runtime[Context]) -> Literal["repair", "score"]:
    """Route back to repair while answers still fail and rounds remain."""
    if state.invalid and state.repair_rounds < _max_rounds(runtime):
        return "repair"
    return "score"


async def score(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Grade the predictions against ground truth, before and after repair."""
    puzzle = load_puzzle(state.puzzle_id)
    return {
        "score": score_puzzle(puzzle, state.predictions),
        "score_pre_repair": score_puzzle(puzzle, state.first_predictions),
        "repair_rounds": state.repair_rounds,
    }


graph = (
    StateGraph(State, context_schema=Context)
    .add_node(solve)
    .add_node(validate)
    .add_node(repair)
    .add_node(score)
    .add_edge("__start__", "solve")
    .add_edge("solve", "validate")
    .add_conditional_edges("validate", needs_repair, ["repair", "score"])
    .add_edge("repair", "validate")
    .compile(name="Crossword Eval")
)
