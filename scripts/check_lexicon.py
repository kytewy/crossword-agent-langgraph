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
from collections.abc import Iterator
from pathlib import Path

import common  # isort: skip -- puts src/ on sys.path; must precede `agent` imports

from agent.domain.lexicon import Lexicon, get_lexicon
from agent.domain.puzzle import Entry, list_puzzle_ids, load_puzzle
from agent.domain.validate import entry_pattern, validate, working_letters


def _print_by_length(answers: list[str], missing: list[str]) -> None:
    """Print the missing/total breakdown per answer length."""
    by_len_total: collections.Counter = collections.Counter(len(a) for a in answers)
    by_len_miss: collections.Counter = collections.Counter(len(a) for a in missing)
    print("\nby length (missing/total):")
    for length in sorted(by_len_total):
        print(f"  len {length:2d}: {by_len_miss[length]:3d}/{by_len_total[length]:3d}")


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

    _print_by_length(answers, missing)

    print(f"\nall {len(missing)} missing answers:")
    for answer in missing:
        print(f"  {answer}")


def _failing_entry_lists(
    lex: Lexicon, puzzle, per_entry: dict
) -> Iterator[tuple[Entry, list[str]]]:
    """Yield `(entry, candidates)` for each of a run's failing-and-wrong entries.

    The candidate list is built at the entry's actual repair-time pattern: the
    letters its validated crossers pinned when the run's answers are replayed.
    """
    preds = {k: v["predicted"] for k, v in per_entry.items()}
    result = validate(puzzle, preds)
    letters = working_letters(puzzle, preds, result)
    for entry in puzzle.entries:
        info = per_entry.get(entry.key)
        if not info or info["correct"] or entry.key not in result.invalid_keys:
            continue
        yield entry, lex.candidates(entry.length, entry_pattern(entry, letters))


def repair_ceiling(results_path: str) -> None:
    """Replay a run's failing entries and measure candidate-list quality."""
    lex = get_lexicon()
    data = json.loads(Path(results_path).read_text(encoding="utf-8"))
    res = {p["puzzle_id"]: p for p in data["puzzles"]}

    sizes: list[int] = []
    in_list = in_list_15 = empty = total = answer_missing_from_lexicon = 0

    for pid in list_puzzle_ids():
        run = res.get(pid)
        if not run or not run.get("per_entry"):
            continue
        for entry, cands in _failing_entry_lists(lex, load_puzzle(pid), run["per_entry"]):
            total += 1
            sizes.append(len(cands))
            empty += int(not cands)
            in_list += int(entry.answer in cands)
            in_list_15 += int(entry.answer in cands[:15])
            answer_missing_from_lexicon += int(not lex.is_word(entry.answer))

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
    default_run = sorted(glob.glob(str(common.REPO_ROOT / "eval_results/*/results.json")))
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
