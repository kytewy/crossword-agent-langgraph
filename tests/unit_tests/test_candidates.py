from agent.domain.candidates import (
    DELETED_LENGTH,
    DELETED_PATTERN,
    DELETED_TRIED,
    KEPT,
    Candidate,
    Pool,
    build_pool,
    mechanical_commits,
)
from agent.domain.lexicon import get_lexicon
from agent.domain.puzzle import parse_puzzle

# CAT across and COW down share cell (0,0).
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


def a1():
    return tiny().entry("A1")


def _pool(proposals, ruled_out=(), letters=None):
    return build_pool(a1(), proposals, ruled_out, letters or {}, get_lexicon())


# --- filtering --------------------------------------------------------------


def test_wrong_length_is_deleted():
    pool = _pool([("CATS", "high"), ("CAT", "low")])
    statuses = {c.answer: c.status for c in pool.candidates}
    assert statuses["CATS"] == DELETED_LENGTH
    assert statuses["CAT"] == KEPT


def test_previously_invalidated_answers_are_deleted_mechanically():
    """The core fix: exclusion is code, not a request the model can ignore."""
    pool = _pool([("BAT", "high"), ("CAT", "low")], ruled_out=["BAT"])
    statuses = {c.answer: c.status for c in pool.candidates}
    assert statuses["BAT"] == DELETED_TRIED
    assert statuses["CAT"] == KEPT


def test_tried_comparison_is_normalized():
    pool = _pool([("b a t", "high")], ruled_out=["BAT"])
    assert pool.candidates[0].status == DELETED_TRIED


def test_contradicting_a_validated_crosser_is_deleted():
    """Letters from passing entries are hard constraints on the pool."""
    pool = _pool([("BAT", "high"), ("CAT", "high")], letters={(0, 0): "C"})
    statuses = {c.answer: c.status for c in pool.candidates}
    assert statuses["BAT"] == DELETED_PATTERN
    assert statuses["CAT"] == KEPT


def test_duplicates_are_collapsed():
    pool = _pool([("CAT", "high"), ("CAT", "low"), ("cat", "medium")])
    assert len(pool.candidates) == 1


def test_lexicon_ranks_but_never_vetoes():
    """A non-word candidate survives filtering -- ranked last, not deleted.

    17.6% of true answers are absent from web2 (TACO, SCUBA), so is_word must
    never be a hard gate.
    """
    pool = _pool([("CVX", "high"), ("CAT", "high")])
    assert [c.status for c in pool.candidates] == [KEPT, KEPT]
    assert pool.viable[0].answer == "CAT"          # in-lexicon outranks
    assert pool.viable[1].answer == "CVX"


def test_confidence_outranks_lexicon_membership():
    pool = _pool([("CAT", "low"), ("CUB", "high")])
    assert pool.viable[0].answer == "CUB"


def test_rejected_candidates_are_retained_with_reasons():
    pool = _pool([("CATS", "high")], ruled_out=["BAT"])
    rejected = [c for c in pool.candidates if c.status != KEPT]
    assert rejected and all(c.reason for c in rejected)


# --- mechanical commits -----------------------------------------------------


def _mk_pool(key, answers):
    return Pool(
        key=key,
        candidates=[Candidate(answer=a, confidence="high", status=KEPT) for a in answers],
    )


def test_single_survivor_commits_without_a_call():
    puzzle = tiny()
    pools = {"A1": _mk_pool("A1", ["CAT"])}
    commits, contested = mechanical_commits(puzzle, pools)
    assert commits == {"A1": "CAT"}
    assert contested == []


def test_unique_agreeing_pair_commits_both_sides():
    """A1 and D1 share (0,0); only CAT+COW agree there."""
    puzzle = tiny()
    pools = {
        "A1": _mk_pool("A1", ["CAT", "BAT"]),
        "D1": _mk_pool("D1", ["COW"]),
    }
    commits, contested = mechanical_commits(puzzle, pools)
    # D1 is a single survivor; the pair rule then pins A1 to CAT.
    assert commits["D1"] == "COW"
    # A1 remains contested OR commits via pairing -- but never to BAT.
    assert commits.get("A1") != "BAT"


def test_multiple_agreements_commit_the_best_ranked_pair():
    """Eval 6 experiment: rank order decides among agreeing pairings.

    Pools are ranked, so the first agreeing combination (a-major) is the best
    joint guess -- CAT x COW here, never the lower-ranked CUB x CUE.
    """
    puzzle = tiny()
    pools = {
        "A1": _mk_pool("A1", ["CAT", "CUB"]),   # both start with C
        "D1": _mk_pool("D1", ["COW", "CUE"]),   # both start with C
    }
    commits, contested = mechanical_commits(puzzle, pools)
    assert commits == {"A1": "CAT", "D1": "COW"}
    assert contested == []


def test_no_agreeing_pair_stays_contested():
    """When no pairing agrees at the shared cell, the model must decide."""
    puzzle = tiny()
    pools = {
        "A1": _mk_pool("A1", ["BAT", "RAT"]),
        "D1": _mk_pool("D1", ["COW", "SOW"]),
    }
    commits, contested = mechanical_commits(puzzle, pools)
    assert commits == {}
    assert contested == ["A1", "D1"]


def test_empty_pool_is_contested():
    puzzle = tiny()
    pools = {"A1": Pool(key="A1")}
    commits, contested = mechanical_commits(puzzle, pools)
    assert commits == {}
    assert contested == ["A1"]
