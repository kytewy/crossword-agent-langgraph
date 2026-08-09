"""Crossword eval graph: solve, validate, then candidate-pool repair.

    START -> solve -> validate ──invalid & rounds left──> propose ──contested──> arbitrate
                        │  ▲                                 │ (none contested)      │
                        │  └─────────────────────────────────┴───────────────────────┘
                        └──clean or capped──> score -> END

Repair works on candidate pools: `propose` asks the model for up to 10 options
per failing slot (generation is the model's strength), a mechanical filter
deletes what is provably wrong -- wrong length, already invalidated, or
contradicting a validated crosser -- and commits what is certain (a single
survivor, or the unique pair that agrees at a shared cell). Only genuinely
contested slots cost a second call. Exclusion of invalidated answers is
mechanical because asking the model to avoid repeats was measured to fail.

Validation never sees ground truth, so the loop is legal inside the eval.
Every pool, filter verdict, and commit decision is recorded in `trace` and
persisted by the runner -- each node is also its own LangSmith span.

Input is a puzzle id; the graph loads it from the corpus so callers (Studio,
the API, the batch runner) only pass a short string.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Literal

from langgraph.graph import StateGraph
from langgraph.runtime import Runtime
from typing_extensions import TypedDict

from agent.candidates import filter_pool, mechanical_commits
from agent.lexicon import get_lexicon
from agent.puzzle import load_puzzle
from agent.score import score_puzzle
from agent.solve import (
    DEFAULT_MODEL,
    arbitrate_cells,
    propose_candidates,
    solve_puzzle,
)
from agent.tracing import annotate_current_run
from agent.validate import Violation, working_letters
from agent.validate import validate as validate_predictions

MAX_REPAIR_ROUNDS = 2


class Context(TypedDict, total=False):
    """Runtime knobs, settable per run or per assistant."""

    model: str
    max_repair_rounds: int


@dataclass
class State:
    """Graph state: a puzzle id in, predictions, pools, and a score out."""

    puzzle_id: str = ""
    model: str = ""
    predictions: Dict[str, str] = field(default_factory=dict)
    # Snapshot of the first attempt, kept so the report can show what the repair
    # loop actually bought rather than only the final number.
    first_predictions: Dict[str, str] = field(default_factory=dict)
    # Predictions after the initial solve and after each repair round.
    snapshots: List[Dict[str, str]] = field(default_factory=list)
    invalid: List[Dict[str, Any]] = field(default_factory=list)
    # Every answer that has ever failed validation, per slot. Candidates
    # matching these are deleted mechanically -- never merely discouraged.
    tried: Dict[str, List[str]] = field(default_factory=dict)
    contested: List[str] = field(default_factory=list)
    # Per-round record of pools, filter verdicts, commits, and arbitrations.
    trace: List[Dict[str, Any]] = field(default_factory=list)
    repair_rounds: int = 0
    arbitration_calls: int = 0
    score: Dict[str, Any] | None = None
    score_pre_repair: Dict[str, Any] | None = None
    round_scores: List[float] = field(default_factory=list)


def _model_for(runtime: Runtime[Context], state: State) -> str:
    """Resolve the model id from state, then runtime context, then the default."""
    return state.model or (runtime.context or {}).get("model") or DEFAULT_MODEL


def _max_rounds(runtime: Runtime[Context]) -> int:
    """Resolve the repair round cap."""
    return (runtime.context or {}).get("max_repair_rounds", MAX_REPAIR_ROUNDS)


def _violations(state: State) -> List[Violation]:
    """Rebuild Violation objects from the serialized state."""
    return [
        Violation(i["key"], i["reason"], i["predicted"], i["expected_length"])
        for i in state.invalid
    ]


async def solve(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Run the solver over the puzzle named in state."""
    if not state.puzzle_id:
        raise ValueError("puzzle_id is required, e.g. {'puzzle_id': 'easy__animals__000'}")

    puzzle = load_puzzle(state.puzzle_id)
    model = _model_for(runtime, state)

    # Tag the trace for runs that did not come from the batch runner (Studio,
    # the raw API), which cannot know the slices until the puzzle is loaded.
    annotate_current_run(puzzle, model)

    predictions = await solve_puzzle(puzzle, model=model)
    return {
        "predictions": predictions,
        "first_predictions": dict(predictions),
        "snapshots": [dict(predictions)],
        "model": model,
    }


async def validate(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Check the current answers against the grid's own constraints.

    Also accumulates `tried`: every prediction that fails here is recorded for
    its slot, so later candidate pools can delete it mechanically.
    """
    puzzle = load_puzzle(state.puzzle_id)
    result = validate_predictions(puzzle, state.predictions)

    # Ban only answers that are provably wrong IN THEMSELVES (wrong length).
    # A crossing conflict flags both sides but condemns the pair, not either
    # word -- banning conflict participants would ban the correct answer on
    # the innocent side, permanently.
    tried = {k: list(v) for k, v in state.tried.items()}
    for violation in result.invalid:
        entry = puzzle.entry(violation.key)
        if not violation.predicted or entry is None:
            continue
        if len(violation.predicted) != entry.length:
            slot = tried.setdefault(violation.key, [])
            if violation.predicted not in slot:
                slot.append(violation.predicted)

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
        "tried": tried,
    }


async def propose(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Expand candidates for failing slots, filter, and commit what is certain."""
    puzzle = load_puzzle(state.puzzle_id)
    result = validate_predictions(puzzle, state.predictions)
    letters = working_letters(puzzle, state.predictions, result)
    lexicon = get_lexicon()

    proposals = await propose_candidates(
        puzzle, result.invalid, letters, state.tried, model=_model_for(runtime, state)
    )

    pools = {}
    for violation in result.invalid:
        entry = puzzle.entry(violation.key)
        if entry is None:
            continue
        pools[violation.key] = filter_pool(
            entry,
            proposals.get(violation.key, []),
            state.tried.get(violation.key, []),
            letters,
            lexicon,
        )

    commits, contested = mechanical_commits(puzzle, pools)
    predictions = {**state.predictions, **commits}

    trace_round = {
        "round": state.repair_rounds + 1,
        "pools": {k: [asdict(c) for c in p.candidates] for k, p in pools.items()},
        "committed": {k: {"answer": v, "mechanism": "mechanical"} for k, v in commits.items()},
        "contested": list(contested),
    }

    return {
        "predictions": predictions,
        "contested": contested,
        "trace": [*state.trace, trace_round],
        # Pools travel via trace; arbitrate rebuilds them from there.
        "repair_rounds": state.repair_rounds + 1,
        "snapshots": [*state.snapshots, dict(predictions)],
    }


async def arbitrate(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Ask the model to settle the slots the machine could not."""
    from agent.candidates import KEPT, Candidate, Pool

    puzzle = load_puzzle(state.puzzle_id)
    result = validate_predictions(puzzle, state.predictions)
    letters = working_letters(puzzle, state.predictions, result)

    # Rebuild the round's pools from the trace written by propose.
    last = state.trace[-1] if state.trace else {"pools": {}}
    pools: Dict[str, Pool] = {}
    for key in state.contested:
        cands = [Candidate(**c) for c in last["pools"].get(key, [])]
        pools[key] = Pool(key=key, candidates=cands)

    decided = await arbitrate_cells(
        puzzle, state.contested, pools, letters, model=_model_for(runtime, state)
    )
    predictions = {**state.predictions, **decided}

    trace = [t.copy() for t in state.trace]
    if trace:
        trace[-1] = {
            **trace[-1],
            "arbitrated": {
                k: {
                    "answer": v,
                    "from_pool": any(
                        c.answer == v and c.status == KEPT
                        for c in pools.get(k, Pool(key=k)).candidates
                    ),
                }
                for k, v in decided.items()
            },
        }

    snapshots = [*state.snapshots]
    if snapshots:
        snapshots[-1] = dict(predictions)

    return {
        "predictions": predictions,
        "snapshots": snapshots,
        "trace": trace,
        "contested": [],
        "arbitration_calls": state.arbitration_calls + 1,
    }


def needs_repair(state: State, runtime: Runtime[Context]) -> Literal["propose", "score"]:
    """Route back into repair while answers still fail and rounds remain."""
    if state.invalid and state.repair_rounds < _max_rounds(runtime):
        return "propose"
    return "score"


def needs_arbitration(state: State, runtime: Runtime[Context]) -> Literal["arbitrate", "validate"]:
    """Route to arbitration only when the machine left slots contested."""
    return "arbitrate" if state.contested else "validate"


async def score(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Grade the predictions against ground truth, before and after repair."""
    puzzle = load_puzzle(state.puzzle_id)
    return {
        "score": score_puzzle(puzzle, state.predictions),
        "score_pre_repair": score_puzzle(puzzle, state.first_predictions),
        # One score per snapshot, so the report can attribute gain per round.
        "round_scores": [
            score_puzzle(puzzle, snap)["exact_match"] for snap in state.snapshots
        ],
        "repair_rounds": state.repair_rounds,
    }


graph = (
    StateGraph(State, context_schema=Context)
    .add_node(solve)
    .add_node(validate)
    .add_node(propose)
    .add_node(arbitrate)
    .add_node(score)
    .add_edge("__start__", "solve")
    .add_edge("solve", "validate")
    .add_conditional_edges("validate", needs_repair, ["propose", "score"])
    .add_conditional_edges("propose", needs_arbitration, ["arbitrate", "validate"])
    .add_edge("arbitrate", "validate")
    .compile(name="Crossword Eval")
)
