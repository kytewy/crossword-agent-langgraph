"""Report rendering over both current and legacy result shapes."""

from agent.report import aggregate, render_report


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
