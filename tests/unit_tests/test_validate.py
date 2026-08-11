import collections

import pytest

from agent.domain.failures import (
    CROSSING_CONFLICT,
    DELETED_BY_FILTER,
    LOST_AT_PICK,
    MISSING,
    NEVER_GENERATED,
    NOT_REPAIRED,
    UNDETECTABLE,
    WRONG_LENGTH,
    classify_failures,
    truth_in_trace,
)
from agent.domain.puzzle import list_puzzle_ids, load_puzzle, parse_puzzle
from agent.domain.score import score_puzzle
from agent.domain.validate import validate
from agent.evals.failures import summarize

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


# --- truth tracking: was the right answer ever in hand? ----------------------


# One repaired slot (A1) whose pool held the truth (kept) plus a deleted
# candidate; D1 was repaired without the truth ever appearing.
TRACE = [
    {
        "pools": {
            "A1": [
                {"answer": "CAT", "confidence": "high", "verdict": "kept"},
                {"answer": "CATS", "confidence": "low", "verdict": "deleted_length"},
            ],
            "D1": [{"answer": "CUP", "confidence": "low", "verdict": "kept"}],
        }
    }
]


def test_truth_in_trace_covers_all_four_outcomes():
    assert truth_in_trace(TRACE, "A1", "CAT") == LOST_AT_PICK
    assert truth_in_trace(TRACE, "A1", "CATS") == DELETED_BY_FILTER
    assert truth_in_trace(TRACE, "D1", "COW") == NEVER_GENERATED
    assert truth_in_trace(TRACE, "D9", "OX") == NOT_REPAIRED
    assert truth_in_trace(None, "A1", "CAT") == NOT_REPAIRED


def test_truth_in_trace_normalizes_the_expected_answer():
    """Corpus answers like GUINEA PIG must match the pool's normalized form."""
    trace = [{"pools": {"A1": [{"answer": "CAT", "verdict": "kept"}]}}]
    assert truth_in_trace(trace, "A1", "c-a t") == LOST_AT_PICK


def test_classify_failures_stamps_truth_seen_only_with_a_trace():
    puzzle = tiny()
    scored = score_puzzle(puzzle, {"A1": "COT", "D1": "COW"})

    without = classify_failures(puzzle, scored["per_entry"])
    assert "truth_seen" not in without[0]

    with_trace = classify_failures(puzzle, scored["per_entry"], TRACE)
    assert {r["key"]: r["truth_seen"] for r in with_trace} == {"A1": LOST_AT_PICK}


def test_classifier_reproduces_committed_baseline():
    """Replay the classifier over the committed baseline run.

    The run is committed to the repo (eval_results/20260809T003742Z, the
    mini + plain-repair baseline), so this pin holds for any clone: a change
    to the classifier that shifts these counts is a behavior change, not a
    refactor.
    """
    import json
    from pathlib import Path

    baseline = Path("eval_results/20260809T003742Z/results.json")
    if not baseline.exists():
        pytest.skip("committed baseline run not present")

    res = {p["puzzle_id"]: p for p in json.loads(baseline.read_text(encoding="utf-8"))["puzzles"]}
    rows = []
    for puzzle_id in list_puzzle_ids():
        puzzle = load_puzzle(puzzle_id)
        if puzzle.id in res:
            rows += classify_failures(puzzle, res[puzzle.id]["per_entry"])

    counts = collections.Counter(r["category"] for r in rows)
    assert counts[WRONG_LENGTH] == 34
    assert counts[CROSSING_CONFLICT] == 47
    assert counts[UNDETECTABLE] == 16
    assert counts[MISSING] == 0
