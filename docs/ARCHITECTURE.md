# Architecture — the Deep Dive

_The [README](../README.md) is the front door; this page is the full walkthrough. Plain-language
version: [OVERVIEW.md](OVERVIEW.md). Experiment ledger with every measurement:
[JOURNEY.md](JOURNEY.md)._

## The graph

The architecture diagram (`docs/graph.png`, shown on the README) uses three colors: yellow for
LLM calls, blue for deterministic code, orange for the reasoning-model arbitration. Node names
are identical in the diagram, in [`graph.py`](../src/agent/graph.py), and in Studio traces.
(A machine-rendered version of the compiled graph is always available via
`graph.get_graph().draw_mermaid_png()`.)

| node                  | what it does                                                                                                                                               | LLM call |
| --------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- | -------- |
| `solve`               | one call for the whole masked puzzle — every clue at once so the model can reason about crossings                                                          | yes      |
| `check_answers`       | validates against the grid's own rules only (charset, length, crossing agreement); bans answers that are provably wrong in themselves                      | no       |
| `propose_candidates`  | asks the model for up to 10 candidates per failing slot, mechanically deletes provable wrongs, commits certain cases (single survivor, best agreeing pair) | yes      |
| `arbitrate_conflicts` | asks the model to settle only the slots the machine could not — `--arbitrate-model` can put a reasoning model behind this one call                         | yes      |
| `grade`               | scores against ground truth, with per-round gain attribution                                                                                               | no       |

## Node by node

- **`solve`** — the entry point takes only a `puzzle_id` string; the node loads the corpus
  record and renders the masked grid (`_` for fill, `.` for block — a test asserts no answer
  letters leak). One structured-output call answers every clue at once, so the model can use
  crossings to check itself.
- **`check_answers`** — the hub every path returns to. It checks only what the grid itself can
  prove: A–Z charset, exact length, and crossing agreement. Answers that are wrong _in
  themselves_ (wrong length) go into `ruled_out`, a per-slot ban list that the pool filter
  applies mechanically forever after. Routing (the dashed edges): violations with repair rounds
  remaining → `propose_candidates`; clean, or the round cap hit (2 by default,
  `--max-repair-rounds`) → `grade`.
- **`propose_candidates`** — the machine-heavy node. One batched LLM call proposes up to 10
  candidates per failing slot, with the violation reason, known crossing letters, explicit
  crossing-equality facts, and already-ruled-out answers spelled out per slot; real dictionary
  words fitting the pinned letters are _offered_ as material (never as a closed list — 17.6% of
  true answers are outside the lexicon). The filter deletes with recorded reasons — already
  invalidated, wrong length, contradicts a letter pinned by a validated crosser — and _ranks_
  the survivors (confidence, then in-lexicon, then word frequency; the lexicon never vetoes).
  Two cases commit with no further call: a single surviving candidate, and the best-ranked
  agreeing pairing at a conflicted crossing. Every pool, verdict, and commit lands in
  `repair_log`.
- **`arbitrate_conflicts`** — reached only when a pool stays ambiguous: several survivors with
  no unique agreement, or none at all. The model sees the clue, the known crossing letters,
  the surviving candidates in rank order, and everything ruled out _with the reason_; crossers
  being decided in the same call are flagged so the pair is chosen jointly. The prompt teaches
  the measured failure patterns with worked examples (near-miss inflections, spelling ties
  decided only by crossings), and `--arbitrate-model` can put a reasoning model behind this one
  call — the headline configuration. Answers for slots it wasn't asked about are discarded,
  then control returns to `check_answers`.
- **`grade`** — the only node that reads ground truth, and it runs strictly after the loop
  ends. It scores the final answers, the pre-repair snapshot, and every per-round snapshot, so
  the report can attribute gain to each round and count what repair fixed against what it
  broke.

## Package layers

The package mirrors that split into three layers: the top of `src/agent/` is the
model-facing story (`graph` orchestration, `prompts` — every word any model reads,
`llm` — the only module that talks to a model, `tracing`); `domain/` is deterministic
crossword rules with no LLM anywhere; `evals/` is post-hoc analysis that may see ground
truth and never feeds the solver.

A candidates-**first solve** variant (ranked fallbacks per slot seeding the repair pools)
was also built, measured once, and removed: it cut propose calls to 8 but collapsed solving
to 9/40 — blind solve-time seeds crowded out the repair loop's context-rich proposals. The
full autopsy is in [JOURNEY.md](JOURNEY.md).

## Two design rules that live in the test suite

| decision                                | why                                 | evidence                                                                                                           |
| --------------------------------------- | ----------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| Two-run noise protocol, per-model bands | single runs lie                     | identical configs differ by up to 0.022 (mini) / ~0.006 (gpt-5.4); eight plausible ideas were rejected by the band |
| Complexity is gated by the test suite   | the bar survives without discipline | every function ≤ lizard CCN 8, enforced by `tests/unit_tests/test_complexity.py`                                   |
