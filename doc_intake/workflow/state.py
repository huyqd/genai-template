"""Graph state + the Pydantic schemas the LLMs must fill.

The ``DocIntakeState`` is the shared blackboard that flows through every node. Two fields
MUST use reducers — ``attachments`` (parallel attachment fan-out) and ``audit_log``
(appended at every node) — or we hit the classic "last write wins" bug that silently drops
fan-out results and audit entries.

The Pydantic models are the *structured-output contract* for the extractor (LLM #1) and
reviewer (LLM #2): the model is forced to emit JSON matching these shapes, so a
hallucinated field simply fails validation before it can reach a store.
"""

from __future__ import annotations

import operator
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, Field, field_validator
from typing_extensions import TypedDict


def _none_if_literal_null(v):
    """Some models emit the literal string "null" instead of JSON null for an empty
    optional field. Normalize it at validation time so a harmless formatting quirk of the
    model's structured-output layer never masquerades as a faithfulness error downstream."""
    if isinstance(v, str) and v.strip().lower() == "null":
        return None
    return v


# --------------------------------------------------------------------------------------
# Structured-output schemas (the NL -> struct contract)
# --------------------------------------------------------------------------------------
class RecordItem(BaseModel):
    """One line item on the record, as read from the document body/attachments."""

    raw_description: str = Field(description="Verbatim text as the submitter wrote it")
    quantity: Optional[float] = Field(default=None, description="Requested quantity, if stated")
    unit: Optional[str] = Field(default=None, description="Unit of measure, if stated (e.g. 'boxes', 'pcs')")
    stated_unit_value: Optional[float] = Field(default=None, description="Unit value/price if the submitter quoted one")
    catalog_hint: Optional[str] = Field(default=None, description="Any catalog/reference code the submitter mentioned")

    _norm_unit = field_validator("unit", mode="before")(_none_if_literal_null)
    _norm_hint = field_validator("catalog_hint", mode="before")(_none_if_literal_null)


class ExtractedRecord(BaseModel):
    """LLM #1 output. Interpretation only — no reference-data IDs are trusted yet."""

    submitter_name: Optional[str] = Field(default=None, description="Submitter / organization name as written")
    reference_id: Optional[str] = Field(default=None, description="Any reference number the submitter quoted (PO, ticket, case #, ...)")
    requested_date: Optional[str] = Field(default=None, description="Requested date if given (ISO if parseable)")
    currency: Optional[str] = Field(default=None, description="Currency code if stated (e.g. EUR)")
    items: list[RecordItem] = Field(default_factory=list)
    language: Optional[str] = Field(default=None, description="Detected language of the document")
    notes: Optional[str] = Field(default=None, description="Anything ambiguous or worth a human's attention")

    _norm_currency = field_validator("currency", mode="before")(_none_if_literal_null)
    _norm_date = field_validator("requested_date", mode="before")(_none_if_literal_null)


class ReviewerVerdict(BaseModel):
    """LLM #2 output — the independent judge."""

    verdict: Literal["pass", "flag", "reject"] = Field(
        description="pass = faithful & plausible; flag = needs human eyes; reject = clearly wrong"
    )
    faithfulness_issues: list[str] = Field(
        default_factory=list, description="Concrete mismatches between the extracted record and the source"
    )
    plausibility_issues: list[str] = Field(
        default_factory=list, description="Ways the record looks abnormal vs. the submitter's history"
    )
    reasoning: str = Field(description="One-paragraph justification the operator can read")


class SecurityVerdict(BaseModel):
    """Optional LLM classifier output for the subtle-injection case."""

    is_malicious: bool
    category: Literal["clean", "prompt_injection", "malicious_payload", "spam"] = "clean"
    reasoning: str = ""


# --------------------------------------------------------------------------------------
# The graph state
# --------------------------------------------------------------------------------------
class DocIntakeState(TypedDict, total=False):
    # --- identity / source ---
    document_id: str                                  # idempotency key + thread_id
    raw_document_ref: str                              # blob pointer, not raw bytes
    document_meta: dict                                # sender, domain, language, headers, correlation_id

    # --- populated as the graph runs ---
    attachments: Annotated[list, operator.add]         # attachment fan-out results (REDUCER)
    security_verdict: dict                             # risk score, flags, injection bool
    extracted_record: dict                             # ExtractedRecord (LLM #1)
    resolve_identity: dict                             # matched entity/catalog items/values
    historical_context: dict                           # past-record stats for this submitter (reference data)
    reviewer_verdict: dict                              # ReviewerVerdict (LLM #2)
    validation: dict                                   # rule outcomes, completeness, anomaly flags

    # --- decision / routing ---
    decision: str                                      # auto | review | clarify | quarantine
    route_to: str                                      # records_db | review_store

    # --- audit ---
    audit_log: Annotated[list, operator.add]           # append-only decision records (REDUCER)


def new_state(document_id: str, raw_document_ref: str, document_meta: dict) -> DocIntakeState:
    """Fresh state for one inbound document. Reducer fields start as empty lists."""
    return DocIntakeState(
        document_id=document_id,
        raw_document_ref=raw_document_ref,
        document_meta=document_meta,
        attachments=[],
        audit_log=[],
    )
