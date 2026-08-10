# Crossword-Solving Agent

A LangGraph agent that solves 15×15 crossword puzzles, paired with the evaluation harness that
governed every design decision in its history. One model call solves the whole puzzle from a
masked grid; a validator checks the grid's own rules (never the answer key); failing entries go
back for bounded repair; only the scorer sees ground truth.

```mermaid
flowchart LR
    S([puzzle_id]) --> solve
    solve -- answers --> check_answers
    check_answers -- "violations (≤2 rounds)" --> propose_candidates
    propose_candidates -- "machine-committed" --> check_answers
    propose_candidates -- contested --> arbitrate_conflicts
    arbitrate_conflicts --> check_answers
    check_answers -- clean, or cap hit --> grade
    grade --> R([report])
    solve:::llm
    propose_candidates:::llm
    arbitrate_conflicts:::llm
    classDef llm stroke:#2f52e0,stroke-width:2px
```

Blue nodes are LLM calls — at most 5 per puzzle. `propose_candidates` returns up to 10 options
per failing slot; a mechanical filter deletes what is provably wrong (wrong length, previously
ruled out, contradicting a validated crosser) and commits certain cases without a call; only
contested slots reach `arbitrate_conflicts`. `check_answers` checks charset, length, and
crossing agreement only, which is what makes the repair loop legal inside an eval: no ground
truth ever flows back into solving.

## Results

40 puzzles / 781 entries, **2–4 full sweeps per cell** (run-to-run noise on identical config was
measured first, so single runs are never trusted). Exact-match means, with fully-solved counts:

| | plain repair | candidate pools |
|---|---:|---:|
| gpt-5.4-mini | 0.867 · solved 5–6/40 | **0.916** · solved 8–12/40 |
| **gpt-5.4** (default) | 0.939 · solved 13–16/40 | **0.952** · solved 16–19/40 |

The matrix is the finding: **structure substitutes for capability.** On the small model the
candidate-pool architecture repairs +0.14 with a fixed:broken ratio of 116:5, recovering most of
the strong model's quality at small-model prices; on the strong model it is a within-noise
nudge. The default is gpt-5.4 + candidate pools; `--model gpt-5.4-mini` runs the budget
configuration.

The full experiment history — including three ideas that measured flat and were reverted, and an
architecture killed by a coverage measurement before any API spend — is in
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

Each run writes `eval_results/<timestamp>/` with `report.md` (summary tables + an LLM-written
findings section), `results.json` (per-entry detail, candidate-pool traces), and `failures.json`
(classified wrong answers). Useful flags: `--model`, `--difficulty easy|medium|hard`, `--theme`,
`--concurrency`, `--no-reflect`, `--alternates N` (candidates-first solve seeding the repair
pools), `--max-repair-rounds`.

Three representative runs are committed as the story's evidence — baseline
([`20260809T003742Z`](eval_results/20260809T003742Z/report.md), mini + plain repair, 0.876),
model swap ([`20260809T015711Z`](eval_results/20260809T015711Z/report.md), gpt-5.4 + plain
repair, 0.936), and the final architecture
([`20260809T221708Z`](eval_results/20260809T221708Z/report.md), gpt-5.4 + candidate pools,
0.954). New runs stay untracked.

Run the agent interactively in LangGraph Studio:

```bash
uv run langgraph dev
# open the printed Studio URL, then invoke with: {"puzzle_id": "easy__animals__000"}
```

Offline unit tests (no API key needed) and lint. Complexity thresholds
(lizard CCN ≤ 8 over `src` and `scripts`, with radon rank-C and cognitive-15
backstops) are enforced by the test suite itself, so `pytest` alone is the gate:

```bash
uv run pytest
uv run ruff check .
uv run xenon --max-absolute B src scripts   # radon backstop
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
  graph.py           the LangGraph state machine wiring it together
  prompts.py         every prompt any model reads, in one reviewable file
  llm.py             every LLM call: solve, propose, arbitrate; structured output
  tracing.py         LangSmith slice tags (theme/difficulty/model)
  domain/            deterministic crossword rules — pure logic, no LLM anywhere
    puzzle.py        parsing, coordinate recovery, masked-grid + prompt rendering
    validate.py      charset/length/crossing checks; crossing-letter patterns
    candidates.py    candidate pools: mechanical filter, ranking, certain commits
    lexicon.py       234k-word dictionary; soft ranking signal + non-word counters
    score.py         exact-match scoring vs gold answers (grade node + evals only)
  evals/             post-hoc analysis — sees ground truth, never feeds the solver
    report.py        aggregation + report.md rendering
    failures.py      deterministic failure classification
    reflect.py       post-sweep LLM analyst
scripts/
  run_eval.py        the sweep runner
  probe_candidates.py  recall probe that gated the candidates-first architecture
  check_lexicon.py   lexicon coverage gate (the tool that killed a rebuild)
  common.py          shared script scaffolding (paths, .env, usage, run dirs)
tests/unit_tests/    169 offline tests — no API key required
docs/JOURNEY.md      the experiment log: what was tried, measured, kept, reverted
```

### How to read this codebase

Start with the mermaid diagram above, then [`graph.py`](src/agent/graph.py)'s
module docstring — the node functions carry the same names as the Studio nodes,
so the diagram, the code, and the traces all use one vocabulary. Read
[`prompts.py`](src/agent/prompts.py) next (everything the model is told), then
[`domain/candidates.py`](src/agent/domain/candidates.py) for the mechanical
filter/commit rules that make repair legal inside an eval. [`domain/`](src/agent/domain/)
is pure deterministic logic; [`evals/`](src/agent/evals/) runs after scoring
and may see ground truth; the solver path never does.

## License

MIT
