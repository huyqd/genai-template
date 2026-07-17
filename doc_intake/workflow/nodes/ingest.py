"""Normalize/dedupe and attachment extraction (rules, no LLM)."""

from __future__ import annotations

import json
from pathlib import Path

import mlflow
from mlflow.entities import SpanType

from .. import stores
from ..config import BLOB_DIR, DOCUMENT_DIR
from ..observability import decision_record
from ..parsers import parse_attachment
from ..state import DocIntakeState


def _load_document(raw_document_ref: str) -> dict:
    """Load the document envelope JSON from the blob store (local file stand-in for object storage)."""
    path = Path(raw_document_ref)
    if not path.is_absolute():
        path = DOCUMENT_DIR / raw_document_ref
    return json.loads(path.read_text())


@mlflow.trace(span_type=SpanType.PARSER)
def normalize_and_dedupe(state: DocIntakeState) -> dict:
    """Parse the document envelope, add a language hint, and short-circuit on dedup.

    If this exact ``document_id`` already landed in a store, we mark it seen so the graph
    can short-circuit — the exact-duplicate guard (a semantic-dup gap is a known limitation,
    covered in the Next Steps section).
    """
    doc = _load_document(state["raw_document_ref"])
    sender = doc.get("from", "")
    domain = sender.split("@")[-1].lower() if "@" in sender else ""
    meta = {
        **state.get("document_meta", {}),
        "sender": sender,
        "domain": domain,
        "subject": doc.get("subject", ""),
        "language": doc.get("language", "unknown"),
        "body": doc.get("body", ""),
        "attachments": doc.get("attachments", []),
        "correlation_id": doc.get("correlation_id"),
    }
    seen = stores.already_processed(state["document_id"])
    rec = decision_record(
        stage="normalize_and_dedupe",
        rule_outcomes={"already_processed": seen, "language": meta["language"]},
        decision="short_circuit" if seen else "continue",
    )
    return {"document_meta": meta, "validation": {"already_processed": seen}, "audit_log": [rec]}


@mlflow.trace(span_type=SpanType.CHAIN)
def extract_attachments(state: DocIntakeState) -> dict:
    """Decode each attachment to text/markdown (fan-out worker per file).

    In production this is a LangGraph ``Send`` fan-out (one worker per file); locally we
    loop — the ``attachments`` reducer means the shape is identical either way.
    """
    docs = []
    tool_calls = []
    for att in state["document_meta"].get("attachments", []):
        blob = BLOB_DIR / att
        parsed = parse_attachment(blob)
        docs.append(parsed)
        tool_calls.append({"tool": "parse_attachment", "arg": att, "ok": parsed["error"] is None})
    rec = decision_record(
        stage="extract_attachments",
        tool_calls=tool_calls,
        rule_outcomes={"n_attachments": len(docs)},
        decision="continue",
    )
    return {"attachments": docs, "audit_log": [rec]}
