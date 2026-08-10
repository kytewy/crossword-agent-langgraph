import pytest

from agent.domain.puzzle import list_puzzle_ids, load_puzzle, parse_puzzle
from agent.domain.score import normalize, score_puzzle
from agent.tracing import interlock_bucket, slice_metadata, slice_tags

TINY = {
    "id": "tiny",
    "interlock_density": 0.2,
    "data": {
        "size": 3,
        "theme": "animals",
        "difficulty": "easy",
        "grid": [["C", "A", "T"], ["O", None, None], ["W", None, None]],
        "across": [{"number": 1, "clue": "feline", "answer": "CAT", "length": 3}],
        "down": [{"number": 1, "clue": "bovine", "answer": "COW", "length": 3}],
    },
}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("GUINEA PIG", "GUINEAPIG"),
        ("guineapig", "GUINEAPIG"),
        ("Guinea-Pig", "GUINEAPIG"),
        ("  mouse  ", "MOUSE"),
        ("", ""),
    ],
)
def test_normalize(raw, expected):
    assert normalize(raw) == expected


def test_all_correct_is_solved():
    puzzle = parse_puzzle(TINY)
    result = score_puzzle(puzzle, {"A1": "CAT", "D1": "COW"})
    assert result["correct"] == 2
    assert result["exact_match"] == 1.0
    assert result["solved"] is True


def test_partial_is_not_solved():
    puzzle = parse_puzzle(TINY)
    result = score_puzzle(puzzle, {"A1": "CAT", "D1": "PIG"})
    assert result["correct"] == 1
    assert result["exact_match"] == 0.5
    assert result["solved"] is False


def test_missing_prediction_counts_as_incorrect():
    """A skipped answer must not be silently excluded from the denominator."""
    puzzle = parse_puzzle(TINY)
    result = score_puzzle(puzzle, {"A1": "CAT"})
    assert result["total"] == 2
    assert result["correct"] == 1
    assert result["exact_match"] == 0.5
    assert result["solved"] is False
    assert result["per_entry"]["D1"]["missing"] is True


def test_spaced_multiword_answer_scores_correct():
    """GUINEA PIG must match GUINEAPIG -- the reason normalize exists."""
    raw = {
        "id": "gp",
        "data": {
            "size": 2,
            "theme": "animals",
            "difficulty": "easy",
            "grid": [["P", "I", "G"], [None, None, None], [None, None, None]],
            "across": [{"number": 1, "clue": "rodent", "answer": "PIG", "length": 3}],
            "down": [],
        },
    }
    result = score_puzzle(parse_puzzle(raw), {"A1": "p i g"})
    assert result["solved"] is True


def test_ground_truth_scores_perfectly_on_real_corpus():
    """Feeding the answers back in must yield a perfect score.

    This is what separates "the model is bad" from "the scorer is broken".
    """
    for puzzle_id in list_puzzle_ids()[:5]:
        puzzle = load_puzzle(puzzle_id)
        truth = {e.key: e.answer for e in puzzle.entries}
        result = score_puzzle(puzzle, truth)
        assert result["exact_match"] == 1.0
        assert result["solved"] is True


def test_empty_predictions_score_zero():
    result = score_puzzle(parse_puzzle(TINY), {})
    assert result["correct"] == 0
    assert result["exact_match"] == 0.0
    assert result["solved"] is False


@pytest.mark.parametrize(
    ("density", "bucket"),
    [(None, "unknown"), (0.14, "low"), (0.20, "medium"), (0.27, "high")],
)
def test_interlock_bucket(density, bucket):
    assert interlock_bucket(density) == bucket


def test_slice_tags_and_metadata():
    puzzle = parse_puzzle(TINY)
    tags = slice_tags(puzzle, "gpt-5.4-mini")
    assert "theme:animals" in tags
    assert "difficulty:easy" in tags
    assert "model:gpt-5.4-mini" in tags
    assert "interlock:medium" in tags

    meta = slice_metadata(puzzle, "gpt-5.4-mini")
    assert meta["puzzle_id"] == "tiny"
    assert meta["entry_count"] == 2
