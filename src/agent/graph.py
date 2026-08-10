"""Crossword eval graph: solve, validate, then candidate-pool repair.

    START -> solve -> check_answers ──violations & rounds left──> propose_candidates
                        │  ▲                                          │ (contested)
                        │  └──────(none contested)──────┬─── arbitrate_conflicts
                        │  ▲────────────────────────────┘
                        └──clean or capped──> grade -> END

Repair works on candidate pools: `propose_candidates` asks the model for up to
10 options per failing slot (generation is the model's strength), a mechanical filter
deletes what is provably wrong -- wrong length, already invalidated, or
contradicting a validated crosser -- and commits what is certain (a single
survivor, or the unique pair that agrees at a shared cell). Only genuinely
contested slots cost a second call. Exclusion of invalidated answers is
mechanical because asking the model to avoid repeats was measured to fail.
With `solve_alternates` set, the initial solve lists ranked fallbacks per slot
and those seed the pools, so the propose call goes out only for slots the
seeds missed.

Validation never sees ground truth, so the loop is legal inside the eval.
Every pool, filter verdict, and commit decision is recorded in `repair_log` and
persisted by the runner -- each node is also its own LangSmith span.

Input is a puzzle id; the graph loads it from the corpus so callers (Studio,
the API, the batch runner) only pass a short string.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal

from langgraph.graph import StateGraph
from langgraph.runtime import Runtime
from typing_extensions import TypedDict

from agent import llm
from agent.domain.candidates import Candidate, Pool, filter_pool, mechanical_commits
from agent.domain.lexicon import get_lexicon
from agent.domain.puzzle import load_puzzle
from agent.domain.score import score_puzzle
from agent.domain.validate import validate, working_letters
from agent.tracing import annotate_current_run, span

MAX_REPAIR_ROUNDS = 2


class Context(TypedDict, total=False):
    """Runtime knobs, settable per run or per assistant."""

    model: str
    max_repair_rounds: int
    # Candidates-first solve: ask the initial call for up to N ranked answers
    # per slot and seed repair pools from them. 0 keeps the single-answer solve.
    solve_alternates: int


@dataclass
class State:
    """Graph state: a puzzle id in, answers, pools, and a score out."""

    puzzle_id: str = ""
    model: str = ""
    answers: Dict[str, str] = field(default_factory=dict)
    # Predictions after the initial solve and after each repair round. The
    # first snapshot is the pre-repair attempt, graded separately so the report
    # can show what the repair loop actually bought.
    answers_by_round: List[Dict[str, str]] = field(default_factory=list)
    violations: List[Dict[str, Any]] = field(default_factory=list)
    # Every answer that has ever failed validation, per slot. Candidates
    # matching these are deleted mechanically -- never merely discouraged.
    ruled_out: Dict[str, List[str]] = field(default_factory=dict)
    # Ranked fallbacks from a candidates-first solve, per slot, as
    # [answer, confidence] pairs. They seed repair pools, so a propose call
    # happens only for slots whose seeds all failed the filter.
    alternates: Dict[str, List[List[str]]] = field(default_factory=dict)
    solve_alternates: int = 0
    contested: List[str] = field(default_factory=list)
    # Per-round record of pools, filter verdicts, commits, and arbitrations.
    repair_log: List[Dict[str, Any]] = field(default_factory=list)
    repair_rounds: int = 0
    propose_calls: int = 0
    arbitration_calls: int = 0
    score: Dict[str, Any] | None = None
    # Flat "A1: MOUSE ✓ / D2: MARTEN ✗ expected STOAT" map for reading in Studio.
    entry_results: Dict[str, str] = field(default_factory=dict)
    initial_score: Dict[str, Any] | None = None
    scores_by_round: List[float] = field(default_factory=list)


def _model_for(runtime: Runtime[Context], state: State) -> str:
    """Resolve the model id from state, then runtime context, then the default."""
    return state.model or (runtime.context or {}).get("model") or llm.DEFAULT_MODEL


def _max_rounds(runtime: Runtime[Context]) -> int:
    """Resolve the repair round cap."""
    return (runtime.context or {}).get("max_repair_rounds", MAX_REPAIR_ROUNDS)


def _alternates_for(runtime: Runtime[Context], state: State) -> int:
    """Resolve candidates-per-slot for the solve; 0 means one answer per slot."""
    return state.solve_alternates or (runtime.context or {}).get("solve_alternates", 0)


async def solve(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Run the solver over the puzzle named in state."""
    if not state.puzzle_id:
        raise ValueError("puzzle_id is required, e.g. {'puzzle_id': 'easy__animals__000'}")

    puzzle = load_puzzle(state.puzzle_id)
    model = _model_for(runtime, state)

    # Tag the LangSmith trace for runs that did not come from the batch runner
    # (Studio, the raw API), which cannot know the slices until the puzzle loads.
    annotate_current_run(puzzle, model)

    per_slot = _alternates_for(runtime, state)
    if per_slot:
        answers, alternates = await llm.solve_with_candidates(puzzle, per_slot, model=model)
    else:
        answers, alternates = await llm.solve_puzzle(puzzle, model=model), {}
    return {
        "answers": answers,
        "answers_by_round": [dict(answers)],
        "model": model,
        "alternates": {k: [list(c) for c in v] for k, v in alternates.items()},
        # A Studio thread reuses state across invocations; solve is the entry
        # point, so it clears the previous run's leftovers -- a stale ruled_out
        # would mechanically delete legitimate candidates in this run.
        "violations": [],
        "ruled_out": {},
        "contested": [],
        "repair_log": [],
        "repair_rounds": 0,
        "propose_calls": 0,
        "arbitration_calls": 0,
        "score": None,
        "initial_score": None,
        "entry_results": {},
        "scores_by_round": [],
    }


async def check_answers(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Check the current answers against the grid's own constraints.

    Also accumulates `ruled_out`: every prediction that fails here is recorded for
    its slot, so later candidate pools can delete it mechanically.
    """
    puzzle = load_puzzle(state.puzzle_id)
    result = validate(puzzle, state.answers)

    # Ban only answers that are provably wrong IN THEMSELVES (wrong length).
    # A crossing conflict flags both sides but condemns the pair, not either
    # word -- banning conflict participants could ban the correct answer on
    # the innocent side, permanently.
    ruled_out = {k: list(v) for k, v in state.ruled_out.items()}
    for violation in result.invalid:
        entry = puzzle.entry(violation.key)
        if not violation.predicted or entry is None:
            continue
        if len(violation.predicted) != entry.length:
            slot = ruled_out.setdefault(violation.key, [])
            if violation.predicted not in slot:
                slot.append(violation.predicted)

    return {
        "violations": [
            {
                "key": i.key,
                "reason": i.reason,
                "predicted": i.predicted,
                "expected_length": i.expected_length,
            }
            for i in result.invalid
        ],
        "ruled_out": ruled_out,
    }


def _build_pools(puzzle, violations, proposals, ruled_out, letters):
    """Filter every failing slot's proposals into ranked pools.

    Runs via asyncio.to_thread: the first call loads the 234k-word lexicon and
    wordfreq's frequency tables from disk, and `langgraph dev` (correctly)
    rejects blocking I/O on the event loop.
    """
    lexicon = get_lexicon()
    pools = {}
    for violation in violations:
        entry = puzzle.entry(violation.key)
        if entry is None:
            continue
        pools[violation.key] = filter_pool(
            entry,
            proposals.get(violation.key, []),
            ruled_out.get(violation.key, []),
            letters,
            lexicon,
        )
    return pools


def _round_log(state, pools, commits, contested, needing) -> Dict[str, Any]:
    """Record one repair round: pools, filter verdicts, commits, contested slots.

    `committed` holds the machine's commits as a plain `{slot: answer}` map;
    model-chosen answers are logged separately under `arbitrated`.
    """
    return {
        "round": state.repair_rounds + 1,
        "pools": {k: [c.to_log() for c in p.candidates] for k, p in pools.items()},
        "committed": dict(commits),
        "contested": list(contested),
        # Which slots needed a model call after seeding, for the trace.
        "proposed": sorted(v.key for v in needing),
    }


def _viable_answers(pools: Dict[str, Pool]) -> Dict[str, List[str]]:
    """Map each pool to its surviving answers, for trace spans."""
    return {k: [c.answer for c in p.viable] for k, p in pools.items()}


async def _repropose(puzzle, needing, letters, state: State, model: str) -> Dict[str, Pool]:
    """Ask the model about slots whose seeds all failed, and re-filter them.

    Seeds stay in the merged proposal list: a crossing conflict condemns a pair
    rather than a word, so an original answer remains legitimate for its slot.
    """
    proposals = await llm.propose_candidates(
        puzzle, needing, letters, state.ruled_out, model=model
    )
    merged = {
        v.key: [*state.alternates.get(v.key, []), *proposals.get(v.key, [])]
        for v in needing
    }
    with span("refilter_pools", {"slots": sorted(merged)}) as rt:
        pools = await asyncio.to_thread(
            _build_pools, puzzle, needing, merged, state.ruled_out, letters
        )
        if rt:
            rt.end(outputs={"viable": _viable_answers(pools)})
    return pools


async def _filtered_pools(puzzle, result, state: State, letters):
    """Build the seeded pools inside a trace span; return `(pools, needing)`."""
    with span("filter_pools", {"failing": [v.key for v in result.invalid]}) as rt:
        pools = await asyncio.to_thread(
            _build_pools, puzzle, result.invalid, state.alternates, state.ruled_out, letters
        )
        needing = [v for v in result.invalid if v.key in pools and not pools[v.key].viable]
        if rt:
            rt.end(
                outputs={
                    "viable": _viable_answers(pools),
                    "needs_propose": [v.key for v in needing],
                }
            )
    return pools, needing


def _certain_commits(puzzle, pools: Dict[str, Pool]):
    """Run the mechanical commits inside a trace span."""
    with span("mechanical_commits") as rt:
        commits, contested = mechanical_commits(puzzle, pools)
        if rt:
            rt.end(outputs={"committed": commits, "contested": contested})
    return commits, contested


async def propose_candidates(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Expand candidates for failing slots, filter, and commit what is certain.

    Solve-time alternates seed the pools first; the propose call goes out only
    for slots whose seeds all failed the filter. With alternates off the seeded
    pools are empty, so every failing slot is proposed for -- the original flow.
    """
    puzzle = load_puzzle(state.puzzle_id)
    result = validate(puzzle, state.answers)
    letters = working_letters(puzzle, state.answers, result)

    pools, needing = await _filtered_pools(puzzle, result, state, letters)
    if needing:
        pools.update(
            await _repropose(puzzle, needing, letters, state, _model_for(runtime, state))
        )

    commits, contested = _certain_commits(puzzle, pools)
    answers = {**state.answers, **commits}

    return {
        "answers": answers,
        "contested": contested,
        "repair_log": [*state.repair_log, _round_log(state, pools, commits, contested, needing)],
        # Pools travel via repair_log; arbitrate rebuilds them from there.
        "repair_rounds": state.repair_rounds + 1,
        "propose_calls": state.propose_calls + (1 if needing else 0),
        "answers_by_round": [*state.answers_by_round, dict(answers)],
    }


def _pools_from_log(state: State) -> Dict[str, Pool]:
    """Rebuild the contested pools from the repair_log written by propose.

    Pools travel via the log rather than as objects because graph state must
    stay JSON-serializable.
    """
    last = state.repair_log[-1] if state.repair_log else {"pools": {}}
    pools: Dict[str, Pool] = {}
    for key in state.contested:
        cands = [Candidate.from_log(c) for c in last["pools"].get(key, [])]
        pools[key] = Pool(key=key, candidates=cands)
    return pools


def _log_arbitration(
    repair_log: List[Dict[str, Any]], decided: Dict[str, str], pools: Dict[str, Pool]
) -> List[Dict[str, Any]]:
    """Copy the log and annotate its last round with the arbitration outcomes."""
    log = [t.copy() for t in repair_log]
    if log:
        log[-1] = {
            **log[-1],
            "arbitrated": {
                # decided keys are a subset of contested, so each has a pool.
                k: {
                    "answer": v,
                    "from_pool": any(c.answer == v for c in pools[k].viable),
                }
                for k, v in decided.items()
            },
        }
    return log


async def arbitrate_conflicts(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Ask the model to settle the slots the machine could not."""
    puzzle = load_puzzle(state.puzzle_id)
    result = validate(puzzle, state.answers)
    letters = working_letters(puzzle, state.answers, result)

    pools = _pools_from_log(state)
    decided = await llm.arbitrate_cells(
        puzzle, state.contested, pools, letters, model=_model_for(runtime, state)
    )
    answers = {**state.answers, **decided}
    repair_log = _log_arbitration(state.repair_log, decided, pools)

    answers_by_round = [*state.answers_by_round]
    if answers_by_round:
        answers_by_round[-1] = dict(answers)

    return {
        "answers": answers,
        "answers_by_round": answers_by_round,
        "repair_log": repair_log,
        "contested": [],
        "arbitration_calls": state.arbitration_calls + 1,
    }


def needs_repair(
    state: State, runtime: Runtime[Context]
) -> Literal["propose_candidates", "grade"]:
    """Route back into repair while answers still fail and rounds remain."""
    if state.violations and state.repair_rounds < _max_rounds(runtime):
        return "propose_candidates"
    return "grade"


def needs_arbitration(
    state: State, runtime: Runtime[Context]
) -> Literal["arbitrate_conflicts", "check_answers"]:
    """Route to arbitration only when the machine left slots contested."""
    return "arbitrate_conflicts" if state.contested else "check_answers"


async def grade(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Grade the answers against ground truth, before and after repair."""
    puzzle = load_puzzle(state.puzzle_id)
    final = score_puzzle(puzzle, state.answers)
    return {
        "score": final,
        # Human-scannable per-entry results for Studio; score.per_entry stays
        # the machine-read source for the runner and results.json.
        "entry_results": {
            key: (
                f"{e['predicted']} ✓"
                if e["correct"]
                else f"{e['predicted'] or '(blank)'} ✗ expected {e['expected']}"
            )
            for key, e in final["per_entry"].items()
        },
        "initial_score": score_puzzle(
            puzzle, state.answers_by_round[0] if state.answers_by_round else {}
        ),
        # One score per snapshot, so the report can attribute gain per round.
        "scores_by_round": [
            score_puzzle(puzzle, snap)["exact_match"] for snap in state.answers_by_round
        ],
        "repair_rounds": state.repair_rounds,
    }


graph = (
    StateGraph(State, context_schema=Context)
    .add_node("solve", solve)
    .add_node("check_answers", check_answers)
    .add_node("propose_candidates", propose_candidates)
    .add_node("arbitrate_conflicts", arbitrate_conflicts)
    .add_node("grade", grade)
    .add_edge("__start__", "solve")
    .add_edge("solve", "check_answers")
    .add_conditional_edges("check_answers", needs_repair, ["propose_candidates", "grade"])
    .add_conditional_edges(
        "propose_candidates", needs_arbitration, ["arbitrate_conflicts", "check_answers"]
    )
    .add_edge("arbitrate_conflicts", "check_answers")
    .compile(name="Crossword Eval")
)
