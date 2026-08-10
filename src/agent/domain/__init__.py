"""Deterministic crossword rules: parsing, legality, pools, ranking, grading.

Everything here is pure logic -- no LLM calls, no prompts. Anything that needs
a model lives in `agent.llm`. `puzzle` holds the corpus's gold answers, but
nothing in this package renders them into solver-facing text; `score` is the
only module that grades against them, for the graph's grade node and the evals.
"""
