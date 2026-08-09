"""Have a model reflect on a completed sweep's failures.

Strictly post-hoc. This sees ground-truth answers, so nothing it produces may
ever reach the solver -- it runs in the batch runner after scoring, never as a
graph node, and its output goes only into the report.

The counts it reasons over are computed deterministically in `failures.py`; the
model's job is to explain mechanism, not to produce numbers.
"""

from __future__ import annotations

from typing import Any, Dict, List, Sequence

from langchain_openai import ChatOpenAI

from agent.failures import cross_tab, render_table, sample_failures
from agent.solve import DEFAULT_MODEL

SYSTEM_PROMPT = """You analyze evaluation results for a crossword-solving model.

You are given a failure breakdown that was computed deterministically, a sample
of individual failures, and accuracy by slice.

Write a short Findings section in markdown, at most 250 words:
- What is the dominant failure mechanism, and what does the evidence suggest is
  causing it? Point at specific examples.
- Anything notable in how failures vary by difficulty or theme.
- One or two concrete, testable suggestions for improving the solver.

Rules:
- The counts given to you are authoritative. Never restate them incorrectly, and
  never invent numbers that are not present.
- If the evidence does not support a claim, say so rather than speculating.
- Do not pad. No preamble, no restating the whole table.
"""


def build_analyst_prompt(
    rows: Sequence[Dict[str, Any]], aggregate: Dict[str, Any]
) -> List[Dict[str, str]]:
    """Assemble the analyst's input from classified failures and slice rates."""
    samples = sample_failures(rows)
    sample_lines = [
        f"  [{r['category']}] {r['puzzle']} {r['key']}: "
        f"expected {r['expected']} ({r['exp_len']}) -> got {r['predicted'] or '(none)'} "
        f"({r['pred_len']}) | clue: {r['clue']}"
        for r in samples
    ]

    slice_lines = []
    for dimension in ("difficulty", "theme"):
        slice_lines.append(f"{dimension}:")
        for name, s in aggregate["by"][dimension].items():
            slice_lines.append(
                f"  {name}: exact-match {s['exact_match']:.3f} "
                f"({s['correct']}/{s['entries']} entries, {s['solved']}/{s['puzzles']} solved)"
            )

    overall = aggregate["overall"]
    user = "\n\n".join(
        [
            f"Overall exact-match: {overall['exact_match']:.3f} "
            f"({overall['correct']}/{overall['entries']} entries). "
            f"Fully solved: {overall['solved']}/{overall['puzzles']} puzzles.",
            "Failure breakdown:\n" + render_table(rows),
            "By difficulty:\n" + cross_tab(rows, "difficulty"),
            "Accuracy by slice:\n" + "\n".join(slice_lines),
            f"Sample failures ({len(samples)} of {len(rows)}):\n" + "\n".join(sample_lines),
        ]
    )
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]


async def reflect(
    rows: Sequence[Dict[str, Any]], aggregate: Dict[str, Any], model: str = DEFAULT_MODEL
) -> str:
    """Return a markdown Findings section, or an empty string if nothing failed."""
    if not rows:
        return ""
    llm = ChatOpenAI(model=model)
    response = await llm.ainvoke(build_analyst_prompt(rows, aggregate))
    return str(response.content).strip()
