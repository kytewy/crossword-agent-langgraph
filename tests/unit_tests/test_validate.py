import collections

import pytest

from agent.failures import (
    CROSSING_CONFLICT,
    MISSING,
    UNDETECTABLE,
    WRONG_LENGTH,
    classify_failures,
    summarize,
)
from agent.puzzle import list_puzzle_ids, load_puzzle, parse_puzzle
from agent.score import score_puzzle
from agent.validate import pattern_for, validate

# CAT across and COW down share cell (0,0) -- the letter C.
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


def tiny():
    return parse_puzzle(TINY)


# --- validation -------------------------------------------------------------


def test_correct_answers_validate_clean():
    r = validate(tiny(), {"A1": "CAT", "D1": "COW"})
    assert r.ok
    assert r.invalid == []


def test_ground_truth_validates_clean_on_whole_corpus():
    """The validator must never reject a correct answer.

    If it did, the repair loop would spend rounds "fixing" right answers and
    make the solver worse.
    """
    for puzzle_id in list_puzzle_ids():
        puzzle = load_puzzle(puzzle_id)
        r = validate(puzzle, {e.key: e.answer for e in puzzle.entries})
        assert r.ok, f"{puzzle_id} rejected its own answers: {r.invalid[:3]}"


@pytest.mark.parametrize("answer", ["CA", "CATS"])
def test_wrong_length_is_flagged(answer):
    r = validate(tiny(), {"A1": answer, "D1": "COW"})
    assert r.invalid_keys == {"A1"}
    assert "Need exactly 3" in r.invalid[0].reason


def test_missing_answer_is_flagged():
    r = validate(tiny(), {"D1": "COW"})
    assert r.invalid_keys == {"A1"}
    assert "no answer given" in r.invalid[0].reason


def test_non_alpha_answer_is_flagged():
    r = validate(tiny(), {"A1": "!!!", "D1": "COW"})
    assert "A1" in r.invalid_keys


def test_crossing_conflict_flags_both_sides():
    """CAT and DOG disagree at the shared cell, and neither can be trusted."""
    r = validate(tiny(), {"A1": "CAT", "D1": "DOG"})
    assert r.invalid_keys == {"A1", "D1"}
    assert "disagrees with a crossing" in r.invalid[0].reason


def test_agreeing_but_wrong_answers_do_not_conflict():
    """Validation is about placeability, not correctness."""
    r = validate(tiny(), {"A1": "CAB", "D1": "CUP"})
    assert r.ok


def test_length_error_is_not_also_reported_as_a_crossing_error():
    """One finding per entry, most mechanical first."""
    r = validate(tiny(), {"A1": "CATS", "D1": "COW"})
    assert [i.key for i in r.invalid] == ["A1"]


def test_confirmed_cells_and_pattern():
    puzzle = tiny()
    r = validate(puzzle, {"A1": "CAT", "D1": "COW"})
    assert r.confirmed[(0, 0)] == "C"
    assert pattern_for(puzzle.entry("A1"), r.confirmed) == "C A T"
    assert pattern_for(puzzle.entry("A1"), {(0, 0): "C"}) == "C _ _"


# --- failure classification -------------------------------------------------


def _classified(predictions):
    puzzle = tiny()
    scored = score_puzzle(puzzle, predictions)
    return {r["key"]: r["category"] for r in classify_failures(puzzle, scored["per_entry"])}


def test_classify_wrong_length():
    assert _classified({"A1": "CATS", "D1": "COW"}) == {"A1": WRONG_LENGTH}


def test_classify_missing_takes_precedence_over_length():
    assert _classified({"D1": "COW"}) == {"A1": MISSING}


def test_classify_crossing_conflict():
    """BAT disagrees with COW at the shared cell (0,0): B vs C.

    Only A1 appears -- D1 is correct, and correct entries are never classified.
    """
    assert _classified({"A1": "BAT", "D1": "COW"}) == {"A1": CROSSING_CONFLICT}


def test_classify_conflict_flags_both_when_both_are_wrong():
    cats = _classified({"A1": "DAB", "D1": "PUP"})
    assert cats == {"A1": CROSSING_CONFLICT, "D1": CROSSING_CONFLICT}


def test_classify_undetectable():
    """COT is the right length and agrees with COW at (0,0), but is still wrong."""
    assert _classified({"A1": "COT", "D1": "COW"}) == {"A1": UNDETECTABLE}


def test_every_wrong_entry_gets_exactly_one_category():
    puzzle = tiny()
    scored = score_puzzle(puzzle, {"A1": "DAB", "D1": "CUP"})
    rows = classify_failures(puzzle, scored["per_entry"])
    assert len(rows) == len({r["key"] for r in rows})
    shares = summarize(rows)
    assert abs(sum(v["share"] for v in shares.values()) - 1.0) < 1e-9


def test_correct_entries_are_not_classified():
    puzzle = tiny()
    scored = score_puzzle(puzzle, {"A1": "CAT", "D1": "COW"})
    assert classify_failures(puzzle, scored["per_entry"]) == []


def test_classifier_reproduces_committed_baseline():
    """Replay the classifier over the committed baseline run.

    Pins the promoted logic to the numbers this work was designed against.
    Deduping duplicate slots moved the wrong-length count from 146 to 141 by
    removing double-counted entries; the share is essentially unchanged.
    """
    import glob
    import json

    runs = sorted(glob.glob("eval_results/*/results.json"))
    baseline = next((r for r in runs if "20260808T182605Z" in r), None)
    if baseline is None:
        pytest.skip("committed baseline run not present")

    res = {p["puzzle_id"]: p for p in json.load(open(baseline, encoding="utf-8"))["puzzles"]}
    rows = []
    for puzzle_id in list_puzzle_ids():
        puzzle = load_puzzle(puzzle_id)
        if puzzle.id in res:
            rows += classify_failures(puzzle, res[puzzle.id]["per_entry"])

    counts = collections.Counter(r["category"] for r in rows)
    assert counts[WRONG_LENGTH] == 141
    assert counts[CROSSING_CONFLICT] == 32
    assert counts[UNDETECTABLE] == 6
    assert counts[MISSING] == 0
