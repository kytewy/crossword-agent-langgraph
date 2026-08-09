# Crossword-Solving Agent

A LangGraph agent that solves 15×15 crossword puzzles, paired with the evaluation harness that
governed every design decision in its history. One model call solves the whole puzzle from a
masked grid; a validator checks the grid's own rules (never the answer key); failing entries go
back for bounded repair; only the scorer sees ground truth.

```mermaid
flowchart LR
    S([puzzle_id]) --> solve
    solve -- predictions --> validate
    validate -- "invalid + reasons (≤2 rounds)" --> repair
    repair -- revised entries only --> validate
    validate -- clean, or cap hit --> score
    score --> R([report])
    solve:::llm
    repair:::llm
    classDef llm stroke:#2f52e0,stroke-width:2px
```

Blue nodes are LLM calls — at most 3 per puzzle. `validate` checks charset, length, and crossing
agreement only, which is what makes the repair loop legal inside an eval: no ground truth ever
flows back into solving.

## Results

40 puzzles / 781 entries, two full sweeps per configuration (run-to-run noise on identical
config measured at ±0.02, so single runs are never trusted):

| model | exact-match (mean of 2) | puzzles fully solved | tokens per sweep |
|---|---:|---:|---:|
| gpt-5.4-mini | 0.867 | 5–6 / 40 | ~135k in / 17k out |
| **gpt-5.4** (default) | **0.939** | **13–16 / 40** | ~130k in / 16k out |

The full experiment history — including three ideas that measured worse and were reverted, and
the architecture that was killed by a coverage measurement before any API spend — is in
**[docs/JOURNEY.md](docs/JOURNEY.md)**.

## Quickstart

Requires Python ≥ 3.11 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
cp .env.example .env        # then fill in OPENAI_API_KEY (required)
```

Run the evaluation:

```bash
uv run python scripts/run_eval.py --limit 3     # smoke test, ~9 API calls
uv run python scripts/run_eval.py               # full 40-puzzle sweep
```

Each run writes `eval_results/<timestamp>/` with `report.md` (summary tables), `results.json`
(per-entry detail), and `failures.json` (classified wrong answers). Useful flags: `--model`,
`--difficulty easy|medium|hard`, `--theme`, `--concurrency`, `--no-reflect`.

Run the agent interactively in LangGraph Studio:

```bash
uv run langgraph dev
# open the printed Studio URL, then invoke with: {"puzzle_id": "easy__animals__000"}
```

Offline unit tests (no API key needed) and lint:

```bash
uv run pytest
uv run ruff check .
```

## Evaluation methodology

- **Primary metrics** — per-entry exact match against gold answers (normalized to bare A–Z, since
  the corpus stores `GUINEA PIG` as `GUINEAPIG`), and full-puzzle solve rate (every entry correct;
  one wrong crossing letter fails the board).
- **Failure taxonomy** — every wrong answer is classified deterministically into exactly one of:
  `wrong_length`, `crossing_conflict`, `undetectable` (plausible, fits, still wrong), or
  `missing`. Counts are code, not model judgment, so they are exact and diffable across runs.
- **Repair attribution** — every report shows pre-repair vs post-repair exact-match, per-round
  gain, and `fixed` vs `broken` counts, so the loop is credited only for what it net-improves.
- **Noise protocol** — identical configs scored 0.854 and 0.876 in back-to-back sweeps. Every
  change therefore runs twice and is judged on the mean against a ±0.02 band; three changes that
  looked plausible were rejected this way.
- **Leak guards, enforced by tests** — the corpus ships grids pre-solved, so the solver receives
  a masked grid (a test asserts no letters in it); validation never reads answers (a test asserts
  ground truth validates clean on all 40 puzzles); the post-sweep LLM analyst runs strictly after
  scoring and its output never reaches the solver.

## Project layout

```
data/raw/            40 puzzle JSONs (15×15; 9 themes × 3 difficulties; gold answers)
src/agent/
  puzzle.py          parsing, coordinate recovery, masked-grid + prompt rendering
  solve.py           solve + repair prompts, structured output, model default
  validate.py        charset/length/crossing checks; crossing-letter patterns
  lexicon.py         234k-word dictionary; advisory candidates + non-word notes
  graph.py           the LangGraph state machine wiring it together
  score.py           exact-match scoring vs gold answers
  failures.py        deterministic failure classification
  report.py          aggregation + report.md rendering
  reflect.py         post-sweep LLM analyst (post-hoc only)
  tracing.py         LangSmith slice tags (theme/difficulty/model)
scripts/
  run_eval.py        the sweep runner
  check_lexicon.py   lexicon coverage gate (the tool that killed a rebuild)
tests/unit_tests/    143 offline tests — no API key required
docs/JOURNEY.md      the experiment log: what was tried, measured, kept, reverted
```

## License

MIT
