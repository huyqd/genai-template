"""Observability — MLflow tracing + the decision-record helper feeding the audit ledger.

Two logging tiers live in the workflow itself:

    * AI observability (MLflow tracing). ``mlflow.langchain.autolog()`` auto-traces the
      whole LangGraph run (every node span, every model call, tokens, latency). We key each
      trace's *session* to ``document_id`` so a trace maps 1:1 to an inbound document (the
      OTel ``gen_ai.session.id`` convention).
    * Transactional audit ledger — the append-only ``decision_record`` written at every
      node into ``state["audit_log"]`` and persisted to SQLite by the store layer.

A SIEM/security-log tier is out of scope for this local template; a print/log stands in.

PII note: keep raw PII out of trace spans where possible — many real deployments tokenize
before the workflow sees text, so traces only ever see tokens, not raw personal data.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
from typing import Any

from . import config

_MLFLOW_READY = False


def init_mlflow() -> str:
    """Configure MLflow tracking + LangChain autolog. Idempotent. Returns experiment name."""
    global _MLFLOW_READY
    import mlflow

    mlflow.set_tracking_uri(config.MLFLOW_TRACKING_URI)
    mlflow.set_experiment(config.MLFLOW_EXPERIMENT)
    if not _MLFLOW_READY:
        # Auto-trace LangGraph/LangChain: node spans, model calls, tokens, latency.
        mlflow.langchain.autolog()
        _MLFLOW_READY = True
    return config.MLFLOW_EXPERIMENT


def tag_trace_with_document(document_id: str, extra: dict | None = None) -> None:
    """Key the active trace to this document (session = document_id)."""
    import mlflow

    meta = {"mlflow.trace.session": document_id}
    if extra:
        meta.update({f"doc_intake.{k}": str(v) for k, v in extra.items()})
    try:
        mlflow.update_current_trace(metadata=meta)
    except Exception:
        # tracing is best-effort observability; never let it break the pipeline
        pass


def _hash_inputs(payload: Any) -> str:
    return hashlib.sha256(repr(payload).encode()).hexdigest()[:16]


def decision_record(
    *,
    stage: str,
    inputs: Any = None,
    model: str | None = None,
    tool_calls: list | None = None,
    rule_outcomes: dict | None = None,
    decision: str | None = None,
    actor: str = "workflow",
    extra: dict | None = None,
) -> dict:
    """Build one append-only decision record for the audit_log (the audit ledger)."""
    rec = {
        "stage": stage,
        "inputs_hash": _hash_inputs(inputs) if inputs is not None else None,
        "model": model,
        "tool_calls": tool_calls or [],
        "rule_outcomes": rule_outcomes or {},
        "decision": decision,
        "actor": actor,
        "created_at": _dt.datetime.now(_dt.timezone.utc).isoformat(),
    }
    if extra:
        rec.update(extra)
    return rec
