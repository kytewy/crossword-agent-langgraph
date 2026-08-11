# Crossword-Solving Agent

An agentic LangGraph system that solves crossword puzzles — one whole-board solve call, then a
validate → repair loop that only ever uses the grid's own rules — plus the evaluation harness
that decided every design choice along the way.

**98% success rate on entries; 73% of puzzles solved perfectly** — over 40 puzzles (15×15,
9 themes × 3 difficulties, 781 entries), with ground truth touched only at grading.

## The graph

<img src="docs/graph.png" alt="Crossword agent architecture" width="800">

The per-node table and how-to-read guide live in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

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
(classified wrong answers).

Useful flags: `--model`, `--difficulty easy|medium|hard`, `--theme`, `--concurrency`,
`--no-reflect`, `--max-repair-rounds`, and `--arbitrate-model` (a reasoning model for the
arbitration call only — the headline configuration).

Representative runs are committed as the story's evidence; new runs stay untracked:

| run                                                           | configuration                          | exact match |
| ------------------------------------------------------------- | -------------------------------------- | ----------: |
| [`20260809T003742Z`](eval_results/20260809T003742Z/report.md) | baseline: gpt-5.4-mini + plain repair  |       0.876 |
| [`20260809T015711Z`](eval_results/20260809T015711Z/report.md) | model swap: gpt-5.4 + plain repair     |       0.936 |
| [`20260809T221708Z`](eval_results/20260809T221708Z/report.md) | + candidate pools                      |       0.954 |
| [`20260811T163803Z`](eval_results/20260811T163803Z/report.md) | unified default configuration          |       0.971 |
| [`20260811T171726Z`](eval_results/20260811T171726Z/report.md) | + o3 arbitration, sweep 1              |       0.983 |
| [`20260811T171814Z`](eval_results/20260811T171814Z/report.md) | + o3 arbitration, sweep 2              |       0.980 |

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

## Key design decisions

Every one of these was decided by a measurement, not an argument — the full ledger with every
number is in [docs/JOURNEY.md](docs/JOURNEY.md):

- **One whole-puzzle solve call, not per-clue** — crossings need global reasoning; pre-repair
  froze at ~0.775 across six prompt/structure configs.
- **Validation uses only the grid's own rules, never the answer key** — what makes the repair
  loop legal inside an eval; the leak guards are tests.
- **Repair splits roles** — the model proposes wide, the machine filters exactly and commits
  what is certain, the model arbitrates the rest (+0.049 on the small model; fixed:broken 116:5).
- **Bans are mechanical, never instructional** — "don't repeat rejected answers" was ignored
  28–37× per sweep; a deleted candidate cannot be chosen.
- **A reasoning model at arbitration only** — truth-tracking located the constraint at the pick
  (0.968 → 0.981 exact match; solved puzzles 21–23 → 28–29).

## Evaluation methodology

- **Primary metrics** — per-entry exact match and full-puzzle solve rate (every entry correct;
  one wrong crossing letter fails the board). Matching normalizes answers to bare A–Z, since
  the corpus stores `GUINEA PIG` as `GUINEAPIG`.
- **Failure taxonomy** — every wrong answer lands in exactly one class, assigned by code, not
  model judgment, so counts are exact and diffable across runs:
  - `wrong_length` — doesn't fit its slot
  - `crossing_conflict` — fights a crossing entry
  - `undetectable` — plausible, fits, still wrong
  - `missing` — no answer given
- **Repair attribution** — every report shows pre- vs post-repair exact match, per-round gain,
  and `fixed` vs `broken` counts, so the loop is credited only for what it net-improves.
- **Truth tracking** — every wrong entry is additionally classified by how close the pipeline
  came to the right answer:
  - _in hand, lost at the pick_ — the right answer sat in the pool; the pick went elsewhere
  - _deleted by the filter_ — proposed, then removed by the mechanical filter
  - _asked, never generated_ — the slot entered repair, but no pool ever contained it
  - _never entered repair_ — grid-legal, so invisible to validation

  Lexicon-membership tags separate offer-reachable misses from model-only ones. This split
  located the discrimination constraint that the final experiments attacked;
  `scripts/missed_picks.py` replays the analysis over any recorded run.
- **Noise protocol** — identical configs scored 0.854 and 0.876 in back-to-back sweeps, so
  every change runs twice and is judged on the mean against a ±0.02 band. Eight changes that
  looked plausible were rejected this way.
- **Leak guards, enforced by tests** — the corpus ships grids pre-solved, so three guards keep
  ground truth out of the solve path:
  - the solver receives a masked grid — a test asserts no letters leak into it
  - validation never reads answers — a test asserts ground truth validates clean on all 40 puzzles
  - the post-sweep LLM analyst runs strictly after scoring; its output never reaches the solver

## Docs

| page                                         | what it holds                                                                 |
| -------------------------------------------- | ----------------------------------------------------------------------------- |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | the deep dive: node table, project layout, how to read the code               |
| [docs/JOURNEY.md](docs/JOURNEY.md)           | the experiment ledger: 18 measured evals, kept or reverted, with every number |

## Next steps

Each item is motivated by a measurement, not a hunch:

- **A whole-board reviewer on the reasoning model.** The one failure class no repair mechanism
  can reach is grid-legal wrong answers (`never entered repair`, 2–4 per sweep): they trip no
  grid rule, so repair never fires. The designed-but-unbuilt fix is a single post-repair
  reasoning-model pass over the filled board, with a mechanical acceptance guard (a correction
  batch may never increase the violation count).
- **A crossword-specific lexicon tier.** 17.6% of true answers are missing from web2 — the
  measured ceiling on what pattern offers can surface. `Lexicon(extra_words=...)` already
  exists as the extension point.
- **A second corpus source.** All 40 puzzles come from one generator (15×15, one clue style);
  generalization claims need grids it didn't make.
- **Cost tiering.** o3 arbitration spends ~8.6k reasoning tokens per contested slot and buys
  +0.013 exact-match here, partly offset by repair converging earlier. Whether that trade holds
  depends on the deployment's price for a wrong entry.
- **Richer failure modes in the evaluation.** The taxonomy stops at four grid-level classes
  plus truth-tracking. The residual errors need finer cuts — split _undetectable_ into clue
  ambiguity (PEN vs KEY both fit) versus knowledge gaps (DRAGONFLICK), make spelling-variant
  losses their own class, track per-theme confusion pairs — so the next experiments target a
  named failure, not a bucket.
