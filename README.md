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

## Architecture

The compiled graph as LangGraph renders it — solid arrows are fixed edges, dashed arrows are
conditional routes decided at runtime. Node names are identical here, in
[`graph.py`](src/agent/graph.py), and in Studio traces. (The image is generated from the code:
`graph.get_graph().draw_mermaid_png()` — regenerate it after any wiring change.)

![The compiled crossword-eval graph](docs/graph.png)

| node | what it does | LLM call |
|---|---|---|
| `solve` | one call for the whole masked puzzle — every clue at once so the model can reason about crossings | yes |
| `check_answers` | validates against the grid's own rules only (charset, length, crossing agreement); bans answers that are provably wrong in themselves | no |
| `propose_candidates` | asks the model for up to 10 candidates per failing slot, mechanically deletes provable wrongs, commits certain cases (single survivor, unique agreeing pair) | yes |
| `arbitrate_conflicts` | asks the model to settle only the slots the machine could not | yes |
| `grade` | scores against ground truth, with per-round gain attribution | no |

Node by node:

- **`solve`** — the entry point takes only a `puzzle_id` string; the node loads the corpus
  record and renders the masked grid (`_` for fill, `.` for block — a test asserts no answer
  letters leak). One structured-output call answers every clue at once, so the model can use
  crossings to check itself.
- **`check_answers`** — the hub every path returns to. It checks only what the grid itself can
  prove: A–Z charset, exact length, and crossing agreement. Answers that are wrong *in
  themselves* (wrong length) go into `ruled_out`, a per-slot ban list that the pool filter
  applies mechanically forever after. Routing (the dashed edges): violations with repair rounds
  remaining → `propose_candidates`; clean, or the round cap hit (2 by default,
  `--max-repair-rounds`) → `grade`.
- **`propose_candidates`** — the machine-heavy node. One batched LLM call proposes up to 10
  candidates per failing slot, with the violation reason, known crossing letters, explicit
  crossing-equality facts, and already-ruled-out answers spelled out per slot; real dictionary
  words fitting the pinned letters are *offered* as material (never as a closed list — 17.6% of
  true answers are outside the lexicon). The filter deletes with recorded reasons — already
  invalidated, wrong length, contradicts a letter pinned by a validated crosser — and *ranks*
  the survivors (confidence, then in-lexicon, then word frequency; the lexicon never vetoes).
  Two cases commit with no further call: a single surviving candidate, and a pair of crossing
  slots with exactly one agreeing combination. Every pool, verdict, and commit lands in
  `repair_log`.
- **`arbitrate_conflicts`** — reached only when a pool stays ambiguous: several survivors with
  no unique agreement, or none at all. The model sees the clue, the known crossing letters,
  the surviving candidates in rank order, and everything ruled out *with the reason*; crossers
  being decided in the same call are flagged so the pair is chosen jointly. The prompt teaches
  the measured failure patterns with worked examples (near-miss inflections, spelling ties
  decided only by crossings), and `--arbitrate-model` can put a reasoning model behind this one
  call — the headline configuration. Answers for slots it wasn't asked about are discarded,
  then control returns to `check_answers`.
- **`grade`** — the only node that reads ground truth, and it runs strictly after the loop
  ends. It scores the final answers, the pre-repair snapshot, and every per-round snapshot, so
  the report can attribute gain to each round and count what repair fixed against what it
  broke.

The package mirrors that split into three layers: the top of `src/agent/` is the
model-facing story (`graph` orchestration, `prompts` — every word any model reads,
`llm` — the only module that talks to a model, `tracing`); `domain/` is deterministic
crossword rules with no LLM anywhere; `evals/` is post-hoc analysis that may see ground
truth and never feeds the solver.

A candidates-**first solve** variant (ranked fallbacks per slot seeding the repair pools)
was also built, measured once, and removed: it cut propose calls to 8 but collapsed solving
to 9/40 — blind solve-time seeds crowded out the repair loop's context-rich proposals. The
full autopsy is in [docs/JOURNEY.md](docs/JOURNEY.md).

## Results

40 puzzles / 781 entries, two full sweeps per configuration (run-to-run noise on identical
config was measured first, so single runs are never trusted). Exact-match, with fully-solved
counts:

| configuration | exact-match | solved |
|---|---:|---:|
| gpt-5.4-mini + candidate pools (budget) | 0.916 | 8–12/40 |
| gpt-5.4, default configuration | 0.965 · 0.971 (mean **0.968**) | 21–23/40 |
| gpt-5.4 + `--arbitrate-model o3` | 0.983 · 0.980 (mean **0.981**) | 28–29/40 |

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

| decision | why | evidence |
|---|---|---|
| One whole-puzzle solve call, not per-clue | crossings need global reasoning | pre-repair froze at ~0.775 across six prompt/structure configs; only the model swap moved it (+0.072) |
| Validation uses the grid's own rules, never the answer key | makes the repair loop legal inside an eval | leak guards are tests: masked grid asserted letter-free; ground truth validates clean on all 40 |
| Repair splits roles: model proposes wide, machine filters exactly and commits what is certain, model arbitrates the rest | generation is the model's strength; rules are the machine's | +0.049 on the small model (2.4× its noise band), fixed:broken 116:5 |
| Bans and exclusions are mechanical, never instructional | asking the model to comply is unreliable | "don't repeat rejected answers" was ignored 28–37×/sweep; a deleted candidate cannot be chosen |
| Only provably-wrong answers get banned | a crossing conflict condemns the *pair*, not either word | a test caught the alternative permanently banning the correct side of every conflict |
| The lexicon ranks candidates, never vetoes them | 17.6% of true answers are not in the dictionary | a choose-from-list architecture was killed for $0 by `check_lexicon.py` (82.4% coverage) |
| Prompt text is frozen against its measurements | prompts earned their numbers as written | the anti-truncation paragraph is worth +0.09 and is pinned by a test |
| Dictionary words are *offered* as material, never enforced | the model uses material but ignores advice | pattern-fitting offers kept (record-low breakage and off-pool rates); force-seeding them into pools measured worse and was reverted |
| Worked examples over instructions | showing a failure beats describing it | five instruction-family prompt changes measured flat; two worked examples halved *in hand, lost at the pick* |
| A reasoning model at arbitration only | truth-tracking located the constraint at the pick | 0.968 → 0.981 mean exact-match, solved 21–23 → 28–29, for ~38 small o3 calls per sweep |
| Two-run noise protocol, per-model bands | single runs lie | identical configs differ by up to 0.022 (mini) / ~0.006 (gpt-5.4); eight plausible ideas were rejected by the band |
| Complexity is gated by the test suite | the bar survives without discipline | every function ≤ lizard CCN 8, enforced by `tests/unit_tests/test_complexity.py` |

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
  came to the right answer: *in hand, lost at the pick* · *deleted by the filter* · *asked,
  never generated* · *never entered repair* (grid-legal, invisible to validation), with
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

## Project layout

```
data/raw/              40 puzzle JSONs (15×15; 9 themes × 3 difficulties; gold answers)
src/agent/
  __init__.py          package docstring: the module map
  graph.py             the LangGraph state machine — langgraph.json points here
  prompts.py           every prompt any model reads, in one reviewable file
  llm.py               every LLM call: solve, propose, arbitrate; structured output
  tracing.py           LangSmith slice tags (theme/difficulty/model)
  domain/              deterministic crossword rules — pure logic, no LLM anywhere
    puzzle.py          parsing, coordinate recovery, masked-grid + prompt rendering
    validate.py        charset/length/crossing checks; crossing-letter patterns
    candidates.py      candidate pools: mechanical filter, ranking, certain commits
    lexicon.py         234k-word dictionary; soft ranking signal + non-word counters
    score.py           exact-match scoring vs gold answers (grade node + evals only)
  evals/               post-hoc analysis — sees ground truth, never feeds the solver
    report.py          aggregation + report.md rendering
    failures.py        deterministic failure classification
    reflect.py         post-sweep LLM analyst
scripts/
  run_eval.py          the sweep runner (the only script an eval needs)
  check_lexicon.py     lexicon coverage gate (the tool that killed a rebuild)
  missed_picks.py      retroactive truth-tracking analysis over recorded runs
  common.py            shared script scaffolding (paths, .env, usage, run dirs)
tests/
  unit_tests/          183 offline tests, no API key — incl. the complexity gate
  integration_tests/   live graph run, uploads a LangSmith experiment; run deliberately
eval_results/          committed: the evidence runs quoted in Results; new runs untracked
docs/
  JOURNEY.md           the experiment log: what was tried, measured, kept, reverted
  OVERVIEW.md          the plain-language one-pager: how it works, how it got here
  VIDEO_SCRIPT.md      the 60-second demo script + shot list
  graph.png            the compiled graph, generated from graph.py (see Architecture)
langgraph.json         Studio/deploy entry point → src/agent/graph.py:graph
CLAUDE.md              agent onboarding: commands, map, the non-negotiables
pyproject.toml         deps, ruff config, complexity tooling, pytest defaults
.env.example           template for OPENAI_API_KEY (+ optional LangSmith tracing)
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

## License

MIT
