# CLAUDE.md

Crossword-solving LangGraph agent + the evaluation harness that governs every
design decision. Human-facing overview: README.md. Experiment history and why
past ideas were kept/reverted: docs/JOURNEY.md.

## Commands

```bash
uv run pytest                                # 183 offline tests incl. the complexity gate, no API key
uv run ruff check .                          # lint (pydocstyle + isort enabled)
uv run xenon --max-absolute B src scripts    # radon backstop; the real gate lives in pytest
uv run python scripts/run_eval.py --limit 3  # live smoke, ~9 API calls, needs OPENAI_API_KEY
uv run python scripts/run_eval.py --arbitrate-model o3   # headline config (reasoning judge)
uv run python scripts/missed_picks.py        # truth-tracking analysis over recorded runs
uv run langgraph dev                         # Studio; invoke with {"puzzle_id": "easy__animals__000"}
```

Complexity thresholds for `src/agent` and `scripts` are enforced by
`tests/unit_tests/test_complexity.py`: **lizard CCN <= 8** (the project's bar;
1–5 excellent, 6–10 good), plus radon rank-C (< 11) and cognitive-15
(SonarSource) backstops — so `uv run pytest` fails the moment new code
breaches them. Detail when that happens: `uv run lizard -C 8 src scripts` and
`uv run radon cc src scripts -n C`. Trend tracking:
one-time `uv run wily build src`, then `uv run wily diff HEAD~10` (set
`PYTHONIOENCODING=utf-8` first on Windows consoles or wily's progress
spinner crashes; it also requires a clean working tree).

## Map

- Top level (`src/agent/`): `graph` (node functions named exactly as the
  Studio nodes: solve, check_answers, propose_candidates, arbitrate_conflicts,
  grade), `prompts` (every word any model reads), `llm` (the only module that
  talks to a model), `tracing` (LangSmith tags).
- `src/agent/domain/`: deterministic crossword rules, no LLM — `puzzle`,
  `validate`, `candidates`, `lexicon`, `score`.
- Post-hoc (`src/agent/evals/`): `report`, `failures`, `reflect`. Runs in the
  batch runner after scoring.
- `scripts/`: `run_eval.py` (sweeps), `check_lexicon.py` (coverage),
  `missed_picks.py` (retroactive truth tracking), `common.py` (shared
  scaffolding; import it before any `agent.*` import in a script).
- Plain-language architecture + evolution one-pager: docs/OVERVIEW.md.

## Reading a LangSmith trace

- The root badge counts invocations on the Studio thread; node-span "input" is
  the accumulated graph state (thin at `solve`, fullest at `grade`). `solve`
  resets all run-scoped state, so re-runs on a thread stay self-contained.
- The actual prompt lives in the LLM child spans, named after their call:
  `solve` / `propose` / `arbitrate`.
- `filter_pools` / `mechanical_commits` spans under `propose_candidates` are
  the machine's half of repair; `needs_repair` and `needs_arbitration` are
  the conditional-edge routers.
- `repair_log` in state is the human-readable record: per-round pools with
  verdicts and reasons, `committed` = machine (`{slot: answer}`),
  `arbitrated` = model (`from_pool` says whether it picked a listed candidate).
- `grade` outputs `repair_summary` — the per-puzzle repair-gain block: pre/post
  exact-match, gain, fixed/broken, and failure-mode counts.
- Traces post to the project in `LANGSMITH_PROJECT` (`crossword-agent`) and can
  take a moment to appear; Studio serves code changes only after `langgraph
  dev` is restarted.

## Non-negotiables

- **No ground truth in the solve path.** Nothing under `agent/evals/` (or
  `Entry.answer`) may feed a solver decision; validation uses only the grid's
  own rules. Tests enforce the masked grid and clean-validation invariants.
- **Prompt text is frozen against measurements.** All prompts live in
  `agent/prompts.py` and earned their numbers as written — re-measure with the
  two-run protocol after any edit. The anti-truncation wording in
  `PROPOSE_PROMPT` is pinned by a test; it measurably earns +0.03.
- **Two-run noise protocol.** Identical configs differ by up to ~0.02
  exact-match run-to-run. No change is believed on one sweep: run twice,
  judge the mean against a ±0.02 band.
- **Mechanical beats instructional.** Bans, filters, and certain commits are
  code (`agent/candidates.py`), never prompt requests — asking the model not
  to repeat rejected answers was measured to fail. Keep new rules on the
  machine side when they are provable.

## Conventions

- Scripts bootstrap via `import common` (sys.path + .env) — keep it the first
  non-stdlib import.
- New counters flowing into reports: wire them through
  `evals/report.py annotate_row` (unit-tested) rather than the runner script —
  an untested rename there once crashed a live sweep.
- Committed eval runs under `eval_results/` are evidence for the README story;
  leave them untouched and let new runs stay untracked.
