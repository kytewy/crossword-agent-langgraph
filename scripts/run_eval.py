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

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

# .env is loaded by `langgraph dev` and by pytest, but nothing loads it for a
# bare script run -- so do it here, before anything reads OPENAI_API_KEY.
load_dotenv(REPO_ROOT / ".env")

from agent.graph import graph  # noqa: E402
from agent.puzzle import list_puzzle_ids, load_puzzle  # noqa: E402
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
            print(
                f"  {puzzle.id:<32} em={score.get('exact_match', 0):.2f} "
                f"{'SOLVED' if score.get('solved') else ''}"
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
                "error": f"{type(exc).__name__}: {exc}",
                "per_entry": {},
            }


def _aggregate(scores: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Roll per-puzzle scores into overall and per-slice summaries."""

    def summarize(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        entries = sum(r["total"] for r in rows)
        correct = sum(r["correct"] for r in rows)
        solved = sum(1 for r in rows if r["solved"])
        return {
            "puzzles": len(rows),
            "entries": entries,
            "correct": correct,
            "exact_match": (correct / entries) if entries else 0.0,
            "solved": solved,
            "solve_rate": (solved / len(rows)) if rows else 0.0,
        }

    by: Dict[str, Dict[str, Any]] = {}
    for dimension in ("difficulty", "theme"):
        buckets: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for row in scores:
            buckets[row.get(dimension, "unknown")].append(row)
        by[dimension] = {k: summarize(v) for k, v in sorted(buckets.items())}

    return {"overall": summarize(scores), "by": by}


def render_report(agg: Dict[str, Any], model: str, errors: int) -> str:
    """Render the markdown summary."""
    o = agg["overall"]
    lines = [
        "# Crossword eval",
        "",
        f"- model: `{model}`",
        f"- run: {datetime.now(UTC).isoformat(timespec='seconds')}",
        "",
        f"**overall exact-match: {o['exact_match']:.3f}** "
        f"({o['correct']}/{o['entries']} entries)",
        "",
        f"**full-puzzle solved: {o['solve_rate']:.3f}** "
        f"({o['solved']}/{o['puzzles']} puzzles)",
        "",
    ]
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
    scores = await asyncio.gather(*(run_one(p, args.model, sem) for p in puzzles))

    agg = _aggregate(list(scores))
    errors = sum(1 for s in scores if s.get("error"))
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    out: Path = args.out / stamp
    out.mkdir(parents=True, exist_ok=True)

    (out / "results.json").write_text(
        json.dumps({"model": args.model, "aggregate": agg, "puzzles": list(scores)}, indent=2),
        encoding="utf-8",
    )
    report = render_report(agg, args.model, errors)
    (out / "report.md").write_text(report, encoding="utf-8")

    print("\n" + report)
    print(f"wrote {out}")


if __name__ == "__main__":
    asyncio.run(main())
