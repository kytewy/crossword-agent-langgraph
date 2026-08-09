"""Candidate-pool repair control flow, exercised against stub models."""

import importlib

import pytest

from agent.puzzle import parse_puzzle

# `agent/__init__.py` re-exports the compiled graph as `agent.graph`, which
# shadows the submodule of the same name -- import it explicitly to patch it.
graph_module = importlib.import_module("agent.graph")
from agent.solve import (  # noqa: E402
    PROPOSE_PROMPT,
    Answer,
    Solution,
    build_propose_messages,
)
from agent.validate import validate, working_letters  # noqa: E402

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
    calls = {"solve": 0, "propose": 0, "arbitrate": 0, "propose_prompts": []}
    scripted = {"propose": [], "arbitrate": []}

    async def fake_solve(puzzle, model="stub"):
        calls["solve"] += 1
        return dict(scripted["solve"])

    async def fake_propose(puzzle, invalid, letters, tried, model="stub"):
        calls["propose"] += 1
        calls["propose_prompts"].append(
            build_propose_messages(puzzle, invalid, letters, tried)[-1]["content"]
        )
        step = scripted["propose"]
        return dict(step[min(calls["propose"] - 1, len(step) - 1)]) if step else {}

    async def fake_arbitrate(puzzle, contested, pools, letters, model="stub"):
        calls["arbitrate"] += 1
        step = scripted["arbitrate"]
        answers = dict(step[min(calls["arbitrate"] - 1, len(step) - 1)]) if step else {}
        return {k: v for k, v in answers.items() if k in set(contested)}

    monkeypatch.setattr(graph_module, "load_puzzle", lambda _id: parse_puzzle(TINY))
    monkeypatch.setattr(graph_module, "solve_puzzle", fake_solve)
    monkeypatch.setattr(graph_module, "propose_candidates", fake_propose)
    monkeypatch.setattr(graph_module, "arbitrate_cells", fake_arbitrate)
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
    assert res["repair_log"][0]["committed"]["A1"]["answer"] == "CAT"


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
    fail validation -- but neither BAT nor COW may enter `tried`: banning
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


def test_propose_message_shows_pattern_from_passing_crossers_only():
    puzzle = parse_puzzle(TINY)
    preds = {"A1": "CATS", "D1": "COW"}
    result = validate(puzzle, preds)
    letters = working_letters(puzzle, preds, result)
    body = build_propose_messages(puzzle, result.invalid, letters, {})[-1]["content"]
    assert "known letters from crossings: C _ _" in body
    assert "feline" in body


def test_solution_schema_round_trips():
    sol = Solution(answers=[Answer(number=1, direction="across", answer="CAT")])
    assert sol.answers[0].answer == "CAT"
