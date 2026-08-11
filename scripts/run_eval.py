"""Sweep the crossword corpus and report solver accuracy by slice.

    uv run python scripts/run_eval.py --limit 3
    uv run python scripts/run_eval.py --difficulty easy --model gpt-5.4-mini

Writes `eval_results/<timestamp>/results.json` (full per-entry detail),
`failures.json` (classified wrong answers), and `report.md` (summary tables).
Aggregation and rendering live in `agent.evals.report`; this script only selects
puzzles, drives the graph, and writes files.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any, Dict, List

from langchain_core.callbacks import get_usage_metadata_callback

import common  # isort: skip -- puts src/ on sys.path and loads .env; must precede `agent` imports

from agent.domain.failures import classify_failures
from agent.domain.lexicon import get_lexicon
from agent.domain.puzzle import list_puzzle_ids, load_puzzle
from agent.evals.reflect import reflect
from agent.evals.report import aggregate, annotate_row, render_report
from agent.graph import graph
from agent.llm import DEFAULT_MODEL
from agent.tracing import trace_config


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--limit", type=int, help="only run the first N puzzles")
    p.add_argument("--theme", help="only puzzles with this theme")
    p.add_argument("--difficulty", help="only puzzles with this difficulty")
    p.add_argument("--model", default=DEFAULT_MODEL, help=f"model id (default {DEFAULT_MODEL})")
    p.add_argument("--concurrency", type=int, default=5, help="parallel puzzles (default 5)")
    p.add_argument(
        "--max-repair-rounds",
        type=int,
        default=None,
        help="repair round cap (default: the graph's own cap of 2)",
    )
    p.add_argument(
        "--arbitrate-model",
        default=None,
        help="model id for the arbitration call only (default: same as --model)",
    )
    p.add_argument("--out", type=Path, default=common.REPO_ROOT / "eval_results")
    p.add_argument(
        "--no-reflect", action="store_true", help="skip the post-sweep analyst LLM call"
    )
    return p.parse_args()


def select_puzzles(args: argparse.Namespace) -> List[Any]:
    """Load and filter the corpus according to the CLI filters."""
    puzzles = [load_puzzle(pid) for pid in list_puzzle_ids()]
    for attribute in ("theme", "difficulty"):
        wanted = getattr(args, attribute)
        if wanted:
            puzzles = [p for p in puzzles if getattr(p, attribute) == wanted]
    if args.limit:
        puzzles = puzzles[: args.limit]
    return puzzles


async def run_one(
    puzzle: Any, model: str, context: Dict[str, Any] | None, sem: asyncio.Semaphore
) -> Dict[str, Any]:
    """Run the graph for one puzzle, converting failures into a recorded error."""
    async with sem:
        try:
            result = await graph.ainvoke(
                {"puzzle_id": puzzle.id, "model": model},
                config=trace_config(puzzle, model),
                context=context,
            )
            score = annotate_row(result.get("score") or {}, result, get_lexicon())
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


def _classified_failures(
    puzzles: List[Any], scores: List[Dict[str, Any]]
) -> List[Dict[str, Any]]:
    """Classify every wrong entry across the sweep's scored puzzles."""
    by_id = {p.id: p for p in puzzles}
    failures: List[Dict[str, Any]] = []
    for s in scores:
        puzzle = by_id.get(s["puzzle_id"])
        if puzzle is not None and s.get("per_entry"):
            failures += classify_failures(puzzle, s["per_entry"], s.get("trace"))
    return failures


async def _maybe_reflect(
    args: argparse.Namespace, failures: List[Dict[str, Any]], agg: Dict[str, Any]
) -> str:
    """Run the post-sweep analyst unless disabled; return its findings or ""."""
    if args.no_reflect or not failures:
        return ""
    print("\nreflecting on failures...")
    try:
        return await reflect(failures, agg, model=args.model)
    except Exception as exc:  # noqa: BLE001 - analysis must not sink the run
        print(f"  reflection failed: {type(exc).__name__}: {exc}")
        return ""


def _write_outputs(
    out: Path,
    args: argparse.Namespace,
    usage: Dict[str, Dict[str, int]],
    agg: Dict[str, Any],
    scores: List[Dict[str, Any]],
    failures: List[Dict[str, Any]],
    findings: str,
    errors: int,
) -> str:
    """Write results.json, failures.json, and report.md; return the report text."""
    (out / "results.json").write_text(
        json.dumps(
            {
                "model": args.model,
                "max_repair_rounds": args.max_repair_rounds,
                "arbitrate_model": args.arbitrate_model,
                "usage": usage,
                "aggregate": agg,
                "puzzles": scores,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (out / "failures.json").write_text(json.dumps(failures, indent=2), encoding="utf-8")
    report = render_report(agg, args.model, errors, failures, findings, usage)
    (out / "report.md").write_text(report, encoding="utf-8")
    return report


async def main() -> None:
    """Run the sweep and write results."""
    args = parse_args()
    puzzles = select_puzzles(args)
    if not puzzles:
        print("no puzzles matched the filters")
        return

    print(f"running {len(puzzles)} puzzle(s) on {args.model} (concurrency {args.concurrency})")
    sem = asyncio.Semaphore(args.concurrency)
    context = {
        key: value
        for key, value in (
            ("max_repair_rounds", args.max_repair_rounds),
            ("arbitrate_model", args.arbitrate_model),
        )
        if value is not None
    }
    # Token totals for the whole sweep, so model comparisons can be judged on
    # cost per point, not headline alone. Tokens only -- pricing changes and is
    # the reader's multiplication to do.
    with get_usage_metadata_callback() as usage_cb:
        scores = await asyncio.gather(
            *(run_one(p, args.model, context or None, sem) for p in puzzles)
        )
    usage = common.usage_totals(usage_cb)

    agg = aggregate(list(scores))
    errors = sum(1 for s in scores if s.get("error"))
    failures = _classified_failures(puzzles, list(scores))
    findings = await _maybe_reflect(args, failures, agg)

    out = common.make_run_dir(args.out)
    report = _write_outputs(out, args, usage, agg, list(scores), failures, findings, errors)

    print("\n" + report)
    print(f"wrote {out}")


if __name__ == "__main__":
    asyncio.run(main())
