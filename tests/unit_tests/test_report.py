"""Report rendering and row annotation over current and legacy result shapes."""

from agent.evals.report import aggregate, annotate_row, render_report


class StubLexicon:
    """Two-word lexicon so annotation tests stay offline."""

    def is_word(self, word):
        return word.upper() in {"CAT", "COW"}


def test_annotate_row_counts_deleted_candidates_by_verdict():
    """Pins the KeyError: 'status' crash from a partial field rename.

    The repair log's candidates carry `verdict` (Candidate.to_log); a counter
    still reading `status` shipped green because this logic lived in the
    runner script, then crashed every repair puzzle in a live sweep.
    """
    score = {
        "exact_match": 0.5,
        "correct": 1,
        "solved": False,
        "per_entry": {
            "A1": {"correct": True, "predicted": "CAT"},
            "D1": {"correct": False, "predicted": "CVX"},
        },
    }
    result = {
        "initial_score": {
            "exact_match": 0.0,
            "correct": 0,
            "solved": False,
            "per_entry": {
                "A1": {"correct": False, "predicted": "CATS"},
                "D1": {"correct": False, "predicted": "CVX"},
            },
        },
        "scores_by_round": [0.0, 0.5],
        "repair_rounds": 1,
        "arbitration_calls": 1,
        "repair_log": [
            {
                "round": 1,
                "pools": {
                    "A1": [
                        {"answer": "CAT", "confidence": "high", "verdict": "kept"},
                        {"answer": "CATS", "confidence": "low", "verdict": "deleted_length",
                         "reason": "4 letters, need 3"},
                        {"answer": "BAT", "confidence": "low", "verdict": "deleted_pattern",
                         "reason": "position 0 must be C"},
                    ]
                },
                "committed": {"A1": "CAT"},
                "arbitrated": {"D1": {"answer": "CVX", "from_pool": False}},
            }
        ],
    }

    row = annotate_row(score, result, StubLexicon())

    assert row["candidates_generated"] == 3
    assert row["deleted_length"] == 1
    assert row["deleted_pattern"] == 1
    assert row["deleted_tried"] == 0
    assert row["committed_mechanical"] == 1
    assert row["committed_arbitrated"] == 1
    assert row["outside_pool_answers"] == 1
    assert row["arbitration_calls"] == 1
    assert row["repair_fixed"] == 1          # A1 wrong -> right
    assert row["repair_broken"] == 0
    assert row["nonword_wrong"] == 1         # CVX wrong and not a word
    assert row["pre_repair_exact_match"] == 0.0


def test_annotate_row_stamps_where_the_truth_got_lost():
    """Wrong entries carry `truth_seen`; the row counts each outcome."""
    score = {
        "exact_match": 0.0,
        "correct": 0,
        "solved": False,
        "per_entry": {
            "A1": {"correct": False, "predicted": "CUB", "expected": "CAT"},
            "D1": {"correct": False, "predicted": "CVX", "expected": "COW"},
            "A2": {"correct": False, "predicted": "PEA", "expected": "POD"},
            "D2": {"correct": False, "predicted": "CXX", "expected": "COW"},
        },
    }
    result = {
        "repair_log": [
            {
                "round": 1,
                "pools": {
                    # Truth survived the filter here and still lost the pick.
                    "A1": [
                        {"answer": "CAT", "confidence": "high", "verdict": "kept"},
                        {"answer": "CUB", "confidence": "high", "verdict": "kept"},
                    ],
                    # Truth was proposed but a mechanical rule deleted it.
                    "D1": [
                        {"answer": "COW", "confidence": "low", "verdict": "deleted_pattern",
                         "reason": "position 0 must be C"},
                    ],
                    # Repaired, but the truth never appeared among the candidates.
                    "D2": [
                        {"answer": "CYY", "confidence": "low", "verdict": "kept"},
                    ],
                },
                "committed": {},
                "contested": [],
            }
        ],
    }

    row = annotate_row(score, result, StubLexicon())

    assert row["per_entry"]["A1"]["truth_seen"] == "lost_at_pick"
    assert row["per_entry"]["D1"]["truth_seen"] == "deleted_by_filter"
    assert row["per_entry"]["A2"]["truth_seen"] == "not_repaired"
    assert row["per_entry"]["D2"]["truth_seen"] == "never_generated"
    assert row["truth_lost_at_pick"] == 1
    assert row["truth_deleted"] == 1
    assert row["truth_never_generated"] == 1
    assert row["truth_not_repaired"] == 1
    # COW is in the stub lexicon (reachable by offers); POD is not.
    assert row["per_entry"]["D2"]["expected_in_lexicon"] is True
    assert row["per_entry"]["A2"]["expected_in_lexicon"] is False
    assert row["truth_never_generated_in_lexicon"] == 1


def test_never_generated_list_carries_lexicon_tags():
    from agent.evals.failures import render_never_generated

    rows = [
        {"puzzle": "p1", "key": "A1", "expected": "COW", "predicted": "CXX",
         "truth_seen": "never_generated", "expected_in_lexicon": True},
        {"puzzle": "p1", "key": "A2", "expected": "POD", "predicted": "PEA",
         "truth_seen": "never_generated", "expected_in_lexicon": False},
        {"puzzle": "p1", "key": "A3", "expected": "CAT", "predicted": "CUB",
         "truth_seen": "lost_at_pick", "expected_in_lexicon": True},
    ]
    text = render_never_generated(rows)
    assert "`p1 A1`: expected COW, got CXX [lexicon]" in text
    assert "`p1 A2`: expected POD, got PEA [not in lexicon]" in text
    assert "A3" not in text  # lost-at-pick rows belong to the other list


def test_annotate_row_tolerates_missing_repair_fields():
    """A puzzle solved on the first attempt has no repair log at all."""
    score = {"exact_match": 1.0, "correct": 2, "solved": True, "per_entry": {}}
    row = annotate_row(score, {}, StubLexicon())
    assert row["candidates_generated"] == 0
    assert row["repair_fixed"] == 0
    assert row["arbitration_calls"] == 0


def _row(**overrides):
    """A minimal per-puzzle score row in the pre-candidate-pool shape."""
    row = {
        "puzzle_id": "p1",
        "theme": "animals",
        "difficulty": "easy",
        "total": 10,
        "correct": 7,
        "exact_match": 0.7,
        "solved": False,
        "per_entry": {},
    }
    row.update(overrides)
    return row


def test_render_report_tolerates_legacy_rows():
    """Replaying a pre-candidate-pool results.json must not raise.

    Regression: this exact path KeyError'd on `arbitration_calls` the first
    time an archived run was re-rendered for its findings section.
    """
    report = render_report(aggregate([_row()]), "some-model", errors=0, failures=[])

    assert "overall exact-match: 0.700" in report
    # No pool counters recorded -> the candidate-pools section is omitted
    # entirely, not rendered as a block of zeros.
    assert "## candidate pools" not in report
    assert "arbitrate" not in report.splitlines()[4]


def test_propose_calls_prefers_the_real_counter_with_round_fallback():
    """Old runs made one propose call per round; seeded runs record the truth."""
    score = {"exact_match": 1.0, "correct": 2, "solved": True, "per_entry": {}}

    old = annotate_row(dict(score), {"repair_rounds": 2}, StubLexicon())
    assert old["propose_calls"] == 2

    seeded = annotate_row(dict(score), {"repair_rounds": 2, "propose_calls": 0}, StubLexicon())
    assert seeded["propose_calls"] == 0


def test_render_report_shows_real_propose_calls():
    row = _row(
        repair_rounds=2, propose_calls=0, arbitration_calls=1, candidates_generated=5
    )
    report = render_report(aggregate([row]), "some-model", errors=0, failures=[])

    assert "0 propose + 1 arbitrate" in report


def test_findings_heading_never_duplicates():
    """The analyst usually writes its own '## Findings'; ours is the fallback."""
    row = _row()

    with_own = render_report(
        aggregate([row]), "m", errors=0, failures=[], findings="## Findings\n\nText."
    )
    assert with_own.lower().count("## findings") == 1
    assert "## Findings" in with_own  # the analyst's heading survives

    headerless = render_report(
        aggregate([row]), "m", errors=0, failures=[], findings="Plain text."
    )
    assert headerless.lower().count("## findings") == 1


def test_render_report_shows_candidate_pools_when_recorded():
    row = _row(
        candidates_generated=20,
        deleted_length=3,
        deleted_tried=1,
        deleted_pattern=2,
        committed_mechanical=4,
        committed_arbitrated=2,
        outside_pool_answers=1,
        arbitration_calls=2,
        repair_rounds=2,
    )
    report = render_report(aggregate([row]), "some-model", errors=0, failures=[])

    assert "## candidate pools" in report
    assert "committed by arbitration: 2 (2 calls, 1 outside pool)" in report
    assert "2 propose + 2 arbitrate" in report
