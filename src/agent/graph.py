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

Validation never sees ground truth, so the loop is legal inside the eval.
Every pool, filter verdict, and commit decision is recorded in `repair_log` and
persisted by the runner -- each node is also its own LangSmith span.

Input is a puzzle id; the graph loads it from the corpus so callers (Studio,
the API, the batch runner) only pass a short string.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal

from langgraph.graph import StateGraph
from langgraph.runtime import Runtime
from typing_extensions import TypedDict

from agent import llm
from agent.domain.candidates import Candidate, Pool, build_pool, mechanical_commits
from agent.domain.failures import classify_failures
from agent.domain.lexicon import get_lexicon
from agent.domain.puzzle import load_puzzle
from agent.domain.score import count_flips, normalize, score_puzzle
from agent.domain.validate import entry_pattern, known_letters, validate
from agent.tracing import annotate_current_run, span

MAX_REPAIR_ROUNDS = 2


class Context(TypedDict, total=False):
    """Runtime knobs, settable per run or per assistant."""

    model: str
    max_repair_rounds: int
    # Model for the arbitration call only; falls back to `model`.
    arbitrate_model: str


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
    contested: List[str] = field(default_factory=list)
    # Per-round record of pools, filter verdicts, commits, and arbitrations.
    repair_log: List[Dict[str, Any]] = field(default_factory=list)
    repair_rounds: int = 0
    arbitration_calls: int = 0
    score: Dict[str, Any] | None = None
    # Flat "A1: MOUSE ✓ / D2: MARTEN ✗ expected STOAT" map for reading in Studio.
    entry_results: Dict[str, str] = field(default_factory=dict)
    initial_score: Dict[str, Any] | None = None
    # The report's repair-gain block, per puzzle: pre/post exact-match, gain,
    # fixed/broken counts, and failure-mode counts over the final wrong entries.
    repair_summary: Dict[str, Any] = field(default_factory=dict)
    scores_by_round: List[float] = field(default_factory=list)


def _model_for(runtime: Runtime[Context], state: State) -> str:
    """Resolve the model id from state, then runtime context, then the default."""
    return state.model or (runtime.context or {}).get("model") or llm.DEFAULT_MODEL


def _arbitrate_model_for(runtime: Runtime[Context], state: State) -> str:
    """Resolve the arbitration model: its own knob, else the run model.

    Arbitration is a small, self-contained judgment over few candidates --
    the one call site where a reasoning-tier model can be paid for without
    repricing the whole sweep (~45 calls, compact prompts).
    """
    return (runtime.context or {}).get("arbitrate_model") or _model_for(runtime, state)


def _max_rounds(runtime: Runtime[Context]) -> int:
    """Resolve the repair round cap."""
    return (runtime.context or {}).get("max_repair_rounds", MAX_REPAIR_ROUNDS)


async def solve(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Run the solver over the puzzle named in state."""
    if not state.puzzle_id:
        raise ValueError("puzzle_id is required, e.g. {'puzzle_id': 'easy__animals__000'}")

    puzzle = load_puzzle(state.puzzle_id)
    model = _model_for(runtime, state)

    # Tag the LangSmith trace for runs that did not come from the batch runner
    # (Studio, the raw API), which cannot know the slices until the puzzle loads.
    annotate_current_run(puzzle, model)

    answers = await llm.solve_puzzle(puzzle, model=model)
    return {
        "answers": answers,
        "answers_by_round": [dict(answers)],
        "model": model,
        # A Studio thread reuses state across invocations; solve is the entry
        # point, so it clears the previous run's leftovers -- a stale ruled_out
        # would mechanically delete legitimate candidates in this run.
        "violations": [],
        "ruled_out": {},
        "contested": [],
        "repair_log": [],
        "repair_rounds": 0,
        "arbitration_calls": 0,
        "score": None,
        "initial_score": None,
        "entry_results": {},
        "repair_summary": {},
        "scores_by_round": [],
    }


async def check_answers(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Check the current answers against the grid's own constraints.

    Also grows `ruled_out`, the run's ban memory: each wrong-length answer is
    recorded for its slot, so later candidate pools delete it mechanically.
    """
    puzzle = load_puzzle(state.puzzle_id)
    with span("grid_check", {"round": state.repair_rounds}) as rt:
        result = validate(puzzle, state.answers)

        # ruled_out is the run's ban memory. Start from what earlier rounds
        # disproved (copied -- state must not be mutated in place), then add
        # what this round proved wrong; Violation.provably_wrong says what counts.
        ruled_out = {k: list(v) for k, v in state.ruled_out.items()}
        newly_banned: Dict[str, List[str]] = {}
        for violation in result.invalid:
            if not violation.provably_wrong:
                continue
            slot = ruled_out.setdefault(violation.key, [])
            if violation.predicted not in slot:
                slot.append(violation.predicted)
                newly_banned.setdefault(violation.key, []).append(violation.predicted)
        if rt:
            rt.end(
                outputs={
                    "violations_by_kind": _kind_counts(result.invalid),
                    "newly_banned": newly_banned,
                }
            )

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


def _kind_counts(invalid) -> Dict[str, int]:
    """Count violations by kind, for the grid_check trace span."""
    counts = {"no_answer": 0, "wrong_length": 0, "crossing": 0}
    for violation in invalid:
        if not violation.predicted:
            counts["no_answer"] += 1
        elif violation.provably_wrong:
            counts["wrong_length"] += 1
        else:
            counts["crossing"] += 1
    return counts


def _build_pools(puzzle, violations, proposals, ruled_out, letters):
    """Filter every failing slot's proposals into ranked pools.

    Example -- slot A1 (len 3), crossers pin C at position 0:
        proposals["A1"] = [("CAT", "high"), ("BAT", "high"), ("CATS", "low")]
        ruled_out["A1"] = ["CATS"]
    -> pools["A1"]:
        CAT   kept             (right length, matches C _ _)
        BAT   deleted_pattern  (position 0 must be C)
        CATS  deleted_tried    (already invalidated; checked before length)
    -> pools["A1"].viable == [CAT]  -> a single survivor, committed mechanically.

    Runs via asyncio.to_thread: the first call loads the 234k-word lexicon and
    wordfreq's frequency tables from disk, and `langgraph dev` (correctly)
    rejects blocking I/O on the event loop.
    """
    # The lexicon never vetoes a candidate -- it supplies the two rank signals
    # (is it a real word? how common?) that order the survivors. It is fetched
    # here, once for the whole batch, because the first get_lexicon() call is a
    # slow disk load (the reason this runs in a thread) and passing it down
    # keeps build_pool free of I/O.
    lexicon = get_lexicon()
    pools = {}
    for violation in violations:
        entry = puzzle.entry(violation.key)
        if entry is None:
            continue
        # One span per slot: its output is the judged candidate table, the
        # lexicon signals included -- the trace of the machine's reasoning.
        with span(f"build_pool:{violation.key}") as rt:
            pools[violation.key] = build_pool(
                entry,
                proposals.get(violation.key, []),
                ruled_out.get(violation.key, []),
                letters,
                lexicon,
            )
            if rt:
                rt.end(outputs={"candidates": _pool_table(pools[violation.key])})
    return pools


# Eval 11 relaxed the cap from 6 (fetch 12): rank analysis of the kept Eval 10
# sweeps showed truths sitting at ranks 7-11 of the pattern-fitted list.
MAX_SUGGESTIONS_PER_SLOT = 10


def _pattern_words(lexicon, entry, pattern: str, ruled_out) -> List[str]:
    """Frequency-ranked lexicon words fitting the pattern, minus banned answers."""
    banned = {normalize(b) for b in ruled_out}
    words = [
        w for w in lexicon.candidates(entry.length, pattern, limit=24) if w not in banned
    ]
    return words[:MAX_SUGGESTIONS_PER_SLOT]


def _lexicon_suggestions(puzzle, violations, ruled_out, letters) -> Dict[str, List[str]]:
    """Real pattern-fitting words to offer in the propose prompt, per slot.

    Only slots with at least one pinned crossing letter get a list -- a
    length-only list is thousands of words of noise. The offer is material,
    not a gate: 17.6% of true answers are missing from the lexicon, so the
    prompt wording must never read as a closed set. Runs via asyncio.to_thread
    for the same lexicon disk load that threads _build_pools.
    """
    lexicon = get_lexicon()
    offers: Dict[str, List[str]] = {}
    for violation in violations:
        entry = puzzle.entry(violation.key)
        if entry is None:
            continue
        pattern = "".join(entry_pattern(entry, letters, unknown="_"))
        if pattern == "_" * len(pattern):
            continue
        words = _pattern_words(lexicon, entry, pattern, ruled_out.get(violation.key, []))
        if words:
            offers[violation.key] = words
    return offers


def _pool_table(pool: Pool) -> List[Dict[str, Any]]:
    """List a pool's candidates with verdicts and rank signals, for trace spans."""
    return [
        {
            "answer": c.answer,
            "confidence": c.confidence,
            "verdict": c.status,
            "reason": c.reason,
            "in_lexicon": c.in_lexicon,
            "frequency": c.frequency,
        }
        for c in pool.candidates
    ]


def _round_log(state, pools, commits, contested, offered) -> Dict[str, Any]:
    """Record one repair round: pools, filter verdicts, commits, contested slots.

    `committed` holds the machine's commits as a plain `{slot: answer}` map;
    model-chosen answers are logged separately under `arbitrated`. `offered`
    keeps the lexicon words shown in the propose prompt, so the trace shows
    what material the model was handed.
    """
    return {
        "round": state.repair_rounds + 1,
        "pools": {k: [c.to_log() for c in p.candidates] for k, p in pools.items()},
        "committed": dict(commits),
        "contested": list(contested),
        "offered": dict(offered),
    }


def _viable_answers(pools: Dict[str, Pool]) -> Dict[str, List[str]]:
    """Map each pool to its surviving answers, for trace spans."""
    return {k: [c.answer for c in p.viable] for k, p in pools.items()}


def _non_word_survivors(pools: Dict[str, Pool]) -> List[str]:
    """List surviving answers the lexicon does not know -- hallucination watch."""
    return [c.answer for p in pools.values() for c in p.viable if not c.in_lexicon]


def _certain_commits(puzzle, pools: Dict[str, Pool]):
    """Run the mechanical commits inside a trace span naming each rule used."""
    with span("mechanical_commits") as rt:
        commits, contested = mechanical_commits(puzzle, pools)
        if rt:
            singles = {k for k, p in pools.items() if len(p.viable) == 1}
            rt.end(
                outputs={
                    "committed": commits,
                    "mechanism": {
                        k: ("single_survivor" if k in singles else "unique_pair")
                        for k in commits
                    },
                    "contested": contested,
                }
            )
    return commits, contested


async def propose_candidates(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Expand candidates for failing slots, filter, and commit what is certain.

    The model proposes wide for every failing slot; the mechanical filter
    deletes what is provably wrong and commits the certain cases; only the
    rest go on to arbitration.
    """
    puzzle = load_puzzle(state.puzzle_id)
    result = validate(puzzle, state.answers)
    # Cells locked by validated answers; failing slots must fit around them.
    known = known_letters(puzzle, state.answers, result)

    # Real words fitting each slot's pinned letters, offered in the prompt as
    # material for the model's generation -- never enforced as a closed set.
    offered = await asyncio.to_thread(
        _lexicon_suggestions, puzzle, result.invalid, state.ruled_out, known
    )

    # Both sides of a crossing conflict get proposals -- the grid cannot tell
    # which is wrong, and the innocent answer is not banned, so it can win.
    # (Traced as the named "propose" LLM span; ask_structured sets run_name.)
    proposals = await llm.propose_candidates(
        puzzle,
        result.invalid,
        known,
        state.ruled_out,
        offered=offered,
        model=_model_for(runtime, state),
    )
    # One Pool per failing slot: each proposal gets a verdict, survivors are
    # ranked -- rules in domain/candidates.py.
    with span(
        "filter_pools",
        {"round": state.repair_rounds + 1, "failing": [v.key for v in result.invalid]},
    ) as rt:
        pools = await asyncio.to_thread(
            _build_pools, puzzle, result.invalid, proposals, state.ruled_out, known
        )
        if rt:
            rt.end(
                outputs={
                    "viable": _viable_answers(pools),
                    "non_word_survivors": _non_word_survivors(pools),
                }
            )

    # commits: slots the machine settled with certainty, merged in now.
    # contested: still ambiguous -> routed to arbitrate_conflicts.
    commits, contested = _certain_commits(puzzle, pools)
    answers = {**state.answers, **commits}

    return {
        "answers": answers,
        "contested": contested,
        "repair_log": [
            *state.repair_log,
            _round_log(state, pools, commits, contested, offered),
        ],
        "repair_rounds": state.repair_rounds + 1,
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
    # Cells locked by validated answers; the arbitration prompt shows them.
    known = known_letters(puzzle, state.answers, result)

    pools = _pools_from_log(state)

    # The model chooses among the survivors (or overrides with a better fit)
    # for slots the machine could not settle; unasked slots are dropped.
    decided = await llm.arbitrate_cells(
        puzzle, state.contested, pools, known, model=_arbitrate_model_for(runtime, state)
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


def _repair_summary(puzzle, final, initial, rounds) -> Dict[str, Any]:
    """Build the per-puzzle version of the report's repair-gain block.

    The eval side reads these numbers rather than recomputing them; the shared
    counters live in domain.score and domain.failures.
    """
    return {
        "pre_repair_exact_match": initial["exact_match"],
        "post_repair_exact_match": final["exact_match"],
        "gain": round(final["exact_match"] - initial["exact_match"], 3),
        "entries_fixed": count_flips(final["per_entry"], initial["per_entry"], to_correct=True),
        "entries_broken": count_flips(final["per_entry"], initial["per_entry"], to_correct=False),
        "repair_rounds": rounds,
        "solved": final["solved"],
        "failure_modes": dict(
            Counter(r["category"] for r in classify_failures(puzzle, final["per_entry"]))
        ),
    }


async def grade(state: State, runtime: Runtime[Context]) -> Dict[str, Any]:
    """Grade the answers against ground truth, before and after repair."""
    puzzle = load_puzzle(state.puzzle_id)
    final = score_puzzle(puzzle, state.answers)
    initial = score_puzzle(
        puzzle, state.answers_by_round[0] if state.answers_by_round else {}
    )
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
        "initial_score": initial,
        "repair_summary": _repair_summary(puzzle, final, initial, state.repair_rounds),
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
