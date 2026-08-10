import pytest

from agent import graph
from agent.domain.puzzle import list_puzzle_ids

pytestmark = pytest.mark.anyio


@pytest.mark.langsmith
async def test_solves_one_puzzle_end_to_end() -> None:
    """Run the real graph against a real model for a single puzzle.

    Makes a live API call, so it lives in integration_tests and is excluded from
    the default `uv run pytest` by the testpaths setting in pyproject.toml.
    """
    puzzle_id = list_puzzle_ids()[0]
    res = await graph.ainvoke({"puzzle_id": puzzle_id})

    score = res["score"]
    assert score["total"] > 0
    assert score["puzzle_id"] == puzzle_id
    assert 0.0 <= score["exact_match"] <= 1.0
    assert isinstance(score["solved"], bool)
    # Every entry is accounted for, whether or not the model answered it.
    assert len(score["per_entry"]) == score["total"]
