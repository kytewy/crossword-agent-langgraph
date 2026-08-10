"""Crossword-solving LangGraph agent and its evaluation harness.

Module map:

- Solve path (never sees ground truth at run time):
  `puzzle` loads and renders the corpus; `prompts` holds every word the model
  reads; `solve` builds messages and makes the LLM calls; `validate` checks
  answers against the grid's own rules; `candidates` filters and commits
  repair pools mechanically; `lexicon` ranks real-word candidates; `graph`
  wires it all into the LangGraph runtime; `tracing` tags LangSmith runs.
- Post-hoc (`evals/`, sees ground truth, batch runner only):
  `score`-derived reporting in `evals.report`, deterministic failure
  classification in `evals.failures`, and the LLM analyst in `evals.reflect`.

`score` itself grades against ground truth and is used only by the graph's
final grading node and the eval harness.
"""

from agent.graph import graph

__all__ = ["graph"]
