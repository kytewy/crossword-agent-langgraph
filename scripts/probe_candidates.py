"""Probe: can the initial solve produce useful ranked candidates per slot?

    uv run python scripts/probe_candidates.py --limit 3
    uv run python scripts/probe_candidates.py

Asks the solver, in one call per puzzle, for up to N ranked candidates for
EVERY slot (default 5), then scores the lists offline against ground truth.
Ground truth is legal here because nothing feeds back into a solve -- this is
a measurement in the spirit of `check_lexicon.py`: it exists to say whether a
candidates-first architecture has any ceiling before code is built on the
assumption that it does.

Two numbers decide, thresholds registered before the first run:

1. Top-1 exact-match must hold within the model's noise band of the plain
   solve's pre-repair accuracy -- asking for alternatives must not hurt the
   committed answer.
2. Recall@N on the slots whose top-1 is wrong must reach 40% -- otherwise the
   alternates cannot reach enough of the residual errors to be worth wiring
   into the repair loop.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List

from langchain_core.callbacks import get_usage_metadata_callback

import common  # isort: skip -- puts src/ on sys.path and loads .env; must precede `agent` imports

from agent.domain.puzzle import Puzzle, list_puzzle_ids, load_puzzle
from agent.domain.score import normalize
from agent.llm import (
    DEFAULT_MODEL,
    CandidateSet,
    ask_structured,
    build_candidates_messages,
    slot_proposals,
)


def parse_args() -> argparse.Namespace:
    """Parse command line arguments."""
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--limit", type=int, help="only run the first N puzzles")
    p.add_argument("--model", default=DEFAULT_MODEL, help=f"model id (default {DEFAULT_MODEL})")
    p.add_argument("--concurrency", type=int, default=5, help="parallel puzzles (default 5)")
    p.add_argument("--per-slot", type=int, default=5, help="candidates per slot (default 5)")
    p.add_argument("--out", type=Path, default=common.REPO_ROOT / "eval_results")
    return p.parse_args()


async def probe_one(
    puzzle: Puzzle, model: str, per_slot: int, sem: asyncio.Semaphore
) -> Dict[str, Any]:
    """Fetch one puzzle's candidate lists; an error is recorded, never raised."""
    async with sem:
        try:
            result = await ask_structured(
                model, CandidateSet, build_candidates_messages(puzzle, per_slot), "probe"
            )
            candidates: Dict[str, List[List[str]]] = {
                key: [[normalize(answer), conf] for answer, conf in cands]
                for key, cands in slot_proposals(result, per_slot).items()
            }
            row = {
                "puzzle_id": puzzle.id,
                "difficulty": puzzle.difficulty,
                "theme": puzzle.theme,
                "slots": {
                    e.key: {"gold": normalize(e.answer), "candidates": candidates.get(e.key, [])}
                    for e in puzzle.entries
                },
            }
            top1 = sum(
                1
                for s in row["slots"].values()
                if s["candidates"] and s["candidates"][0][0] == s["gold"]
            )
            print(f"  {puzzle.id:<32} top-1 {top1}/{len(puzzle.entries)}")
            return row
        except Exception as exc:  # noqa: BLE001 - one bad puzzle must not kill the probe
            print(f"  {puzzle.id:<32} ERROR {type(exc).__name__}: {exc}")
            return {"puzzle_id": puzzle.id, "error": f"{type(exc).__name__}: {exc}"}


def _slot_stats(slot: Dict[str, Any]) -> Dict[str, int]:
    """Score one slot's candidate list against gold, as counter increments.

    `rescued` means the committed (first) answer was wrong but the gold answer
    appears among the alternates -- the number the probe exists to measure.
    """
    gold, cands = slot["gold"], [c[0] for c in slot["candidates"]]
    top1 = bool(cands) and cands[0] == gold
    return {
        "entries": 1,
        "top1": int(top1),
        "wrong": int(not top1),
        "rescued": int(not top1 and gold in cands),
        "recall": int(gold in cands),
        "candidates": len(cands),
        "wrong_length": sum(1 for c in cands if len(c) != len(gold)),
    }


def _tally(
    scored: List[Dict[str, Any]],
) -> tuple[Dict[str, int], Dict[str, Dict[str, int]], int, int]:
    """Accumulate slot stats into `(totals, by_difficulty, candidates, wrong_length)`."""
    by_diff: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
    totals: Dict[str, int] = defaultdict(int)
    cand_count = wrong_length = 0

    for row in scored:
        d = by_diff[row["difficulty"]]
        for slot in row["slots"].values():
            stats = _slot_stats(slot)
            cand_count += stats.pop("candidates")
            wrong_length += stats.pop("wrong_length")
            for key, increment in stats.items():
                totals[key] += increment
                d[key] += increment
    return totals, by_diff, cand_count, wrong_length


def _by_difficulty(by_diff: Dict[str, Dict[str, int]]) -> Dict[str, Dict[str, Any]]:
    """Render the per-difficulty breakdown from the accumulated counters."""
    return {
        name: {
            "entries": d["entries"],
            "top1_exact_match": d["top1"] / (d["entries"] or 1),
            "top1_wrong": d["wrong"],
            "rescued": d["rescued"],
        }
        for name, d in sorted(by_diff.items())
    }


def summarize(rows: List[Dict[str, Any]], per_slot: int) -> Dict[str, Any]:
    """Roll per-slot results into the probe's decision numbers.

    Errored puzzles are excluded from every rate and reported as a count --
    folding their slots in as automatic misses would let a transient API
    failure masquerade as a capability result.
    """
    scored = [r for r in rows if not r.get("error")]
    totals, by_diff, cand_count, wrong_length = _tally(scored)

    entries = totals["entries"] or 1
    wrong = totals["wrong"] or 1
    return {
        "per_slot": per_slot,
        "puzzles": len(scored),
        "errors": len(rows) - len(scored),
        "entries": totals["entries"],
        "top1_exact_match": totals["top1"] / entries,
        "recall_overall": totals["recall"] / entries,
        "top1_wrong": totals["wrong"],
        "rescued": totals["rescued"],
        "recall_on_wrong": totals["rescued"] / wrong,
        "candidates_per_slot": cand_count / entries,
        "wrong_length_rate": (wrong_length / cand_count) if cand_count else 0.0,
        "by_difficulty": _by_difficulty(by_diff),
    }


def render_summary(s: Dict[str, Any], model: str) -> str:
    """Render the probe summary with the two decision numbers up front."""
    lines = [
        f"== probe: up to {s['per_slot']} candidates per slot, {model} ==",
        f"puzzles: {s['puzzles']} (errors: {s['errors']})",
        f"entries: {s['entries']}",
        "",
        f"top-1 exact-match : {s['top1_exact_match']:.3f}"
        "   <- decision 1: hold within band of pre-repair baseline (0.899 / 0.915)",
        f"recall@{s['per_slot']} overall  : {s['recall_overall']:.3f}",
        f"top-1 wrong       : {s['top1_wrong']} entries, gold among alternates for "
        f"{s['rescued']} ({s['recall_on_wrong']:.1%})   <- decision 2: threshold 40%",
        f"candidates listed : {s['candidates_per_slot']:.1f} per slot, "
        f"{s['wrong_length_rate']:.1%} wrong length",
        "",
        "by difficulty:",
    ]
    for name, d in s["by_difficulty"].items():
        lines.append(
            f"  {name:<8}: top-1 {d['top1_exact_match']:.3f}, "
            f"rescued {d['rescued']}/{d['top1_wrong']} of wrong"
        )
    return "\n".join(lines)


async def main() -> None:
    """Run the probe and write raw candidates plus the summary."""
    args = parse_args()
    puzzles = [load_puzzle(pid) for pid in list_puzzle_ids()]
    if args.limit:
        puzzles = puzzles[: args.limit]
    if not puzzles:
        print("no puzzles found")
        return

    print(
        f"probing {len(puzzles)} puzzle(s) on {args.model}, "
        f"{args.per_slot} candidates per slot (concurrency {args.concurrency})"
    )
    sem = asyncio.Semaphore(args.concurrency)
    with get_usage_metadata_callback() as usage_cb:
        rows = await asyncio.gather(
            *(probe_one(p, args.model, args.per_slot, sem) for p in puzzles)
        )
    usage = common.usage_totals(usage_cb)

    summary = summarize(list(rows), args.per_slot)

    out = common.make_run_dir(args.out, "_probe")
    (out / "probe.json").write_text(
        json.dumps(
            {"model": args.model, "usage": usage, "summary": summary, "puzzles": list(rows)},
            indent=2,
        ),
        encoding="utf-8",
    )

    print("\n" + render_summary(summary, args.model))
    for m, u in usage.items():
        print(f"tokens ({m}): {u['input_tokens']:,} in / {u['output_tokens']:,} out")
    print(f"wrote {out}")


if __name__ == "__main__":
    asyncio.run(main())
