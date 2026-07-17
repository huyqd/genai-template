"""Entity resolution — read-only reference data, "LLM proposes, rule accepts".

Design note: in production this is a *constrained ReAct sub-agent* given the read-only
reference-data tools (``search_items``, ``get_value``, ``find_submitter_*``) and a
``recursion_limit``. For a reproducible template we implement the deterministic core —
reference-data search proposes candidates, a rule accepts the match — which is the exact
contract the ReAct agent would have to satisfy anyway. The key invariant is unchanged:
**every reference-data tool here is read-only**, so even a hijacked resolver can only
*read* master data.

This node also pulls the submitter's historical records into ``historical_context`` — the
fuel for anomaly detection and the reviewer's plausibility check.
"""

from __future__ import annotations

import mlflow
from mlflow.entities import SpanType

from ..observability import decision_record
from ..reference import ReferenceReadClient
from ..state import DocIntakeState

_reference = ReferenceReadClient()


def _resolve_submitter(state: DocIntakeState) -> dict:
    """Domain match first (strongest), then name. Records which signal won."""
    domain = state["document_meta"].get("domain", "")
    extracted = state.get("extracted_record", {})
    by_domain = _reference.find_submitter_by_domain(domain) if domain else None
    if by_domain:
        return {"match": by_domain, "matched_on": "email_domain", "domain_bound": True}
    by_name = _reference.find_submitter_by_name(extracted.get("submitter_name") or "")
    if by_name:
        return {"match": by_name, "matched_on": "name_only", "domain_bound": False}
    return {"match": None, "matched_on": None, "domain_bound": False}


def _resolve_line(item: dict, submitter_id: str | None) -> dict:
    """Propose a catalog code via reference search; accept only a confident single candidate."""
    hint = item.get("catalog_hint") or item.get("raw_description") or ""
    candidates = _reference.search_items(hint)
    if not candidates:
        return {"raw": item, "resolved_code": None, "candidates": [], "status": "unresolved"}
    best = candidates[0]
    value = _reference.get_value(best["code"], submitter_id)
    return {
        "raw": item,
        "resolved_code": best["code"],
        "resolved_name": best["name"],
        "category": best.get("category"),
        "contract_value": (value or {}).get("unit_value"),
        "candidates": candidates,
        "status": "resolved" if len(candidates) == 1 else "ambiguous",
    }


@mlflow.trace(span_type=SpanType.AGENT)
def resolve_entities(state: DocIntakeState) -> dict:
    subm = _resolve_submitter(state)
    submitter_id = (subm["match"] or {}).get("submitter_id")

    lines = [_resolve_line(li, submitter_id) for li in state.get("extracted_record", {}).get("items", [])]
    hist = _reference.get_historical_context(submitter_id) if submitter_id else {}

    all_resolved = bool(lines) and all(l["status"] == "resolved" for l in lines) and subm["match"] is not None
    any_ambiguous = any(l["status"] == "ambiguous" for l in lines)

    resolved = {
        "submitter": subm,
        "lines": lines,
        "all_entities_resolved": all_resolved,
        "ambiguous_entities": any_ambiguous,
    }
    tool_calls = [{"tool": "search_items", "arg": l["raw"].get("raw_description")} for l in lines]
    tool_calls.append({"tool": "get_historical_context", "arg": submitter_id})
    rec = decision_record(
        stage="resolve_entities",
        tool_calls=tool_calls,
        rule_outcomes={
            "submitter_matched_on": subm["matched_on"],
            "all_resolved": all_resolved,
            "ambiguous": any_ambiguous,
        },
        decision="resolved" if all_resolved else ("ambiguous" if any_ambiguous else "incomplete"),
    )
    return {"resolve_identity": resolved, "historical_context": hist, "audit_log": [rec]}
