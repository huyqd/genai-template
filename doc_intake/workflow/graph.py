"""Assemble the LangGraph StateGraph.

The graph is fire-and-forget: every path ends in a terminal "route to store" node, then
END. It never calls interrupt() and never blocks on a human. The dedup short-circuit and
the security quarantine are conditional edges out of the early nodes.

    START -> normalize -> attachments -> security_screen --(quarantine)--> route_to_review -> END
                                              |--(duplicate)-------------> route_to_review -> END
                                              |--(safe)--> extract -> resolve -> review
                                                          -> validate -> decide_route
                                                              |--(auto)-----> stage_record    -> END
                                                              |--(else)-----> route_to_review  -> END
"""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from . import nodes
from .state import DocIntakeState


def build_graph(checkpointer=None):
    """Build and compile the document-intake graph.

    ``checkpointer`` is optional: the graph is idempotent and fire-and-forget, so it runs
    fine checkpointer-less. Pass a SqliteSaver for durable run history.
    """
    g = StateGraph(DocIntakeState)

    # --- nodes ---
    g.add_node("normalize", nodes.normalize_and_dedupe)
    g.add_node("attachments", nodes.extract_attachments)
    g.add_node("security_screen", nodes.security_screen)
    g.add_node("extract", nodes.extract_record)
    g.add_node("resolve", nodes.resolve_entities)
    g.add_node("review", nodes.review_record)
    g.add_node("validate", nodes.validate_business_rules)
    g.add_node("decide_route", nodes.decide_route)
    g.add_node("stage_record", nodes.stage_record_node)
    g.add_node("route_to_review", nodes.route_to_review_node)

    # --- linear ingest ---
    g.add_edge(START, "normalize")
    g.add_edge("normalize", "attachments")
    g.add_edge("attachments", "security_screen")

    # --- security branch (primary injection enforcement) ---
    # A duplicate is ALREADY in a store (idempotency): short-circuit straight to END, never
    # re-write. Quarantine writes to the Review store. Safe continues to extraction.
    g.add_conditional_edges(
        "security_screen",
        nodes.route_after_security,
        {"quarantine": "route_to_review", "duplicate": END, "safe": "extract"},
    )

    # --- happy path ---
    g.add_edge("extract", "resolve")
    g.add_edge("resolve", "review")
    g.add_edge("review", "validate")
    g.add_edge("validate", "decide_route")

    # --- routing branch ---
    g.add_conditional_edges(
        "decide_route",
        nodes.route_after_decision,
        {"stage_record": "stage_record", "route_to_review": "route_to_review"},
    )

    # --- terminal ---
    g.add_edge("stage_record", END)
    g.add_edge("route_to_review", END)

    return g.compile(checkpointer=checkpointer)


def run_document(document_id: str, raw_document_ref: str, document_meta: dict | None = None, checkpointer=None) -> dict:
    """Convenience: run one inbound document end-to-end and return the final state.

    ``thread_id = document_id`` — one run per document.
    """
    from .state import new_state

    app = build_graph(checkpointer=checkpointer)
    init = new_state(document_id, raw_document_ref, document_meta or {})
    config = {"configurable": {"thread_id": document_id}} if checkpointer else {}
    return app.invoke(init, config=config)
