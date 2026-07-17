"""Business validation — deterministic rules, incl. historical anomaly.

Everything here is a RULE: value tolerance/totals/completeness/anomaly. Rules must be
deterministic, explainable, and auditable — "flagged because total was 12x the submitter's
median" is a defensible reason a model's vibe is not. Thresholds live in policy.yaml so
they're a business dial.
"""

from __future__ import annotations

import mlflow
from mlflow.entities import SpanType

from ..config import load_policy
from ..observability import decision_record
from ..state import DocIntakeState


def _record_total(resolved: dict) -> float:
    total = 0.0
    for line in resolved.get("lines", []):
        qty = (line.get("raw") or {}).get("quantity") or 0
        value = line.get("contract_value") or (line.get("raw") or {}).get("stated_unit_value") or 0
        total += float(qty) * float(value)
    return total


def _completeness(state: DocIntakeState) -> float:
    """Fraction of required fields present. Simple, explainable."""
    extracted = state.get("extracted_record", {})
    resolved = state.get("resolve_identity", {})
    checks = [
        bool(resolved.get("submitter", {}).get("match")),
        bool(extracted.get("items")),
        all((li.get("quantity") for li in extracted.get("items", []))) if extracted.get("items") else False,
        resolved.get("all_entities_resolved", False),
    ]
    return sum(checks) / len(checks)


def _value_override(resolved: dict, tol_pct: float) -> bool:
    """Any line whose stated value deviates beyond tolerance from the contract value."""
    for line in resolved.get("lines", []):
        stated = (line.get("raw") or {}).get("stated_unit_value")
        contract = line.get("contract_value")
        if stated and contract and contract > 0:
            if abs(stated - contract) / contract * 100.0 > tol_pct:
                return True
    return False


def _historical_anomaly(state: DocIntakeState, total: float, thresholds: dict) -> dict:
    """Deterministic anomaly triggers. Returns flag + human-readable reasons."""
    hist = state.get("historical_context", {})
    resolved = state.get("resolve_identity", {})
    reasons = []

    median = hist.get("median_record_value")
    if median and total > thresholds["anomaly_total_k"] * median:
        reasons.append(f"record total {total:.0f} > {thresholds['anomaly_total_k']}x median {median:.0f}")

    per_item_max = hist.get("per_item_max_qty", {})
    for line in resolved.get("lines", []):
        code = line.get("resolved_code")
        qty = (line.get("raw") or {}).get("quantity") or 0
        if code in per_item_max and qty > thresholds["anomaly_qty_k"] * per_item_max[code]:
            reasons.append(f"qty {qty:.0f} of {code} > {thresholds['anomaly_qty_k']}x prior max {per_item_max[code]:.0f}")

    cats_ever = set(hist.get("categories_ever_seen", []))
    if cats_ever:  # only meaningful once we have history
        for line in resolved.get("lines", []):
            cat = line.get("category")
            if cat and cat not in cats_ever:
                reasons.append(f"category '{cat}' never previously seen")

    return {"no_historical_anomaly": len(reasons) == 0, "anomaly_reasons": reasons}


@mlflow.trace(span_type=SpanType.CHAIN)
def validate_business_rules(state: DocIntakeState) -> dict:
    policy = load_policy()
    th = policy["thresholds"]
    resolved = state.get("resolve_identity", {})

    total = _record_total(resolved)
    completeness = _completeness(state)
    anomaly = _historical_anomaly(state, total, th)

    submitter = resolved.get("submitter", {})
    validation = {
        **state.get("validation", {}),
        "record_total": total,
        "completeness": completeness,
        "all_entities_resolved": resolved.get("all_entities_resolved", False),
        "ambiguous_entities": resolved.get("ambiguous_entities", False),
        "submitter_known": submitter.get("match") is not None,
        "submitter_domain_bound": submitter.get("domain_bound", False),
        "within_value_ceiling": total <= th["max_auto_total"],
        "no_value_override": not _value_override(resolved, th["value_tolerance_pct"]),
        **anomaly,
    }
    rec = decision_record(
        stage="validate_business_rules",
        rule_outcomes={k: validation[k] for k in (
            "record_total", "completeness", "within_value_ceiling", "no_value_override", "no_historical_anomaly"
        )},
        decision="validated",
        extra={"anomaly_reasons": anomaly["anomaly_reasons"]},
    )
    return {"validation": validation, "audit_log": [rec]}
