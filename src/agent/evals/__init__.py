"""Post-hoc evaluation: scoring rollups, failure classification, reflection.

Everything in this package runs in the batch runner AFTER a sweep is scored,
and everything here may see ground-truth answers. That is the boundary: nothing
in `agent.evals` may be imported by the solver path (`agent.graph`,
`agent.llm`, `agent.domain.candidates`, ...), or the eval would leak the answer key
into the thing being evaluated.
"""
