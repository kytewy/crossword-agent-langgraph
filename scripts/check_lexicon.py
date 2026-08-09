"""Measure whether the lexicon can support crossword solving on this corpus.

    uv run python scripts/check_lexicon.py
    uv run python scripts/check_lexicon.py --results eval_results/<run>/results.json

Two questions, answered before any prompt is written:

1. Coverage -- how many ground-truth answers exist in the lexicon at all. This
   is the hard ceiling of any answer-must-be-in-the-list constraint.
2. Ceiling of choose-from-list repair -- replaying a real eval run, for each
   failing entry: how big is the candidate list at its actual repair-time
   pattern, and is the true answer even in it.
"""

from __future__ import annotations

import argparse
import collections
import glob
import json
import statistics
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from agent.lexicon import get_lexicon  # noqa: E402
from agent.puzzle import list_puzzle_ids, load_puzzle  # noqa: E402
from agent.validate import cells_for, validate, working_letters  # noqa: E402


def coverage_report() -> None:
    """Report lexicon coverage of every distinct ground-truth answer."""
    lex = get_lexicon()
    answers = sorted(
        {e.answer for pid in list_puzzle_ids() for e in load_puzzle(pid).entries}
    )
    missing = [a for a in answers if not lex.is_word(a)]

    print(f"lexicon size: {len(lex):,} words")
    print(f"\n== coverage: {len(answers) - len(missing)}/{len(answers)} distinct answers "
          f"({1 - len(missing) / len(answers):.1%}) ==")

    by_len_total: collections.Counter = collections.Counter(len(a) for a in answers)
    by_len_miss: collections.Counter = collections.Counter(len(a) for a in missing)
    print("\nby length (missing/total):")
    for length in sorted(by_len_total):
        print(f"  len {length:2d}: {by_len_miss[length]:3d}/{by_len_total[length]:3d}")

    print(f"\nall {len(missing)} missing answers:")
    for answer in missing:
        print(f"  {answer}")


def repair_ceiling(results_path: str) -> None:
    """Replay a run's failing entries and measure candidate-list quality."""
    lex = get_lexicon()
    data = json.load(open(results_path, encoding="utf-8"))
    res = {p["puzzle_id"]: p for p in data["puzzles"]}

    sizes: list[int] = []
    in_list = in_list_15 = empty = total = answer_missing_from_lexicon = 0

    for pid in list_puzzle_ids():
        puzzle = load_puzzle(pid)
        run = res.get(pid)
        if not run or not run.get("per_entry"):
            continue
        per_entry = run["per_entry"]
        preds = {k: v["predicted"] for k, v in per_entry.items()}
        result = validate(puzzle, preds)
        letters = working_letters(puzzle, preds, result)

        for entry in puzzle.entries:
            info = per_entry.get(entry.key)
            if not info or info["correct"] or entry.key not in result.invalid_keys:
                continue
            total += 1
            pattern = "".join(
                letters.get(cell, ".") for cell in cells_for(entry)
            )
            cands = lex.candidates(entry.length, pattern)
            sizes.append(len(cands))
            if not cands:
                empty += 1
            if entry.answer in cands:
                in_list += 1
                if entry.answer in cands[:15]:
                    in_list_15 += 1
            if not lex.is_word(entry.answer):
                answer_missing_from_lexicon += 1

    print(f"\n== repair-time candidate lists ({results_path}) ==")
    print(f"failing-and-wrong entries examined: {total}")
    if not sizes:
        return
    print(f"list size: p50={statistics.median(sizes):.0f} "
          f"p90={sorted(sizes)[int(len(sizes) * 0.9)]} max={max(sizes)}")
    print(f"empty lists                : {empty:3d} ({empty / total:.1%})")
    print(f"true answer in full list   : {in_list:3d} ({in_list / total:.1%})  <- ceiling of choose-from-list")
    print(f"true answer in top 15      : {in_list_15:3d} ({in_list_15 / total:.1%})  <- what a capped prompt shows")
    print(f"true answer not in lexicon : {answer_missing_from_lexicon:3d} "
          f"({answer_missing_from_lexicon / total:.1%})")


def main() -> None:
    """Run both reports."""
    parser = argparse.ArgumentParser(description=__doc__)
    default_run = sorted(glob.glob(str(REPO_ROOT / "eval_results/*/results.json")))
    parser.add_argument(
        "--results",
        default=default_run[-1] if default_run else None,
        help="results.json to replay for the repair-ceiling report",
    )
    args = parser.parse_args()

    coverage_report()
    if args.results:
        repair_ceiling(args.results)


if __name__ == "__main__":
    main()
