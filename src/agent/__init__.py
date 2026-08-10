"""Crossword-solving LangGraph agent and its evaluation harness.

Module map:

- Top level, the model-facing story: `graph` wires the state machine (its
  node functions carry the Studio node names); `prompts` holds every word any
  model reads; `llm` is the only module that talks to a model; `tracing`
  tags LangSmith runs.
- `domain/` -- deterministic crossword rules, no LLM anywhere: `puzzle`
  (corpus load/parse/masked rendering), `validate` (grid-legality checks),
  `candidates` (pool filter/commit rules), `lexicon` (dictionary ranking),
  and `score` (ground-truth grading, used only by the grade node and evals).
- `evals/` -- post-hoc analysis, sees ground truth, batch runner only:
  `report` (aggregation + report.md), `failures` (deterministic
  classification), `reflect` (the LLM analyst).
"""

from agent.graph import graph

__all__ = ["graph"]
