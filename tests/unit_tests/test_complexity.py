"""Complexity gate: the py-complexity thresholds, enforced by the test suite.

Every function under src/agent and scripts must keep a lizard CCN of at most
8 (the project's chosen bar: 1-5 excellent, 6-10 good), stay below radon's
cyclomatic rank C (< 11), and stay within the SonarSource cognitive-complexity
threshold (<= 15). Because this lives in the suite, any code change that
breaches a threshold fails `uv run pytest` immediately -- no separate command
to remember. Rationale and discovery commands: CLAUDE.md.
"""

import ast
from pathlib import Path

import lizard
from cognitive_complexity.api import get_cognitive_complexity
from radon.complexity import cc_visit

_REPO = Path(__file__).resolve().parents[2]
SCAN_DIRS = (_REPO / "src" / "agent", _REPO / "scripts")
CYCLOMATIC_MAX = 10  # radon rank C starts at 11
COGNITIVE_MAX = 15  # SonarSource's recommended function threshold
LIZARD_CCN_MAX = 8  # the project's bar; radon counts differently, hence its own cap


def _agent_files():
    files = [path for scan_dir in SCAN_DIRS for path in sorted(scan_dir.rglob("*.py"))]
    assert files, f"no Python files found under {SCAN_DIRS}"
    return files


def test_cyclomatic_stays_below_rank_c():
    offenders = []
    for path in _agent_files():
        for block in cc_visit(path.read_text(encoding="utf-8")):
            if block.complexity > CYCLOMATIC_MAX:
                offenders.append(
                    f"{path.name}:{block.lineno} {block.name} ({block.complexity})"
                )
    assert not offenders, (
        f"cyclomatic complexity above {CYCLOMATIC_MAX} (radon rank C):\n  "
        + "\n  ".join(offenders)
    )


def test_cognitive_complexity_within_threshold():
    offenders = []
    for path in _agent_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                score = get_cognitive_complexity(node)
                if score > COGNITIVE_MAX:
                    offenders.append(f"{path.name}:{node.lineno} {node.name} ({score})")
    assert not offenders, (
        f"cognitive complexity above {COGNITIVE_MAX}:\n  " + "\n  ".join(offenders)
    )


def test_lizard_ccn_within_threshold():
    offenders = []
    for path in _agent_files():
        for func in lizard.analyze_file(str(path)).function_list:
            if func.cyclomatic_complexity > LIZARD_CCN_MAX:
                offenders.append(
                    f"{path.name}:{func.start_line} {func.name} "
                    f"({func.cyclomatic_complexity})"
                )
    assert not offenders, (
        f"lizard CCN above {LIZARD_CCN_MAX}:\n  " + "\n  ".join(offenders)
    )
