# Crossword-Solving Agent

A LangGraph agent that solves 15×15 crossword puzzles, paired with the evaluation harness that
governed every design decision in its history. One model call solves the whole puzzle from a
masked grid; a validator checks the grid's own rules (never the answer key); failing entries go
back for bounded repair; only the scorer sees ground truth.

![Crossword agent architecture](docs/graph.png)

At most 5 LLM calls per puzzle: one whole-board solve, then a bounded repair loop — the model
proposes, code deletes the provably wrong and commits the certain, and only contested slots
reach arbitration, optionally on a reasoning model (`--arbitrate-model`). Validation uses the
grid's own rules only, so no ground truth ever flows back into solving. Full walkthrough:
**[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)**.

## Results

40 puzzles / 781 entries, two full sweeps per configuration (run-to-run noise on identical
config was measured first, so single runs are never trusted). Exact-match, with fully-solved
counts:

| configuration                           |                    exact-match |   solved |
| --------------------------------------- | -----------------------------: | -------: |
| gpt-5.4-mini + candidate pools (budget) |                          0.916 |  8–12/40 |
| gpt-5.4, default configuration          | 0.965 · 0.971 (mean **0.968**) | 21–23/40 |
| gpt-5.4 + `--arbitrate-model o3`        | 0.983 · 0.980 (mean **0.981**) | 28–29/40 |

Two findings carry the story. **Structure substitutes for capability**: on the small model the
candidate-pool architecture repairs +0.14 with a fixed:broken ratio of 116:5, recovering most
of the strong model's quality at small-model prices. And **capability bought precisely beats
capability bought broadly**: three experiments located the binding constraint at the
arbitration pick — truth placed in the prompt was ignored, truth placed in the pool lost the
pick, extra candidates only added decoys — so a reasoning model was paid for at that one call
site (~38 small calls per sweep), producing the largest single gain in the project's history.
The default stays gpt-5.4 everywhere; `--arbitrate-model o3` buys the top line.

The full experiment history — eighteen numbered experiments, eight of them measured and
reverted, an architecture killed by a coverage measurement before any API spend, and a
candidates-first solve removed by one decisive sweep — is in
**[docs/JOURNEY.md](docs/JOURNEY.md)**. A plain-language tour of the architecture and its
evolution is in **[docs/OVERVIEW.md](docs/OVERVIEW.md)**.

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
`--concurrency`, `--no-reflect`, `--max-repair-rounds`, `--arbitrate-model` (a reasoning model
for the arbitration call only — the headline configuration).

Representative runs are committed as the story's evidence — baseline
([`20260809T003742Z`](eval_results/20260809T003742Z/report.md), mini + plain repair, 0.876),
model swap ([`20260809T015711Z`](eval_results/20260809T015711Z/report.md), gpt-5.4 + plain
repair, 0.936), candidate pools
([`20260809T221708Z`](eval_results/20260809T221708Z/report.md), 0.954), the unified default
configuration ([`20260811T163803Z`](eval_results/20260811T163803Z/report.md), 0.971), and the
o3-arbitration pair ([`20260811T171726Z`](eval_results/20260811T171726Z/report.md), 0.983;
[`20260811T171814Z`](eval_results/20260811T171814Z/report.md), 0.980). New runs stay untracked.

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

Every one of these was decided by a measurement, not an argument — the full stories are in
[docs/JOURNEY.md](docs/JOURNEY.md):

| decision                                                                                                                 | why                                                         | evidence                                                                                                                            |
| ------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| One whole-puzzle solve call, not per-clue                                                                                | crossings need global reasoning                             | pre-repair froze at ~0.775 across six prompt/structure configs; only the model swap moved it (+0.072)                               |
| Validation uses the grid's own rules, never the answer key                                                               | makes the repair loop legal inside an eval                  | leak guards are tests: masked grid asserted letter-free; ground truth validates clean on all 40                                     |
| Repair splits roles: model proposes wide, machine filters exactly and commits what is certain, model arbitrates the rest | generation is the model's strength; rules are the machine's | +0.049 on the small model (2.4× its noise band), fixed:broken 116:5                                                                 |
| Bans and exclusions are mechanical, never instructional                                                                  | asking the model to comply is unreliable                    | "don't repeat rejected answers" was ignored 28–37×/sweep; a deleted candidate cannot be chosen                                      |
| Only provably-wrong answers get banned                                                                                   | a crossing conflict condemns the _pair_, not either word    | a test caught the alternative permanently banning the correct side of every conflict                                                |
| The lexicon ranks candidates, never vetoes them                                                                          | 17.6% of true answers are not in the dictionary             | a choose-from-list architecture was killed for $0 by `check_lexicon.py` (82.4% coverage)                                            |
| Prompt text is frozen against its measurements                                                                           | prompts earned their numbers as written                     | the anti-truncation paragraph is worth +0.09 and is pinned by a test                                                                |
| Dictionary words are _offered_ as material, never enforced                                                               | the model uses material but ignores advice                  | pattern-fitting offers kept (record-low breakage and off-pool rates); force-seeding them into pools measured worse and was reverted |
| Worked examples over instructions                                                                                        | showing a failure beats describing it                       | five instruction-family prompt changes measured flat; two worked examples halved _in hand, lost at the pick_                        |
| A reasoning model at arbitration only                                                                                    | truth-tracking located the constraint at the pick           | 0.968 → 0.981 mean exact-match, solved 21–23 → 28–29, for ~38 small o3 calls per sweep                                              |

Two more rules live in the test suite itself (the noise protocol and the complexity gate) —
see [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Evaluation methodology

- **Primary metrics** — per-entry exact match against gold answers (normalized to bare A–Z, since
  the corpus stores `GUINEA PIG` as `GUINEAPIG`), and full-puzzle solve rate (every entry correct;
  one wrong crossing letter fails the board).
- **Failure taxonomy** — every wrong answer is classified deterministically into exactly one of:
  `wrong_length`, `crossing_conflict`, `undetectable` (plausible, fits, still wrong), or
  `missing`. Counts are code, not model judgment, so they are exact and diffable across runs.
- **Repair attribution** — every report shows pre-repair vs post-repair exact-match, per-round
  gain, and `fixed` vs `broken` counts, so the loop is credited only for what it net-improves.
- **Truth tracking** — every wrong entry is additionally classified by how close the pipeline
  came to the right answer: _in hand, lost at the pick_ · _deleted by the filter_ · _asked,
  never generated_ · _never entered repair_ (grid-legal, invisible to validation), with
  lexicon-membership tags separating offer-reachable misses from model-only ones. This split is
  what located the discrimination constraint that the final experiments attacked;
  `scripts/missed_picks.py` replays the analysis over any recorded run.
- **Noise protocol** — identical configs scored 0.854 and 0.876 in back-to-back sweeps. Every
  change therefore runs twice and is judged on the mean against a ±0.02 band; eight changes that
  looked plausible were rejected this way.
- **Leak guards, enforced by tests** — the corpus ships grids pre-solved, so the solver receives
  a masked grid (a test asserts no letters in it); validation never reads answers (a test asserts
  ground truth validates clean on all 40 puzzles); the post-sweep LLM analyst runs strictly after
  scoring and its output never reaches the solver.

## Docs

| page                                         | what it holds                                                                                 |
| -------------------------------------------- | --------------------------------------------------------------------------------------------- |
| [docs/OVERVIEW.md](docs/OVERVIEW.md)         | the plain-language one-pager: how it works, how it got here                                   |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | the deep dive: node-by-node walkthrough, package layers, project layout, how to read the code |
| [docs/JOURNEY.md](docs/JOURNEY.md)           | the experiment ledger: 18 measured evals, kept or reverted, with every number                 |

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
