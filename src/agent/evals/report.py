"""Aggregate per-puzzle scores and render the eval report.

Sits between the graph's per-puzzle output and `report.md`: `aggregate` rolls
scores into overall and per-slice summaries plus the per-round gain curve, and
`render_report` turns those into the markdown the runner writes. Pure functions
over dicts -- no I/O, no model calls -- so the whole reporting surface is unit
testable without a sweep.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import UTC, datetime
from typing import Any, Dict, List

from agent.domain.candidates import DELETED_LENGTH, DELETED_PATTERN, DELETED_TRIED, KEPT
from agent.domain.failures import (
    DELETED_BY_FILTER,
    LOST_AT_PICK,
    NEVER_GENERATED,
    NOT_REPAIRED,
    truth_in_trace,
)
from agent.domain.score import count_flips
from agent.evals.failures import (
    cross_tab,
    render_missed_picks,
    render_never_generated,
    render_table,
)


def _pre_repair_fields(score: Dict[str, Any], result: Dict[str, Any]) -> None:
    """Copy the pre-repair snapshot and per-round call counts onto the row."""
    pre = result.get("initial_score") or {}
    # Legacy fallback: rows from before the repair loop carry no initial_score,
    # so the post-repair value stands in for the pre-repair one.
    for name, default in (("exact_match", 0.0), ("correct", 0), ("solved", False)):
        score[f"pre_repair_{name}"] = pre.get(name, score.get(name, default))
    # Full pre-repair detail: without per_entry there is no way to tell which
    # answers repair fixed and which it broke.
    score["pre_repair_per_entry"] = pre.get("per_entry", {})
    score["round_scores"] = result.get("scores_by_round", [])
    score["repair_rounds"] = result.get("repair_rounds", 0)
    # One propose call per round, so repair_rounds is the count; legacy rows
    # from the removed seeded-solve experiment carry their own real number.
    score["propose_calls"] = result.get("propose_calls", result.get("repair_rounds", 0))


def _repair_delta_fields(score: Dict[str, Any], result: Dict[str, Any]) -> None:
    """Copy grade's fixed/broken counts; compute them only for legacy rows.

    New runs carry `repair_summary` from the grade node -- the single source.
    Rows replayed from old results.json predate it, so the shared counter
    re-derives the numbers from the per-entry diffs.
    """
    summary = result.get("repair_summary") or {}
    if "entries_fixed" in summary:
        score["repair_fixed"] = summary["entries_fixed"]
        score["repair_broken"] = summary["entries_broken"]
        return
    post_e, pre_e = score.get("per_entry", {}), score["pre_repair_per_entry"]
    score["repair_fixed"] = count_flips(post_e, pre_e, to_correct=True)
    score["repair_broken"] = count_flips(post_e, pre_e, to_correct=False)


def _deleted_by_verdict(repair_log: List[Dict[str, Any]]) -> Counter:
    """Count filter-deleted candidates per verdict across the whole log."""
    return Counter(
        c["verdict"]
        for t in repair_log
        for cands in (t.get("pools") or {}).values()
        for c in cands
        if c["verdict"] != KEPT
    )


def _arbitration_fields(
    score: Dict[str, Any], result: Dict[str, Any], repair_log: List[Dict[str, Any]]
) -> None:
    """Count arbitration commits, and how often they went outside the pool."""
    arb = [t.get("arbitrated") or {} for t in repair_log]
    score["committed_arbitrated"] = sum(len(a) for a in arb)
    score["outside_pool_answers"] = sum(
        1 for a in arb for v in a.values() if not v.get("from_pool")
    )
    score["arbitration_calls"] = result.get("arbitration_calls", 0)


def _nonword_wrong(per_entry: Dict[str, Any], lexicon: Any) -> int:
    """Count wrong answers that are not real words -- invented under length pressure."""
    return sum(
        1
        for v in per_entry.values()
        if not v["correct"] and v["predicted"] and not lexicon.is_word(v["predicted"])
    )


def _pool_telemetry_fields(
    score: Dict[str, Any], result: Dict[str, Any], lexicon: Any
) -> None:
    """Tally the candidate-pool counters.

    They answer: is the propose/filter/commit mechanism firing, and how often
    does a decision need the arbitration call?
    """
    score["nonword_wrong"] = _nonword_wrong(score.get("per_entry", {}), lexicon)
    repair_log = result.get("repair_log") or []
    score["trace"] = repair_log
    score["candidates_generated"] = sum(
        len(cands) for t in repair_log for cands in (t.get("pools") or {}).values()
    )
    deleted = _deleted_by_verdict(repair_log)
    score["deleted_length"] = deleted[DELETED_LENGTH]
    score["deleted_tried"] = deleted[DELETED_TRIED]
    score["deleted_pattern"] = deleted[DELETED_PATTERN]
    score["committed_mechanical"] = sum(len(t.get("committed") or {}) for t in repair_log)
    _arbitration_fields(score, result, repair_log)
    _truth_fields(score, repair_log, lexicon)


# truth_seen outcome -> the summed row counter it lands in.
_TRUTH_COUNTERS = {
    LOST_AT_PICK: "truth_lost_at_pick",
    DELETED_BY_FILTER: "truth_deleted",
    NEVER_GENERATED: "truth_never_generated",
    NOT_REPAIRED: "truth_not_repaired",
}


def _truth_fields(
    score: Dict[str, Any], repair_log: List[Dict[str, Any]], lexicon: Any
) -> None:
    """Stamp each wrong entry with how close repair came to the correct answer.

    Splits the wrong entries into generation failures (truth never among the
    candidates) and selection failures (truth in hand, pick went elsewhere) --
    the split that decides where the next improvement belongs. Each wrong
    entry also records whether its truth is in the lexicon: an in-lexicon
    never-generated answer is reachable by pattern offers, an absent one only
    by the model.
    """
    counts = Counter()
    reachable = 0
    for key, info in (score.get("per_entry") or {}).items():
        if info.get("correct"):
            continue
        outcome = truth_in_trace(repair_log, key, info.get("expected", ""))
        info["truth_seen"] = outcome
        info["expected_in_lexicon"] = bool(lexicon.is_word(info.get("expected", "")))
        counts[outcome] += 1
        if outcome == NEVER_GENERATED and info["expected_in_lexicon"]:
            reachable += 1
    for outcome, field in _TRUTH_COUNTERS.items():
        score[field] = counts[outcome]
    score["truth_never_generated_in_lexicon"] = reachable


def annotate_row(
    score: Dict[str, Any], result: Dict[str, Any], lexicon: Any
) -> Dict[str, Any]:
    """Fold one puzzle's graph output into the score row the aggregator expects.

    Lives here rather than in the runner so it is unit-tested: a repair-log
    field rename once shipped green because this logic had no test reach, then
    crashed every repair puzzle in a live sweep (KeyError: 'status').
    """
    _pre_repair_fields(score, result)
    _repair_delta_fields(score, result)
    _pool_telemetry_fields(score, result, lexicon)
    return score


# Per-puzzle counters that aggregate by plain summation, absent-means-zero.
# Keys with a legacy fallback (`pre_repair_correct` falls back to `correct`,
# `propose_calls` to `repair_rounds`) stay written out in `summarize`.
_SUMMED_KEYS = (
    "repair_fixed",
    "repair_broken",
    "nonword_wrong",
    "candidates_generated",
    "deleted_length",
    "deleted_tried",
    "deleted_pattern",
    "committed_mechanical",
    "committed_arbitrated",
    "outside_pool_answers",
    "arbitration_calls",
    "truth_lost_at_pick",
    "truth_deleted",
    "truth_never_generated",
    "truth_never_generated_in_lexicon",
    "truth_not_repaired",
)


def _rate(numerator: float, denominator: float) -> float:
    """Return the ratio, or 0.0 for an empty denominator."""
    return numerator / denominator if denominator else 0.0


def _headline(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compute the accuracy headline: entry and puzzle rates, pre- and post-repair."""
    entries = sum(r["total"] for r in rows)
    correct = sum(r["correct"] for r in rows)
    pre_correct = sum(r.get("pre_repair_correct", r["correct"]) for r in rows)
    solved = sum(1 for r in rows if r["solved"])
    return {
        "puzzles": len(rows),
        "entries": entries,
        "correct": correct,
        "exact_match": _rate(correct, entries),
        "pre_repair_correct": pre_correct,
        "pre_repair_exact_match": _rate(pre_correct, entries),
        "solved": solved,
        "pre_repair_solved": sum(1 for r in rows if r.get("pre_repair_solved")),
        "solve_rate": _rate(solved, len(rows)),
    }


def _call_counts(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Sum the repair-call counters, with their legacy fallbacks."""
    return {
        "repair_calls": sum(r.get("repair_rounds", 0) for r in rows),
        "propose_calls": sum(
            r.get("propose_calls", r.get("repair_rounds", 0)) for r in rows
        ),
        **{key: sum(r.get(key, 0) for r in rows) for key in _SUMMED_KEYS},
    }


def _summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Roll a set of per-puzzle rows into one summary dict."""
    return {**_headline(rows), **_call_counts(rows)}


def _by_slice(scores: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Summarize the scores bucketed by each slice dimension."""
    by: Dict[str, Dict[str, Any]] = {}
    for dimension in ("difficulty", "theme"):
        buckets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for row in scores:
            buckets[row.get(dimension, "unknown")].append(row)
        by[dimension] = {k: _summarize(v) for k, v in sorted(buckets.items())}
    return by


def _round_curve(scores: List[Dict[str, Any]]) -> List[float]:
    """Entry-weighted exact-match after each round.

    A puzzle that converged early carries its final value forward, so the
    curve compares like with like.
    """
    max_rounds = max((len(r.get("round_scores") or []) for r in scores), default=0)
    curve: List[float] = []
    for i in range(max_rounds):
        correct = entries = 0.0
        for row in scores:
            rs = row.get("round_scores") or []
            if not rs:
                continue
            correct += rs[min(i, len(rs) - 1)] * row["total"]
            entries += row["total"]
        curve.append(correct / entries if entries else 0.0)
    return curve


def aggregate(scores: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Roll per-puzzle scores into overall and per-slice summaries."""
    return {
        "overall": _summarize(scores),
        "by": _by_slice(scores),
        "round_curve": _round_curve(scores),
    }


def render_round_gain(agg: Dict[str, Any]) -> str:
    """Show entry-weighted exact-match after each round.

    Attributing gain per round is what decides whether the round cap is set
    right -- if the last round is still earning its calls, the cap is cutting
    work short; if it is negative, it is destroying value.
    """
    rounds = agg.get("round_curve") or []
    if len(rounds) < 2:
        return ""
    lines = ["per-round exact-match:", "", "```"]
    prev = rounds[0]
    lines.append(f"after solve    : {rounds[0]:.3f}")
    for i, value in enumerate(rounds[1:], start=1):
        lines.append(f"after repair {i}: {value:.3f}   ({value - prev:+.3f})")
        prev = value
    lines.append("```")
    return "\n".join(lines)


def _candidate_pool_section(o: Dict[str, Any]) -> List[str]:
    """Render the candidate-pool telemetry block.

    The counters only exist for runs of the candidate-pool architecture;
    replaying an older run's results must not render a block of zeros.
    """
    if not (o.get("candidates_generated") or o.get("arbitration_calls")):
        return []
    return [
        "## candidate pools",
        "",
        "```",
        f"candidates generated    : {o['candidates_generated']}",
        f"deleted: wrong length   : {o['deleted_length']}",
        f"deleted: already tried  : {o['deleted_tried']}",
        f"deleted: pattern clash  : {o['deleted_pattern']}",
        f"committed mechanically  : {o['committed_mechanical']}",
        f"committed by arbitration: {o['committed_arbitrated']} "
        f"({o['arbitration_calls']} calls, {o['outside_pool_answers']} outside pool)",
        f"non-word wrong answers  : {o['nonword_wrong']}",
        "```",
        "",
    ]


def _truth_section(o: Dict[str, Any], failures: List[Dict[str, Any]]) -> List[str]:
    """Render where the correct answers got lost, when the run recorded traces.

    The lost-at-pick list is the actionable part: every line is a slot where
    the right answer was generated, survived the filter, and lost anyway.
    """
    counters = {field: o.get(field, 0) for field in _TRUTH_COUNTERS.values()}
    if not any(counters.values()):
        return []
    never = f"asked, never generated    : {counters['truth_never_generated']}"
    if counters["truth_never_generated"]:
        never += f" ({o.get('truth_never_generated_in_lexicon', 0)} in lexicon)"
    lines = [
        "### was the right answer ever in hand?",
        "",
        "```",
        f"in hand, lost at the pick : {counters['truth_lost_at_pick']}",
        f"deleted by the filter     : {counters['truth_deleted']}",
        never,
        f"never entered repair      : {counters['truth_not_repaired']}",
        "```",
        "",
    ]
    for block in (render_missed_picks(failures), render_never_generated(failures)):
        if block:
            lines += [block, ""]
    return lines


def _call_summary_line(o: Dict[str, Any]) -> str:
    """Render the repair-call headline: propose (+ arbitrate) over the solves."""
    line = f"- repair calls: {o.get('propose_calls', o['repair_calls'])} propose"
    if o.get("arbitration_calls"):
        line += f" + {o['arbitration_calls']} arbitrate"
    return line + f" (on top of {o['puzzles']} solve calls)"


def _slice_tables(agg: Dict[str, Any]) -> List[str]:
    """Render the by-difficulty and by-theme markdown tables."""
    lines: List[str] = []
    for dimension in ("difficulty", "theme"):
        lines += [
            f"## by {dimension}",
            "",
            f"| {dimension} | puzzles | exact-match | solved |",
            "| --- | ---: | ---: | ---: |",
        ]
        for name, s in agg["by"][dimension].items():
            lines.append(
                f"| {name} | {s['puzzles']} | {s['exact_match']:.3f} "
                f"| {s['solved']}/{s['puzzles']} |"
            )
        lines.append("")
    return lines


def _findings_section(findings: str) -> List[str]:
    """Keep the analyst's own Findings heading when it wrote one.

    The analyst usually opens with "## Findings"; adding our header on top of
    that rendered a duplicate. Ours is only the fallback for headerless text.
    """
    first_line = findings.lstrip().splitlines()[0].lower()
    if first_line.startswith("#") and "findings" in first_line:
        return [findings, ""]
    return ["## findings", "", findings, ""]


def render_report(
    agg: Dict[str, Any],
    model: str,
    errors: int,
    failures: List[Dict[str, Any]],
    findings: str = "",
    usage: Dict[str, Dict[str, int]] | None = None,
) -> str:
    """Render the markdown summary."""
    o = agg["overall"]
    gain = o["exact_match"] - o["pre_repair_exact_match"]
    lines = [
        "# Crossword eval",
        "",
        f"- model: `{model}`",
        f"- run: {datetime.now(UTC).isoformat(timespec='seconds')}",
        _call_summary_line(o),
        *[
            f"- tokens ({m}): {u['input_tokens']:,} in / {u['output_tokens']:,} out"
            for m, u in (usage or {}).items()
        ],
        "",
        f"**overall exact-match: {o['exact_match']:.3f}** "
        f"({o['correct']}/{o['entries']} entries)",
        "",
        f"**full-puzzle solved: {o['solve_rate']:.3f}** "
        f"({o['solved']}/{o['puzzles']} puzzles)",
        "",
        "## repair gain",
        "",
        "```",
        f"exact-match  pre-repair : {o['pre_repair_exact_match']:.3f}",
        f"exact-match  post-repair: {o['exact_match']:.3f}",
        f"             gain       : {gain:+.3f}",
        f"solved       pre-repair : {o['pre_repair_solved']}/{o['puzzles']}",
        f"solved       post-repair: {o['solved']}/{o['puzzles']}",
        "",
        f"entries      fixed      : {o['repair_fixed']}",
        f"             broken     : {o['repair_broken']}",
        f"             net        : {o['repair_fixed'] - o['repair_broken']:+d}",
        "```",
        "",
        render_round_gain(agg),
        "",
        *_candidate_pool_section(o),
        "## failure modes (post-repair)",
        "",
        render_table(failures),
        "",
        *_truth_section(o, failures),
        "### by difficulty",
        "",
        cross_tab(failures, "difficulty"),
        "",
    ]
    if findings:
        lines += _findings_section(findings)
    if errors:
        lines += [f"> {errors} puzzle(s) errored and are counted as 0.", ""]

    lines += _slice_tables(agg)
    return "\n".join(lines)
