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
| `solve` | one call for the whole masked puzzle — every clue at once so the model can reason about crossings; with `--alternates N` it instead lists N ranked candidates per slot | yes |
| `check_answers` | validates against the grid's own rules only (charset, length, crossing agreement); bans answers that are provably wrong in themselves | no |
| `propose_candidates` | builds a candidate pool per failing slot (seeded by alternates when enabled), asks the model only for slots whose seeds all failed, mechanically deletes provable wrongs, commits certain cases (single survivor, unique agreeing pair) | sometimes |
| `arbitrate_conflicts` | asks the model to settle only the slots the machine could not | yes |
| `grade` | scores against ground truth, with per-round gain attribution | no |

Node by node:

- **`solve`** — the entry point takes only a `puzzle_id` string; the node loads the corpus
  record and renders the masked grid (`_` for fill, `.` for block — a test asserts no answer
  letters leak). One structured-output call answers every clue at once, so the model can use
  crossings to check itself. With `--alternates N` the same call instead lists N ranked
  candidates per slot: the first is the committed answer, the rest later seed repair pools.
- **`check_answers`** — the hub every path returns to. It checks only what the grid itself can
  prove: A–Z charset, exact length, and crossing agreement. Answers that are wrong *in
  themselves* (wrong length) go into `ruled_out`, a per-slot ban list that the pool filter
  applies mechanically forever after. Routing (the dashed edges): violations with repair rounds
  remaining → `propose_candidates`; clean, or the round cap hit (2 by default,
  `--max-repair-rounds`) → `grade`.
- **`propose_candidates`** — the machine-heavy node. Each failing slot gets a candidate pool,
  seeded from solve-time alternates when they exist; the propose LLM call goes out only for
  slots whose seeds all failed the filter. The filter deletes with recorded reasons — already
  invalidated, wrong length, contradicts a letter pinned by a validated crosser — and *ranks*
  the survivors (confidence, then in-lexicon, then word frequency; the lexicon never vetoes).
  Two cases commit with no further call: a single surviving candidate, and a pair of crossing
  slots with exactly one agreeing combination. Every pool, verdict, and commit lands in
  `repair_log`.
- **`arbitrate_conflicts`** — reached only when a pool stays ambiguous: several survivors with
  no unique agreement, or none at all. The model sees the clue, the known crossing letters,
  the surviving candidates in rank order, and everything ruled out *with the reason*; crossers
  being decided in the same call are flagged so the pair is chosen jointly. Answers for slots
  it wasn't asked about are discarded, then control returns to `check_answers`.
- **`grade`** — the only node that reads ground truth, and it runs strictly after the loop
  ends. It scores the final answers, the pre-repair snapshot, and every per-round snapshot, so
  the report can attribute gain to each round and count what repair fixed against what it
  broke.

The package mirrors that split into three layers: the top of `src/agent/` is the
model-facing story (`graph` orchestration, `prompts` — every word any model reads,
`llm` — the only module that talks to a model, `tracing`); `domain/` is deterministic
crossword rules with no LLM anywhere; `evals/` is post-hoc analysis that may see ground
truth and never feeds the solver.

The candidate-pool **repair** above is always on. The candidates-**first solve**
(`--alternates N`) is implemented but **off by default**: it was gated by the recall
measurements in [`scripts/probe_candidates.py`](scripts/probe_candidates.py), which shares
its prompt verbatim and re-validates it after any edit.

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
pools), `--max-repair-rounds`. `--alternates` is off by default — the Results table above is
the default configuration.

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
| Prompt text is frozen against its measurements | prompts earned their numbers as written | the anti-truncation paragraph is worth +0.09 and is pinned by a test; `CANDIDATES_PROMPT` is shared verbatim with the probe |
| Two-run noise protocol, per-model bands | single runs lie | identical configs differ by up to 0.022 (mini) / ~0.006 (gpt-5.4); three plausible ideas were rejected by the band |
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
- **Noise protocol** — identical configs scored 0.854 and 0.876 in back-to-back sweeps. Every
  change therefore runs twice and is judged on the mean against a ±0.02 band; three changes that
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
  probe_candidates.py  recall probe that gated --alternates; standalone, not used by run_eval
  check_lexicon.py     lexicon coverage gate (the tool that killed a rebuild)
  common.py            shared script scaffolding (paths, .env, usage, run dirs)
tests/
  unit_tests/          170 offline tests, no API key — incl. the complexity gate
  integration_tests/   live graph run, uploads a LangSmith experiment; run deliberately
eval_results/          committed: three evidence runs quoted in Results; new runs untracked
docs/
  JOURNEY.md           the experiment log: what was tried, measured, kept, reverted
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

## License

MIT
