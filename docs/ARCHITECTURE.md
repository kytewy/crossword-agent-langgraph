# Architecture — the Deep Dive

_The [README](../README.md) is the front door. Plain-language version: [OVERVIEW.md](OVERVIEW.md).
Experiment ledger: [JOURNEY.md](JOURNEY.md)._

## The graph

![Crossword agent architecture](graph.png)

Yellow = LLM call · blue = deterministic code · orange = the reasoning-model arbitration.
Node names match `graph.py` and Studio traces exactly.

| node                  | what it does                                                                                                                                               | LLM call |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- | -------- |
| `solve`               | one call for the whole masked puzzle — every clue at once so the model can reason about crossings                                                          | yes      |
| `check_answers`       | validates against the grid's own rules only (charset, length, crossing agreement); bans answers that are provably wrong in themselves                      | no       |
| `propose_candidates`  | asks the model for up to 10 candidates per failing slot, mechanically deletes provable wrongs, commits certain cases (single survivor, best agreeing pair) | yes      |
| `arbitrate_conflicts` | asks the model to settle only the slots the machine could not — `--arbitrate-model` can put a reasoning model behind this one call                         | yes      |
| `grade`               | scores against ground truth, with per-round gain attribution                                                                                               | no       |

## Node by node

- **`solve`** — takes a `puzzle_id`, loads the puzzle, and renders the masked grid
  (`_` fill, `.` block; a test asserts no letters leak). One structured call answers
  every clue at once, so the model can check itself against the crossings.
- **`check_answers`** — the hub every path returns to. It proves only what the grid can
  prove: letters, exact length, crossing agreement. Wrong-length answers go into
  `ruled_out`, a ban list the filter enforces in code from then on. Routing: violations
  with rounds left → `propose_candidates`; clean or capped (2 rounds default) → `grade`.
- **`propose_candidates`** — one batched call proposes up to 10 candidates per failing
  slot. The prompt spells out the violation, the pinned crossing letters, and the ban
  list, and _offers_ dictionary words that fit the pattern (as material, never a closed
  list — 17.6% of true answers aren't in it). Code then deletes the provably wrong,
  ranks the survivors, and commits two certain cases without another call: a lone
  survivor, or the best-ranked agreeing pair at a crossing. Everything lands in
  `repair_log`.
- **`arbitrate_conflicts`** — handles only the slots the machine couldn't settle. The
  model sees the clue, the pinned letters, the ranked survivors, and every rejection
  with its reason; slots deciding together are flagged so they're chosen jointly.
  The prompt teaches the measured failure patterns with worked examples, and
  `--arbitrate-model` swaps in a reasoning model for this one call.
- **`grade`** — the only node that reads the answer key, strictly after the loop ends.
  It scores every per-round snapshot too, so the report can say what each round fixed
  and what it broke.

## Package layers

Three layers, one rule each. Top of `src/agent/`: the model-facing story — `graph`
(orchestration), `prompts` (every word a model reads), `llm` (the only module that calls
one), `tracing`. `domain/`: deterministic crossword rules, no LLM anywhere. `evals/`:
post-hoc analysis — it may see ground truth and never feeds the solver.

One removed variant is worth knowing about: a candidates-first solve (ranked fallbacks
seeding the repair pools) cut propose calls to 8 but collapsed solving to 9/40. Blind
solve-time seeds crowded out the repair loop's context-rich proposals. Full autopsy in
[JOURNEY.md](JOURNEY.md).

## Two design rules that live in the test suite

| decision                                | why                                 | evidence                                                                                                           |
| --------------------------------------- | ----------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| Two-run noise protocol, per-model bands | single runs lie                     | identical configs differ by up to 0.022 (mini) / ~0.006 (gpt-5.4); eight plausible ideas were rejected by the band |
| Complexity is gated by the test suite   | the bar survives without discipline | every function ≤ lizard CCN 8, enforced by `tests/unit_tests/test_complexity.py`                                   |

## Project layout

```
data/raw/              40 puzzle JSONs (15×15; 9 themes × 3 difficulties; gold answers)
src/agent/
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
docs/                  JOURNEY (ledger) · OVERVIEW (plain language) · this page · graph.png
langgraph.json         Studio/deploy entry point → src/agent/graph.py:graph
CLAUDE.md              agent onboarding: commands, map, the non-negotiables
```

## How to read this codebase

Start with the diagram above, then the module docstring in
[`graph.py`](../src/agent/graph.py) — the node functions use the same names as the
diagram and the Studio traces. Read [`prompts.py`](../src/agent/prompts.py) next
(everything the model is told), then
[`domain/candidates.py`](../src/agent/domain/candidates.py) for the filter and commit
rules that make repair legal inside an eval. `domain/` is pure logic; `evals/` runs
after scoring; the solver path never sees an answer.
