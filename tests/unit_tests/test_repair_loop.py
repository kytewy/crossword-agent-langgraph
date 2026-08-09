"""Repair-loop control flow, exercised against a stub model (no network)."""

import importlib

import pytest

from agent.puzzle import parse_puzzle

# `agent/__init__.py` re-exports the compiled graph as `agent.graph`, which
# shadows the submodule of the same name -- import it explicitly to patch it.
graph_module = importlib.import_module("agent.graph")
from agent.solve import Answer, Solution, build_repair_messages  # noqa: E402
from agent.validate import Violation, validate  # noqa: E402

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
    """Script the solver and repairer, recording how often each was called."""
    calls = {"solve": 0, "repair": 0}
    scripted = {}

    async def fake_solve(puzzle, model="stub"):
        calls["solve"] += 1
        return dict(scripted["solve"])

    async def fake_repair(puzzle, invalid, confirmed, model="stub"):
        calls["repair"] += 1
        step = scripted["repair"]
        answers = step[min(calls["repair"] - 1, len(step) - 1)]
        return {k: v for k, v in answers.items() if k in {i.key for i in invalid}}

    monkeypatch.setattr(graph_module, "load_puzzle", lambda _id: parse_puzzle(TINY))
    monkeypatch.setattr(graph_module, "solve_puzzle", fake_solve)
    monkeypatch.setattr(graph_module, "repair_puzzle", fake_repair)
    return calls, scripted


async def test_no_repair_when_first_attempt_is_valid(stub):
    calls, scripted = stub
    scripted["solve"] = {"A1": "CAT", "D1": "COW"}
    scripted["repair"] = [{}]

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    assert calls["repair"] == 0
    assert res["repair_rounds"] == 0
    assert res["score"]["solved"] is True


async def test_one_repair_round_fixes_a_length_error(stub):
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}   # A1 too long
    scripted["repair"] = [{"A1": "CAT"}]

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    assert calls["repair"] == 1
    assert res["repair_rounds"] == 1
    assert res["score"]["solved"] is True
    # The pre-repair snapshot must preserve the original mistake.
    assert res["score_pre_repair"]["correct"] == 1
    assert res["score"]["correct"] == 2


async def test_loop_stops_at_the_round_cap(stub):
    """A model that never satisfies the constraint must not loop forever."""
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    scripted["repair"] = [{"A1": "CATTS"}, {"A1": "CATTTS"}, {"A1": "CAT"}]

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    assert calls["repair"] == graph_module.MAX_REPAIR_ROUNDS
    assert res["repair_rounds"] == graph_module.MAX_REPAIR_ROUNDS
    assert res["score"]["solved"] is False


async def test_round_cap_is_configurable(stub):
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    scripted["repair"] = [{"A1": "CATTS"}] * 5

    await graph_module.graph.ainvoke(
        {"puzzle_id": "tiny"}, context={"max_repair_rounds": 1}
    )
    assert calls["repair"] == 1


async def test_repair_only_touches_the_keys_it_was_asked_about(stub):
    """A repair response must never disturb answers that already validated."""
    calls, scripted = stub
    scripted["solve"] = {"A1": "CATS", "D1": "COW"}
    # The stub tries to also rewrite D1, which was never flagged.
    scripted["repair"] = [{"A1": "CAT", "D1": "PIG"}]

    res = await graph_module.graph.ainvoke({"puzzle_id": "tiny"})

    assert res["predictions"]["D1"] == "COW"


def test_repair_message_names_the_violation_and_pattern():
    puzzle = parse_puzzle(TINY)
    result = validate(puzzle, {"A1": "CATS", "D1": "COW"})
    messages = build_repair_messages(puzzle, result.invalid, result.confirmed)
    body = messages[-1]["content"]

    assert "A1" in body
    assert "Need exactly 3" in body
    assert "feline" in body
    # D1 validated, so it must not appear in the repair list.
    assert "D1 (len" not in body


def test_repair_message_includes_known_crossing_letters():
    puzzle = parse_puzzle(TINY)
    invalid = [Violation("A1", "you gave CATS, which is 4 letters. Need exactly 3", "CATS", 3)]
    body = build_repair_messages(puzzle, invalid, {(0, 0): "C"})[-1]["content"]
    assert "known letters from crossings: C _ _" in body


def test_solution_schema_round_trips():
    sol = Solution(answers=[Answer(number=1, direction="across", answer="CAT")])
    assert sol.answers[0].answer == "CAT"
