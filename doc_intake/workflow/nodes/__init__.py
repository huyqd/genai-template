"""Graph nodes — one module per stage of the pipeline.

Each node is a plain function ``(state) -> dict`` returning a partial state update. Keeping
them in separate files lets each Quarto sub-chapter import and demonstrate exactly one node
without dragging in the whole graph.
"""

from .ingest import normalize_and_dedupe, extract_attachments
from .security import security_screen, route_after_security
from .extract import extract_record
from .resolve import resolve_entities
from .review import review_record
from .validate import validate_business_rules
from .route import decide_route, route_after_decision, stage_record_node, route_to_review_node

__all__ = [
    "normalize_and_dedupe",
    "extract_attachments",
    "security_screen",
    "route_after_security",
    "extract_record",
    "resolve_entities",
    "review_record",
    "validate_business_rules",
    "decide_route",
    "route_after_decision",
    "stage_record_node",
    "route_to_review_node",
]
