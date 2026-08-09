"""Sweep the crossword corpus and report solver accuracy by slice.

    uv run python scripts/run_eval.py --limit 3
    uv run python scripts/run_eval.py --difficulty easy --model gpt-5.4-mini

Writes `eval_results/<timestamp>/results.json` (full per-entry detail),
`failures.json` (classified wrong answers), and `report.md` (summary tables).
Aggregation and rendering live in `agent.report`; this script only selects
puzzles, drives the graph, and writes files.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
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

from agent.candidates import KEPT  # noqa: E402
from agent.failures import classify_failures  # noqa: E402
from agent.graph import graph  # noqa: E402
from agent.lexicon import get_lexicon  # noqa: E402
from agent.puzzle import list_puzzle_ids, load_puzzle  # noqa: E402
from agent.reflect import reflect  # noqa: E402
from agent.report import aggregate, render_report  # noqa: E402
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


def _annotate(score: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    """Fold graph output into the score row the aggregator expects."""
    pre = result.get("initial_score") or {}
    score["pre_repair_exact_match"] = pre.get("exact_match", score.get("exact_match", 0.0))
    score["pre_repair_correct"] = pre.get("correct", score.get("correct", 0))
    score["pre_repair_solved"] = pre.get("solved", score.get("solved", False))
    # Full pre-repair detail: without per_entry there is no way to tell which
    # answers repair fixed and which it broke.
    score["pre_repair_per_entry"] = pre.get("per_entry", {})
    score["round_scores"] = result.get("scores_by_round", [])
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

    # Candidate-pool counters: is the propose/filter/commit mechanism firing,
    # and how often does a decision need the arbitration call?
    lex = get_lexicon()
    score["nonword_wrong"] = sum(
        1
        for v in post_e.values()
        if not v["correct"] and v["predicted"] and not lex.is_word(v["predicted"])
    )
    trace = result.get("repair_log") or []
    score["trace"] = trace
    score["candidates_generated"] = sum(
        len(cands) for t in trace for cands in (t.get("pools") or {}).values()
    )
    deleted: Dict[str, int] = {}
    for t in trace:
        for cands in (t.get("pools") or {}).values():
            for c in cands:
                if c["verdict"] != KEPT:
                    deleted[c["status"]] = deleted.get(c["status"], 0) + 1
    score["deleted_length"] = deleted.get("deleted_length", 0)
    score["deleted_tried"] = deleted.get("deleted_tried", 0)
    score["deleted_pattern"] = deleted.get("deleted_pattern", 0)
    score["committed_mechanical"] = sum(len(t.get("committed") or {}) for t in trace)
    arb = [t.get("arbitrated") or {} for t in trace]
    score["committed_arbitrated"] = sum(len(a) for a in arb)
    score["outside_pool_answers"] = sum(
        1 for a in arb for v in a.values() if not v.get("from_pool")
    )
    score["arbitration_calls"] = result.get("arbitration_calls", 0)
    return score


async def run_one(puzzle: Any, model: str, sem: asyncio.Semaphore) -> Dict[str, Any]:
    """Run the graph for one puzzle, converting failures into a recorded error."""
    async with sem:
        try:
            result = await graph.ainvoke(
                {"puzzle_id": puzzle.id, "model": model},
                config=trace_config(puzzle, model),
            )
            score = _annotate(result.get("score") or {}, result)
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

    agg = aggregate(list(scores))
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
