"""decide_route (the policy gate) + terminal writes.

decide_route is the policy gate — a RULE over the reviewer verdict + validation +
policy.yaml. It never asks a model. The terminal nodes are plain, idempotent DB writes then
END; the write *is* the escalation (there is no human-review node inside the graph).
"""

from __future__ import annotations

import mlflow
from mlflow.entities import SpanType

from .. import stores
from ..config import load_policy
from ..observability import decision_record
from ..state import DocIntakeState


@mlflow.trace(span_type=SpanType.CHAIN)
def decide_route(state: DocIntakeState) -> dict:
    """Policy engine. Precedence: quarantine -> clarify -> review -> auto."""
    # quarantine is decided earlier in security_screen; honour it if set.
    if state.get("decision") == "quarantine":
        return _record_decision(state, "quarantine", "security-flagged")

    policy = load_policy()
    v = state.get("validation", {})
    reviewer = state.get("reviewer_verdict", {})
    reviewer_pass = reviewer.get("verdict") == "pass"

    # clarify: incomplete or ambiguous
    if v.get("completeness", 0) < policy["thresholds"]["min_completeness"] or v.get("ambiguous_entities"):
        return _record_decision(state, "clarify", "incomplete_or_ambiguous")

    # auto-approve: every gate must pass (AND-combined)
    gates = {
        "reviewer_verdict_pass": reviewer_pass,
        "all_entities_resolved": v.get("all_entities_resolved", False),
        "submitter_known": v.get("submitter_known", False),
        "within_value_ceiling": v.get("within_value_ceiling", False),
        "no_value_override": v.get("no_value_override", False),
        "no_historical_anomaly": v.get("no_historical_anomaly", False),
    }
    if all(gates.values()):
        return _record_decision(state, "auto", "passed_all_gates", gates=gates)

    # otherwise review — record WHICH gate failed (auditable reason)
    failed = [k for k, ok in gates.items() if not ok]
    return _record_decision(state, "review", f"failed:{','.join(failed)}", gates=gates)


def _record_decision(state, decision, reason, gates=None):
    rec = decision_record(
        stage="decide_route",
        rule_outcomes={"decision": decision, "reason": reason, **(gates or {})},
        decision=decision,
    )
    route_to = "records_db" if decision == "auto" else "review_store"
    return {"decision": decision, "route_to": route_to, "audit_log": [rec],
            "validation": {**state.get("validation", {}), "route_reason": reason}}


def route_after_decision(state: DocIntakeState) -> str:
    """Conditional edge into the correct terminal node."""
    return {
        "auto": "stage_record",
        "clarify": "route_to_review",
        "review": "route_to_review",
        "quarantine": "route_to_review",
    }[state["decision"]]


# --------------------------------------------------------------------------------------
# Terminal writes — idempotent, then END
# --------------------------------------------------------------------------------------
def _build_record_row(state: DocIntakeState) -> dict:
    return {
        "document_id": state["document_id"],
        "submitter": state.get("resolve_identity", {}).get("submitter", {}).get("match"),
        "lines": state.get("resolve_identity", {}).get("lines", []),
        "total": state.get("validation", {}).get("record_total"),
        "extracted": state.get("extracted_record", {}),
    }


@mlflow.trace(span_type=SpanType.TOOL)
def stage_record_node(state: DocIntakeState) -> dict:
    """Idempotent upsert to the CLEAN store (records_db, STAGED)."""
    record_row = _build_record_row(state)
    stores.stage_record(state["document_id"], record_row)
    stores.append_audit(state["document_id"], state.get("audit_log", []))
    rec = decision_record(stage="stage_record", decision="STAGED", extra={"store": "records_db"})
    return {"route_to": "records_db", "audit_log": [rec]}


@mlflow.trace(span_type=SpanType.TOOL)
def route_to_review_node(state: DocIntakeState) -> dict:
    """Idempotent upsert to the NEEDS-HUMAN store, with the right reason."""
    reason = {"clarify": "CLARIFY", "review": "REVIEW", "quarantine": "QUARANTINE"}[state.get("decision", "review")]
    draft = {
        "extracted_record": state.get("extracted_record", {}),
        "resolve_identity": state.get("resolve_identity", {}),
        "reviewer_verdict": state.get("reviewer_verdict", {}),
        "validation": state.get("validation", {}),
        "security_verdict": state.get("security_verdict", {}),
        "route_reason": state.get("validation", {}).get("route_reason"),
    }
    stores.route_to_review(state["document_id"], reason, draft)
    stores.append_audit(state["document_id"], state.get("audit_log", []))
    rec = decision_record(stage="route_to_review", decision=reason, extra={"store": "review_store"})
    return {"route_to": "review_store", "audit_log": [rec]}
