"""Candidate-pool repair control flow, exercised against stub models."""

import importlib

import pytest

from agent.domain.puzzle import parse_puzzle

# `agent/__init__.py` re-exports the compiled graph as `agent.graph`, which
# shadows the submodule of the same name -- import it explicitly to patch it.
graph_module = importlib.import_module("agent.graph")
llm_module = importlib.import_module("agent.llm")
from agent.domain.candidates import DELETED_LENGTH, Candidate, Pool  # noqa: E402
from agent.domain.validate import known_letters, validate  # noqa: E402
from agent.llm import (  # noqa: E402
    Answer,
    Solution,
    arbitrate_cells,
    build_arbitrate_messages,
    build_propose_messages,
)
from agent.prompts import ARBITRATE_PROMPT, PROPOSE_PROMPT  # noqa: E402

pytestmark = pytest.mark.anyio

TINY = {
    "id": "tiny",
    "data": {
        "size": 3,
        "theme": "animals",
        "difficulty": "easy",
        "grid": [["C", "A", "T"], ["O", None, None], ["W", None, None]],
        "across": [{"number": 1, "clue": "feline", "answer": "CAT", "length": 3}],
        "down": [{"number": 1, "clue": "bovine", "answer": "COW", "length": 3}],
    },
}


@pytest.fixture
def stub(monkeypatch):
    """Script solve/propose/arbitrate; record how often each was called."""
    calls = {
        "solve": 0,
        "propose": 0,
        "arbitrate": 0,
        "propose_prompts": [],
    }
    scripted = {"propose": [], "arbitrate": []}

    async def fake_solve(puzzle, model="stub"):
        calls["solve"] += 1
        return dict(scripted["solve"])

    async def fake_propose(puzzle, invalid, letters, ruled_out, offered=None, model="stub"):
        calls["propose"] += 1
        calls["propose_prompts"].append(
            build_propose_messages(puzzle, invalid, letters, ruled_out, offered)[-1]["content"]
        )
        step = scripted["propose"]
        return dict(step[min(calls["propose"] - 1, len(step) - 1)]) if step else {}

    async def fake_arbitrate(puzzle, contested, pools, letters, model="stub"):
        calls["arbitrate"] += 1
        calls.setdefault("arbitrate_models", []).append(model)
        step = scripted["arbitrate"]
        answers = dict(step[min(calls["arbitrate"] - 1, len(step) - 1)]) if step else {}
        return {k: v for k, v in answers.items() if k in set(contested)}

    monkeypatch.setattr(graph_module, "load_puzzle", lambda _id: parse_puzzle(TINY))
    # The graph calls through the module (`llm.solve_puzzle`), so patch there.
    monkeypatch.setattr(llm_module, "solve_puzzle", fake_solve)
    monkeypatch.setattr(llm_module, "propose_candidates", fake_propose)
    monkeypatch.setattr(llm_module, "arbitrate_cells", fake_arbitrate)
    return calls, scripted


async def test_clean_solve_never_repairs(stub):
    calls, scripted = stub
    scripted["solve"] = {"A1": "CAT", "D1": "COW"}

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    assert calls["propose"] == 0 and calls["arbitrate"] == 0
    assert res["score"]["solved"] is True


async def test_single_survivor_commits_without_arbitration(stub):
    """A1 wrong length -> propose returns one viable candidate -> mechanical."""
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    scripted["propose"] = [{"A1": [("CAT", "high")]}]

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    assert calls["propose"] == 1
    assert calls["arbitrate"] == 0
    assert res["score"]["solved"] is True
    assert res["repair_log"][0]["committed"]["A1"] == "CAT"

    summary = res["repair_summary"]
    assert summary["entries_fixed"] == 1 and summary["entries_broken"] == 0
    assert summary["gain"] > 0 and summary["solved"] is True
    assert summary["failure_modes"] == {}


async def test_contested_pool_goes_to_arbitration(stub):
    """Two viable candidates that both fit -> the machine must not guess."""
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    # Both CAT and CUB start with C (agree with COW at (0,0)) -> ambiguous.
    scripted["propose"] = [{"A1": [("CAT", "high"), ("CUB", "high")]}]
    scripted["arbitrate"] = [{"A1": "CAT"}]

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    assert calls["arbitrate"] == 1
    assert res["score"]["solved"] is True
    assert res["repair_log"][0]["arbitrated"]["A1"]["from_pool"] is True


async def test_invalidated_answers_are_filtered_from_later_pools(stub):
    """Round 2 proposing round 1's length failure gets it deleted mechanically.

    Path: round 1's pool is pattern-deleted, arbitration answers outside the
    pool with BAT, which conflicts with COW -> round 2. CATS (wrong length,
    provably wrong) is banned; a round-2 proposal of it is deleted as tried.
    """
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    scripted["propose"] = [
        {"A1": [("BAT", "high")]},
        {"A1": [("CATS", "high"), ("CAT", "low")], "D1": [("COW", "high")]},
    ]
    scripted["arbitrate"] = [{"A1": "BAT"}]

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    round2 = res["repair_log"][1]
    statuses = {c["answer"]: c["verdict"] for c in round2["pools"]["A1"]}
    assert statuses["CATS"] == "deleted_tried"
    assert res["answers"]["A1"] == "CAT"
    assert res["score"]["solved"] is True


async def test_conflict_participants_are_never_banned(stub):
    """A crossing conflict condemns the pair, not either word.

    After arbitration writes BAT (conflicting with the correct COW), both sides
    fail validation -- but neither BAT nor COW may enter `ruled_out`: banning
    conflict participants would ban the innocent side's correct answer forever.
    """
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    scripted["propose"] = [
        {"A1": [("BAT", "high")]},
        {"A1": [("CAT", "high")], "D1": [("COW", "high")]},
    ]
    scripted["arbitrate"] = [{"A1": "BAT"}]

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    assert "CATS" in res["ruled_out"]["A1"]          # wrong length: banned
    assert "BAT" not in res["ruled_out"].get("A1", [])   # conflict: not banned
    assert "COW" not in res["ruled_out"].get("D1", [])   # innocent side: not banned
    assert res["score"]["solved"] is True


async def test_round_cap_holds(stub):
    """A model that proposes nothing viable must not loop forever."""
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    scripted["propose"] = [{"A1": [("CATTS", "high")]}]   # always wrong length
    scripted["arbitrate"] = [{}]

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    assert calls["propose"] == graph_module.MAX_REPAIR_ROUNDS
    assert res["repair_rounds"] == graph_module.MAX_REPAIR_ROUNDS
    assert res["score"]["solved"] is False
    assert res["repair_summary"]["failure_modes"] == {"wrong_length": 1}


async def test_arbitrate_model_context_reaches_the_arbitration_call(stub):
    """`arbitrate_model` overrides the model for arbitration only."""
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    scripted["propose"] = [{"A1": [("CAT", "high"), ("CUB", "high")]}]
    scripted["arbitrate"] = [{"A1": "CAT"}]

    await graph_module.graph.ainvoke(
        {"puzzle_id": "tiny"}, context={"arbitrate_model": "o3-stub"}
    )

    assert calls["arbitrate_models"] == ["o3-stub"]


async def test_round_cap_is_configurable_via_context(stub):
    """`max_repair_rounds` in the runtime context overrides the default cap."""
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    scripted["propose"] = [{"A1": [("CATTS", "high")]}]   # always wrong length
    scripted["arbitrate"] = [{}]

    res = await graph_module.graph.ainvoke(
        {"puzzle_id": "tiny"}, context={"max_repair_rounds": 3}
    )

    assert calls["propose"] == 3
    assert res["repair_rounds"] == 3


async def test_rerun_with_stale_state_starts_fresh(stub):
    """Invoking over leftover state (a reused Studio thread) must not leak.

    A stale ruled_out ban on the correct answer must not filter it from this
    run's pools, and the previous run's repair_log must not survive. Solve is
    the entry node, so it resets every run-scoped field.
    """
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    scripted["propose"] = [{"A1": [("CAT", "high")]}]

    res = await graph_module.graph.ainvoke(
        {
            "puzzle_id": "tiny",
            # Leftovers as a previous invocation on the same thread leaves them.
            "ruled_out": {"A1": ["CAT"]},
            "repair_log": [{"round": 9, "pools": {}, "committed": {}, "contested": []}],
            "repair_rounds": 9,
            "score": {"exact_match": 0.0, "solved": False},
        }
    )

    assert res["score"]["solved"] is True          # CAT was not stale-banned
    assert res["repair_log"][0]["round"] == 1      # fresh log, not an append
    assert res["repair_rounds"] == 1


async def test_ruled_out_list_reaches_the_propose_prompt(stub):
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    scripted["propose"] = [
        {"A1": [("BAT", "high")]},
        {"A1": [("CAT", "high")], "D1": [("COW", "high")]},
    ]
    scripted["arbitrate"] = [{"A1": "BAT"}]

    await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    second = calls["propose_prompts"][1]
    assert "already ruled out: CATS" in second


async def test_snapshots_track_rounds_for_gain_attribution(stub):
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    scripted["propose"] = [{"A1": [("CAT", "high")]}]

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    assert len(res["answers_by_round"]) == 2
    assert len(res["scores_by_round"]) == 2
    assert res["scores_by_round"][0] < res["scores_by_round"][-1]
    assert res["initial_score"]["correct"] == 1


async def test_entry_results_are_human_readable(stub):
    """grade publishes a flat per-entry map for Studio."""
    calls, scripted = stub
    scripted["solve"] = {"A1": "BAT", "D1": "COW"}     # conflict at (0,0)
    scripted["propose"] = [{"A1": [("CUB", "high")]}]  # wrong but consistent

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    assert res["entry_results"]["D1"] == "COW ✓"
    assert res["entry_results"]["A1"] == "CUB ✗ expected CAT"


# --- prompt shape -----------------------------------------------------------


def test_propose_prompt_keeps_anti_truncation_text():
    """Load-bearing: took a probe from +0.000 to +0.032; must survive edits."""
    assert "JALAPEN is not a word" in PROPOSE_PROMPT
    assert "Truncating or padding" in PROPOSE_PROMPT


def test_arbitrate_prompt_keeps_near_miss_warning():
    """Eval 14: kept at the registered line (mean 0.957); pinned like the
    anti-truncation text. RESPIRATORY/RESPIRATION is a failure-class example,
    never a clue-answer pair -- pairing real clues with answers is leakage."""
    assert "Near-misses are the trap" in ARBITRATE_PROMPT


def test_arbitrate_prompt_keeps_failure_pattern_examples():
    """Eval 15: worked examples use INVENTED clues only -- a real corpus clue
    paired with its answer is answer-key leakage (JOURNEY, Eval 14)."""
    assert "failure patterns" in ARBITRATE_PROMPT
    assert "clue (invented)" in ARBITRATE_PROMPT


def test_propose_prompt_keeps_variant_generation_guidance():
    """Eval 16: variants are generation targets -- propose both forms, let
    the crossings decide."""
    assert "propose the variants as" in PROPOSE_PROMPT
    assert "DISC and DISK" in PROPOSE_PROMPT


def test_propose_message_shows_pattern_from_passing_crossers_only():
    puzzle = parse_puzzle(TINY)
    preds = {"A1": "CATS", "D1": "COW"}
    result = validate(puzzle, preds)
    letters = known_letters(puzzle, preds, result)
    body = build_propose_messages(puzzle, result.invalid, letters, {})[-1]["content"]
    assert "known letters from crossings: C _ _" in body
    assert "feline" in body


def test_solution_schema_round_trips():
    sol = Solution(answers=[Answer(number=1, direction="across", answer="CAT")])
    assert sol.answers[0].answer == "CAT"


def test_propose_block_states_crossing_equalities():
    """Intersections are spelled out; a passing crosser carries no flag."""
    puzzle = parse_puzzle(TINY)
    preds = {"A1": "CATS", "D1": "COW"}
    result = validate(puzzle, preds)
    letters = known_letters(puzzle, preds, result)
    body = build_propose_messages(puzzle, result.invalid, letters, {})[-1]["content"]
    assert "crossings: your letter 1 = D1 letter 1" in body
    assert "also being decided" not in body


def test_arbitrate_block_flags_crossers_decided_in_the_same_call():
    puzzle = parse_puzzle(TINY)
    pools = {"A1": Pool(key="A1"), "D1": Pool(key="D1")}
    body = build_arbitrate_messages(puzzle, ["A1", "D1"], pools, {})[-1]["content"]
    assert "your letter 1 = D1 letter 1 (also being decided)" in body
    assert "your letter 1 = A1 letter 1 (also being decided)" in body


# --- lexicon offers in the propose prompt (Eval 9) ---------------------------


def test_offered_words_render_with_the_open_set_caveat():
    puzzle = parse_puzzle(TINY)
    preds = {"A1": "CATS", "D1": "COW"}
    result = validate(puzzle, preds)
    letters = known_letters(puzzle, preds, result)
    body = build_propose_messages(
        puzzle, result.invalid, letters, {}, {"A1": ["CAT", "COT"]}
    )[-1]["content"]
    assert "real words that fit the pattern (the answer may not be among them): CAT, COT" in body


def test_lexicon_suggestions_fit_the_pattern_and_skip_ruled_out():
    """A1 has C pinned by COW -> real C-words of length 3; banned words drop out."""
    puzzle = parse_puzzle(TINY)
    preds = {"A1": "CATS", "D1": "COW"}
    result = validate(puzzle, preds)
    letters = known_letters(puzzle, preds, result)

    offers = graph_module._lexicon_suggestions(puzzle, result.invalid, {}, letters)
    words = offers["A1"]
    assert 0 < len(words) <= graph_module.MAX_SUGGESTIONS_PER_SLOT
    assert all(len(w) == 3 and w.startswith("C") for w in words)

    banned = graph_module._lexicon_suggestions(
        puzzle, result.invalid, {"A1": [words[0]]}, letters
    )
    assert words[0] not in banned["A1"]


def test_slots_without_pinned_letters_get_no_offer():
    """DAB/PUP conflict at (0,0) -> both failing -> no validated letters anywhere."""
    puzzle = parse_puzzle(TINY)
    preds = {"A1": "DAB", "D1": "PUP"}
    result = validate(puzzle, preds)
    letters = known_letters(puzzle, preds, result)
    assert graph_module._lexicon_suggestions(puzzle, result.invalid, {}, letters) == {}


async def test_offered_words_are_logged_per_round(stub):
    """The trace records what material the prompt handed the model."""
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    scripted["propose"] = [{"A1": [("CAT", "high")]}]

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    offered = res["repair_log"][0]["offered"]
    assert set(offered) == {"A1"}
    assert all(w.startswith("C") for w in offered["A1"])


# --- arbitration ------------------------------------------------------------


def test_arbitrate_message_shows_pool_rulings_and_clue():
    puzzle = parse_puzzle(TINY)
    pool = Pool(
        key="A1",
        candidates=[
            Candidate(answer="CAT", confidence="high"),
            Candidate(
                answer="CATS",
                confidence="low",
                status=DELETED_LENGTH,
                reason="4 letters, need 3",
            ),
        ],
    )
    msgs = build_arbitrate_messages(puzzle, ["A1"], {"A1": pool}, {})
    body = msgs[-1]["content"]
    assert "surviving candidates (ranked): CAT" in body
    assert "ruled out: CATS (4 letters, need 3)" in body
    assert "feline" in body
    # Eval 16: theme arrives via the puzzle rendering, once per call.
    assert msgs[1]["content"].startswith("Theme: animals")


async def test_arbitrate_cells_filters_to_contested(monkeypatch):
    """Answers for slots that were not asked about are dropped."""
    scripted = Solution(
        answers=[
            Answer(number=1, direction="across", answer="CAT"),
            Answer(number=1, direction="down", answer="COW"),
        ]
    )

    class FakeLLM:
        def with_structured_output(self, schema):
            assert schema is Solution
            return self

        async def ainvoke(self, messages, config=None):
            return scripted

    monkeypatch.setattr(llm_module, "ChatOpenAI", lambda model: FakeLLM())
    puzzle = parse_puzzle(TINY)
    pools = {"A1": Pool(key="A1", candidates=[Candidate(answer="CAT", confidence="high")])}

    decided = await arbitrate_cells(puzzle, ["A1"], pools, {}, model="stub")

    assert decided == {"A1": "CAT"}
