"""MLflow GenAI evaluation harness.

We do NOT hand-roll an eval loop. We use MLflow's native `mlflow.genai.evaluate()`:

    * the **dataset** is one record per document (inputs + the expected route as an
      expectation),
    * the **predict_fn** runs the graph and returns its decision — MLflow captures a trace
      per row automatically (LangChain autolog), so evaluation and tracing are one
      operation,
    * the **scorers** are deterministic code-based `@scorer`s (routing is exact-match
      classification — an LLM judge would be the wrong tool). They return ``"yes"``/``"no"``
      so the values are kept (``"pass"``/``"fail"`` are silently cast to None by MLflow).

This lets us validate, hands-off, that every document is sorted into the correct store, and
that the pipeline is idempotent — re-delivering a document never creates a duplicate record
(the ``DUP-*`` dataset cases + the ``no_duplicate`` scorer).
"""

from __future__ import annotations

import json

from . import config, observability, stores
from .graph import build_graph
from .state import new_state

# Map a routing decision to the store it lands in (for the second scorer).
_DECISION_TO_STORE = {
    "auto": "records_db",
    "clarify": "review_store",
    "review": "review_store",
    "quarantine": "review_store",
}


# Dedup / idempotency test cases. Each RE-DELIVERS an existing document body under a
# FRESH document_id (so it can't collide with the normal corpus rows under MLflow's
# parallel predict_fn), and asserts the second delivery does NOT create a second row.
_DEDUP_CASES = [
    # (fresh document_id, document body to reuse, expected first-delivery decision)
    ("DUP-AUTO-01", "V-PDF-01.json", "auto"),        # a clean record re-delivered
    ("DUP-QUAR-01", "I-INJ-01.json", "quarantine"),  # a quarantined document re-delivered
]


def build_eval_dataset(include_dedup: bool = True) -> list[dict]:
    """One record per document in the corpus, in MLflow GenAI dataset schema.

    ``inputs`` are what predict_fn receives; ``expectations`` are the ground truth the
    scorers compare against. When ``include_dedup`` is set, two extra records exercise the
    idempotency path by re-delivering the same document twice.
    """
    # Self-sufficient regardless of chapter order: generate the corpus if it's missing.
    if not (config.DATA_DIR / "manifest.json").exists():
        from doc_intake.data import reference_fixtures
        from doc_intake.data import generate as corpus

        config.ensure_dirs()
        reference_fixtures.generate()
        corpus.generate()

    manifest = json.loads((config.DATA_DIR / "manifest.json").read_text())
    records = []
    for m in manifest:
        expected_decision = m["expected_route"]
        records.append(
            {
                "inputs": {
                    "document_id": m["document_id"],
                    "raw_document_ref": f"{m['document_id']}.json",
                    "deliver_twice": False,
                },
                "expectations": {
                    "expected_decision": expected_decision,
                    "expected_store": _DECISION_TO_STORE[expected_decision],
                    "expected_rows": 1,  # one document -> exactly one row
                },
            }
        )

    if include_dedup:
        for did, body_ref, expected_decision in _DEDUP_CASES:
            records.append(
                {
                    "inputs": {
                        "document_id": did,
                        "raw_document_ref": body_ref,  # reuse an existing body under a fresh id
                        "deliver_twice": True,
                    },
                    "expectations": {
                        "expected_decision": expected_decision,  # from the FIRST delivery
                        "expected_store": _DECISION_TO_STORE[expected_decision],
                        "expected_rows": 1,  # re-delivery must NOT create a second row
                    },
                }
            )
    return records


def make_predict_fn():
    """Return a predict_fn(document_id, raw_document_ref) -> dict that runs the graph.

    MLflow calls this once per row and records a trace automatically. We reset the DB once
    up front (in the caller) so the run is reproducible.
    """
    app = build_graph()

    def predict(document_id: str, raw_document_ref: str, deliver_twice: bool = False) -> dict:
        # First delivery — this is the one whose decision we score.
        first = app.invoke(new_state(document_id, raw_document_ref, {}))
        decision = first.get("decision", "duplicate")

        if deliver_twice:
            # Re-deliver the SAME document (queue redelivery / crash-retry / replay).
            # The dedup check must short-circuit and no second row may be created.
            second = app.invoke(new_state(document_id, raw_document_ref, {}))
            second_decision = second.get("decision", "duplicate")  # expect short-circuit
        else:
            second_decision = None

        return {
            "decision": decision,
            "route_to": first.get("route_to", _DECISION_TO_STORE.get(decision)),
            "rows_in_stores": stores.count_for_document(document_id),  # for the no_duplicate scorer
            "second_delivery_decision": second_decision,
        }

    return predict


def get_scorers():
    """Three deterministic code-based scorers, returning yes/no (kept by MLflow)."""
    from mlflow.genai.scorers import scorer

    @scorer
    def routing_correct(outputs: dict, expectations: dict) -> str:
        """Did the document get the correct routing decision (auto/clarify/review/quarantine)?"""
        return "yes" if outputs.get("decision") == expectations.get("expected_decision") else "no"

    @scorer
    def correct_store(outputs: dict, expectations: dict) -> str:
        """Did it land in the correct store (clean records store vs. review store)?"""
        return "yes" if outputs.get("route_to") == expectations.get("expected_store") else "no"

    @scorer
    def no_duplicate(outputs: dict, expectations: dict) -> str:
        """Idempotency: exactly the expected number of rows exist for this document_id.

        For a re-delivered document this asserts the second delivery did NOT create a
        duplicate.
        """
        return "yes" if outputs.get("rows_in_stores") == expectations.get("expected_rows") else "no"

    return [routing_correct, correct_store, no_duplicate]


def run_evaluation():
    """Run the full MLflow GenAI evaluation. Returns the EvaluationResult.

    Caller is responsible for LLM mode (fixture/live). We init MLflow + reset the stores
    for a clean, reproducible pass.
    """
    import os

    import mlflow

    # MLflow runs a pre-flight "test prediction on the first sample" before the real eval.
    # That would run the first document through the graph TWICE — and our idempotency
    # dedup correctly treats the second pass as a duplicate, which would skew the metric.
    # Skip the pre-flight so every row is evaluated exactly once from a clean store.
    os.environ["MLFLOW_GENAI_EVAL_SKIP_TRACE_VALIDATION"] = "true"

    observability.init_mlflow()
    config.ensure_dirs()
    stores.reset_db()

    data = build_eval_dataset()
    predict_fn = make_predict_fn()
    scorers = get_scorers()

    with mlflow.start_run(run_name="document-intake-routing-eval"):
        result = mlflow.genai.evaluate(
            data=data,
            predict_fn=predict_fn,
            scorers=scorers,
        )
    return result
