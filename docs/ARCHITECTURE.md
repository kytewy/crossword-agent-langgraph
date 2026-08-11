# Architecture — the Deep Dive

## The graph

<img src="graph.png" alt="Crossword agent architecture" width="800">

| node                  | LLM call | what it does                                                                                                                                                                                                                                  |
| --------------------- | -------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `solve`               | yes      | loads the puzzle and renders the masked grid (a test asserts no letters leak), then **one structured call answers every clue at once** so the model can reason about crossings                                                                    |
| `check_answers`       | no       | **the hub every path returns to** — proves only what the grid can prove (charset, exact length, crossing agreement) and bans provably-wrong answers in code; violations with rounds left route to repair, clean or capped boards route to `grade` |
| `propose_candidates`  | yes      | **one batched call proposes up to 10 candidates per failing slot**, with fitting dictionary words offered as material; code then deletes the provably wrong, ranks survivors, and commits the certain cases (lone survivor, best agreeing pair)   |
| `arbitrate_conflicts` | yes      | **the model settles only the slots the machine could not**, seeing the ranked survivors and every rejection reason — `--arbitrate-model` can put a reasoning model behind this one call                                                           |
| `grade`               | no       | **the only node that reads the answer key**, strictly after the loop ends — scores every per-round snapshot so the report can attribute what each round fixed and broke                                                                           |

## Project layout

```
├── data/raw/               40 puzzle JSONs (15×15; 9 themes × 3 difficulties; gold answers)
├── src/agent/
│   ├── graph.py            the LangGraph state machine — langgraph.json points here
│   ├── prompts.py          every prompt any model reads, in one reviewable file
│   ├── llm.py              every LLM call: solve, propose, arbitrate; structured output
│   ├── tracing.py          LangSmith slice tags (theme/difficulty/model)
│   ├── domain/             deterministic crossword rules — pure logic, no LLM anywhere
│   │   ├── puzzle.py       parsing, coordinate recovery, masked-grid + prompt rendering
│   │   ├── validate.py     charset/length/crossing checks; crossing-letter patterns
│   │   ├── candidates.py   candidate pools: mechanical filter, ranking, certain commits
│   │   ├── lexicon.py      234k-word dictionary; soft ranking signal + non-word counters
│   │   └── score.py        exact-match scoring vs gold answers (grade node + evals only)
│   └── evals/              post-hoc analysis — sees ground truth, never feeds the solver
│       ├── report.py       aggregation + report.md rendering
│       ├── failures.py     deterministic failure classification
│       └── reflect.py      post-sweep LLM analyst
├── scripts/
│   ├── run_eval.py         the sweep runner (the only script an eval needs)
│   ├── check_lexicon.py    lexicon coverage gate (the tool that killed a rebuild)
│   ├── missed_picks.py     retroactive truth-tracking analysis over recorded runs
│   └── common.py           shared script scaffolding (paths, .env, usage, run dirs)
├── tests/
│   ├── unit_tests/         183 offline tests, no API key — incl. the complexity gate
│   └── integration_tests/  live graph run, uploads a LangSmith experiment; run deliberately
├── eval_results/           committed: the evidence runs quoted in the README; new runs untracked
├── docs/                   JOURNEY (ledger) · this page · graph.png
├── langgraph.json          Studio/deploy entry point → src/agent/graph.py:graph
└── CLAUDE.md               agent onboarding: commands, map, the non-negotiables
```

## How to read this codebase

Start with the diagram above, then the module docstring in
[`graph.py`](../src/agent/graph.py) — the node functions use the same names as the
diagram and the Studio traces. Read [`prompts.py`](../src/agent/prompts.py) next
(everything the model is told), then
[`domain/candidates.py`](../src/agent/domain/candidates.py) for the filter and commit
rules that make repair legal inside an eval. `domain/` is pure logic; `evals/` runs
after scoring; the solver path never sees an answer.
