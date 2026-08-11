# 60-Second Demo Script

*Target: 55–58 seconds spoken at a calm pace. One take per shot; screen-record at full size.*

## Shots

| # | seconds | on screen | you say |
|---|---:|---|---|
| 1 | 0–8 | Studio open, invoke `{"puzzle_id": "easy__animals__000"}`; nodes light up | "This is a crossword-solving agent built on LangGraph. One call solves the whole masked puzzle — the model never sees the answer key." |
| 2 | 8–20 | Trace expands: `check_answers` → `propose_candidates` → `mechanical_commits` span with verdicts | "A validator checks only the grid's own rules and sends failures back. The model proposes candidates; code deletes what's provably wrong, commits what's certain, and every verdict is logged." |
| 3 | 20–32 | `arbitrate_conflicts` span; then a `report.md` — the repair-gain block and "was the right answer ever in hand?" | "Only genuinely ambiguous slots reach arbitration — a reasoning model, used just for that one decision. The eval doesn't just score runs; it classifies every miss: was the right answer in hand, filtered, or never generated? That's what located the real bottleneck." |
| 4 | 32–46 | Scroll `docs/JOURNEY.md` — eval headings flying past (kept / reverted) | "Eighteen experiments, every one measured twice against a pre-registered bar. Eight were reverted — and each revert is documented, because the failures are what pointed at the fix." |
| 5 | 46–58 | README results table | "The result: ninety-eight percent of entries correct, twenty-nine of forty puzzles perfect — up from ninety-one for the base model alone. Deterministic rules where things are provable, measured prompts where they're not, and one reasoning model exactly where the data said it was needed." |

## Recording notes

- Run the Studio puzzle *before* recording so the trace is instant on click.
- Have these tabs pre-opened: Studio trace · `eval_results/20260811T171726Z/report.md` ·
  `docs/JOURNEY.md` · README (Results section).
- If over time, cut the second sentence of shot 3 first; the numbers in shot 5 are untouchable.
