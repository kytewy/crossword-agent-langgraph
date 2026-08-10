"""The compiled graph: it builds, and it keeps the Studio vocabulary."""

from langgraph.pregel import Pregel

from agent.graph import graph

# The README diagram, graph.py's node functions, and LangSmith traces all use
# these five names -- one vocabulary everywhere is a documented invariant.
STUDIO_NODES = {"solve", "check_answers", "propose_candidates", "arbitrate_conflicts", "grade"}


def test_graph_compiles_with_studio_node_names() -> None:
    assert isinstance(graph, Pregel)
    assert STUDIO_NODES <= set(graph.nodes)
