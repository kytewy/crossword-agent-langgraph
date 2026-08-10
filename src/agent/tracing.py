"""Build LangSmith tags and metadata from a puzzle's eval slices.

Tags are the filterable axes in the LangSmith UI, so they are namespaced flat
strings (`theme:animals`). Metadata carries the values worth reading or
aggregating on a run, including the continuous `interlock_density` that is too
high-cardinality to be a useful tag.

Everything here degrades to a no-op when tracing is off: `LANGSMITH_TRACING`
unset means there is no active run tree, and `annotate_current_run` swallows
that rather than making tracing a hard dependency of solving.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Dict, Iterator, List

from agent.domain.puzzle import Puzzle

# Corpus interlock_density spans 0.140-0.277 (mean 0.215). These thresholds cut
# it into three readable buckets so it can be filtered on as a tag as well.
_INTERLOCK_LOW = 0.19
_INTERLOCK_HIGH = 0.24


def interlock_bucket(density: float | None) -> str:
    """Bucket a continuous interlock density into low / medium / high."""
    if density is None:
        return "unknown"
    if density < _INTERLOCK_LOW:
        return "low"
    if density < _INTERLOCK_HIGH:
        return "medium"
    return "high"


def slice_tags(puzzle: Puzzle, model: str) -> List[str]:
    """Return the filterable slice tags for one puzzle run."""
    return [
        f"theme:{puzzle.theme}",
        f"difficulty:{puzzle.difficulty}",
        f"size:{puzzle.size}",
        f"interlock:{interlock_bucket(puzzle.interlock_density)}",
        f"model:{model}",
    ]


def slice_metadata(puzzle: Puzzle, model: str) -> Dict[str, Any]:
    """Return the run metadata for one puzzle run."""
    return {
        "puzzle_id": puzzle.id,
        "theme": puzzle.theme,
        "difficulty": puzzle.difficulty,
        "size": puzzle.size,
        "interlock_density": puzzle.interlock_density,
        "interlock_bucket": interlock_bucket(puzzle.interlock_density),
        "entry_count": len(puzzle.entries),
        "model": model,
    }


def trace_config(puzzle: Puzzle, model: str) -> Dict[str, Any]:
    """Return a RunnableConfig fragment carrying this puzzle's slices.

    Pass to `graph.ainvoke(..., config=trace_config(puzzle, model))`. LangChain
    propagates both to every child span, so the LLM call is filterable by the
    same slices as the run that contains it.
    """
    return {"tags": slice_tags(puzzle, model), "metadata": slice_metadata(puzzle, model)}


def annotate_current_run(puzzle: Puzzle, model: str) -> None:
    """Attach slice tags and metadata to the run currently being traced.

    Covers the entry points that do not go through the batch runner -- a run
    started from Studio only supplies a puzzle id, so the slices are not known
    until the node has loaded the puzzle. A no-op when tracing is disabled.
    """
    try:
        import langsmith as ls

        run = ls.get_current_run_tree()
        if run is None:
            return
        run.metadata.update(slice_metadata(puzzle, model))
        existing = set(run.tags or [])
        run.tags = list(run.tags or []) + [
            t for t in slice_tags(puzzle, model) if t not in existing
        ]
    except Exception:  # noqa: BLE001 - tracing must never break solving
        return


@contextmanager
def span(name: str, inputs: Dict[str, Any] | None = None) -> Iterator[Any]:
    """Open a named child span in the current trace; a no-op when tracing is off.

    Yields the run tree (call `.end(outputs=...)` on it, guarded by `if rt:`)
    or None. Acquisition is separated from the body so a caller's exception is
    never swallowed by the tracing guard.
    """
    cm = rt = None
    try:
        import langsmith as ls

        if ls.get_current_run_tree() is not None:
            cm = ls.trace(name=name, run_type="chain", inputs=inputs or {})
            rt = cm.__enter__()
    except Exception:  # noqa: BLE001 - tracing must never break solving
        cm = rt = None
    try:
        yield rt
    finally:
        if cm is not None:
            try:
                cm.__exit__(None, None, None)
            except Exception:  # noqa: BLE001 - tracing must never break solving
                pass
