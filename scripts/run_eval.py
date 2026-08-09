"""Sweep the crossword corpus and report solver accuracy by slice.

    uv run python scripts/run_eval.py --limit 3
    uv run python scripts/run_eval.py --difficulty easy --model gpt-5.4-mini

Writes `eval_results/<timestamp>/results.json` (full per-entry detail) and
`report.md` (the summary tables).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv
from langchain_core.callbacks import get_usage_metadata_callback

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

# .env is loaded by `langgraph dev` and by pytest, but nothing loads it for a
# bare script run -- so do it here, before anything reads OPENAI_API_KEY.
load_dotenv(REPO_ROOT / ".env")

from agent.failures import classify_failures, cross_tab, render_table  # noqa: E402
from agent.graph import graph  # noqa: E402
from agent.lexicon import get_lexicon  # noqa: E402
from agent.puzzle import list_puzzle_ids, load_puzzle  # noqa: E402
from agent.reflect import reflect  # noqa: E402
from agent.solve import DEFAULT_MODEL  # noqa: E402
from agent.tracing import trace_config  # noqa: E402


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--limit", type=int, help="only run the first N puzzles")
    p.add_argument("--theme", help="only puzzles with this theme")
    p.add_argument("--difficulty", help="only puzzles with this difficulty")
    p.add_argument("--model", default=DEFAULT_MODEL, help=f"model id (default {DEFAULT_MODEL})")
    p.add_argument("--concurrency", type=int, default=5, help="parallel puzzles (default 5)")
    p.add_argument("--out", type=Path, default=REPO_ROOT / "eval_results")
    p.add_argument(
        "--no-reflect", action="store_true", help="skip the post-sweep analyst LLM call"
    )
    return p.parse_args()


def select_puzzles(args: argparse.Namespace) -> List[Any]:
    """Load and filter the corpus according to the CLI filters."""
    puzzles = [load_puzzle(pid) for pid in list_puzzle_ids()]
    if args.theme:
        puzzles = [p for p in puzzles if p.theme == args.theme]
    if args.difficulty:
        puzzles = [p for p in puzzles if p.difficulty == args.difficulty]
    if args.limit:
        puzzles = puzzles[: args.limit]
    return puzzles


async def run_one(puzzle: Any, model: str, sem: asyncio.Semaphore) -> Dict[str, Any]:
    """Run the graph for one puzzle, converting failures into a recorded error."""
    async with sem:
        try:
            result = await graph.ainvoke(
                {"puzzle_id": puzzle.id, "model": model},
                config=trace_config(puzzle, model),
            )
            score = result.get("score") or {}
            pre = result.get("score_pre_repair") or {}
            score["pre_repair_exact_match"] = pre.get("exact_match", score.get("exact_match", 0.0))
            score["pre_repair_correct"] = pre.get("correct", score.get("correct", 0))
            score["pre_repair_solved"] = pre.get("solved", score.get("solved", False))
            # Full pre-repair detail: without per_entry there is no way to tell
            # which answers repair fixed and which it broke.
            score["pre_repair_per_entry"] = pre.get("per_entry", {})
            score["round_scores"] = result.get("round_scores", [])
            score["repair_rounds"] = result.get("repair_rounds", 0)

            post_e, pre_e = score.get("per_entry", {}), score["pre_repair_per_entry"]
            score["repair_fixed"] = sum(
                1
                for k, v in post_e.items()
                if v["correct"] and not (pre_e.get(k) or {}).get("correct", False)
            )
            score["repair_broken"] = sum(
                1
                for k, v in post_e.items()
                if not v["correct"] and (pre_e.get(k) or {}).get("correct", False)
            )

            # Lexicon counters: is the mechanism (fewer invented non-words,
            # answers taken from offered lists) actually firing?
            lex = get_lexicon()
            score["nonword_wrong"] = sum(
                1
                for v in post_e.values()
                if not v["correct"] and v["predicted"] and not lex.is_word(v["predicted"])
            )
            offers = result.get("offers") or {}
            score["candidate_lists_shown"] = len(offers)
            score["answer_from_list"] = sum(
                1
                for k, shown in offers.items()
                if (post_e.get(k) or {}).get("predicted") in shown
            )
            delta = score["exact_match"] - score["pre_repair_exact_match"]
            print(
                f"  {puzzle.id:<32} em={score.get('exact_match', 0):.2f} "
                f"(pre {score['pre_repair_exact_match']:.2f}, {delta:+.2f}) "
                f"r{score['repair_rounds']} {'SOLVED' if score.get('solved') else ''}"
            )
            return score
        except Exception as exc:  # noqa: BLE001 - one bad puzzle must not kill the sweep
            print(f"  {puzzle.id:<32} ERROR {type(exc).__name__}: {exc}")
            return {
                "puzzle_id": puzzle.id,
                "theme": puzzle.theme,
                "difficulty": puzzle.difficulty,
                "total": len(puzzle.entries),
                "correct": 0,
                "exact_match": 0.0,
                "solved": False,
                "pre_repair_exact_match": 0.0,
                "pre_repair_correct": 0,
                "pre_repair_solved": False,
                "repair_rounds": 0,
                "error": f"{type(exc).__name__}: {exc}",
                "per_entry": {},
            }


def _aggregate(scores: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Roll per-puzzle scores into overall and per-slice summaries."""

    def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        entries = sum(r["total"] for r in rows)
        correct = sum(r["correct"] for r in rows)
        pre_correct = sum(r.get("pre_repair_correct", r["correct"]) for r in rows)
        solved = sum(1 for r in rows if r["solved"])
        return {
            "puzzles": len(rows),
            "entries": entries,
            "correct": correct,
            "exact_match": (correct / entries) if entries else 0.0,
            "pre_repair_correct": pre_correct,
            "pre_repair_exact_match": (pre_correct / entries) if entries else 0.0,
            "solved": solved,
            "pre_repair_solved": sum(1 for r in rows if r.get("pre_repair_solved")),
            "solve_rate": (solved / len(rows)) if rows else 0.0,
            "repair_calls": sum(r.get("repair_rounds", 0) for r in rows),
            "repair_fixed": sum(r.get("repair_fixed", 0) for r in rows),
            "repair_broken": sum(r.get("repair_broken", 0) for r in rows),
            "nonword_wrong": sum(r.get("nonword_wrong", 0) for r in rows),
            "candidate_lists_shown": sum(r.get("candidate_lists_shown", 0) for r in rows),
            "answer_from_list": sum(r.get("answer_from_list", 0) for r in rows),
        }

    by: Dict[str, Dict[str, Any]] = {}
    for dimension in ("difficulty", "theme"):
        buckets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for row in scores:
            buckets[row.get(dimension, "unknown")].append(row)
        by[dimension] = {k: summarize(v) for k, v in sorted(buckets.items())}

    # Entry-weighted exact-match after each round. A puzzle that converged early
    # carries its final value forward, so the curve compares like with like.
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

    return {"overall": summarize(scores), "by": by, "round_curve": curve}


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
        f"- repair calls: {o['repair_calls']} (on top of {o['puzzles']} solve calls)",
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
        "## lexicon",
        "",
        "```",
        f"non-word wrong answers  : {o['nonword_wrong']}   (baseline run had ~28)",
        f"candidate lists shown   : {o['candidate_lists_shown']}",
        f"final answer from list  : {o['answer_from_list']}",
        "```",
        "",
        "## failure modes (post-repair)",
        "",
        render_table(failures),
        "",
        "### by difficulty",
        "",
        cross_tab(failures, "difficulty"),
        "",
    ]
    if findings:
        lines += ["## findings", "", findings, ""]
    if errors:
        lines += [f"> {errors} puzzle(s) errored and are counted as 0.", ""]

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
    return "\n".join(lines)


async def main() -> None:
    """Run the sweep and write results."""
    args = parse_args()
    puzzles = select_puzzles(args)
    if not puzzles:
        print("no puzzles matched the filters")
        return

    print(f"running {len(puzzles)} puzzle(s) on {args.model} (concurrency {args.concurrency})")
    sem = asyncio.Semaphore(args.concurrency)
    # Token totals for the whole sweep, so model comparisons can be judged on
    # cost per point, not headline alone. Tokens only -- pricing changes and is
    # the reader's multiplication to do.
    with get_usage_metadata_callback() as usage_cb:
        scores = await asyncio.gather(*(run_one(p, args.model, sem) for p in puzzles))
    usage = {
        model: {
            "input_tokens": u.get("input_tokens", 0),
            "output_tokens": u.get("output_tokens", 0),
            "total_tokens": u.get("total_tokens", 0),
        }
        for model, u in (usage_cb.usage_metadata or {}).items()
    }

    agg = _aggregate(list(scores))
    errors = sum(1 for s in scores if s.get("error"))

    by_id = {p.id: p for p in puzzles}
    failures: List[Dict[str, Any]] = []
    for s in scores:
        puzzle = by_id.get(s["puzzle_id"])
        if puzzle is not None and s.get("per_entry"):
            failures += classify_failures(puzzle, s["per_entry"])

    findings = ""
    if not args.no_reflect and failures:
        print("\nreflecting on failures...")
        try:
            findings = await reflect(failures, agg, model=args.model)
        except Exception as exc:  # noqa: BLE001 - analysis must not sink the run
            print(f"  reflection failed: {type(exc).__name__}: {exc}")

    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out: Path = args.out / stamp
    out.mkdir(parents=True, exist_ok=True)

    (out / "results.json").write_text(
        json.dumps(
            {"model": args.model, "usage": usage, "aggregate": agg, "puzzles": list(scores)},
            indent=2,
        ),
        encoding="utf-8",
    )
    (out / "failures.json").write_text(json.dumps(failures, indent=2), encoding="utf-8")
    report = render_report(agg, args.model, errors, failures, findings, usage)
    (out / "report.md").write_text(report, encoding="utf-8")

    print("\n" + report)
    print(f"wrote {out}")


if __name__ == "__main__":
    asyncio.run(main())
