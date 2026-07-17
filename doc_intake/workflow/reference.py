"""Read-only reference/lookup data access, plus the write-side committer.

This file encodes the single most important boundary in the whole design:

    * ``ReferenceReadClient`` is everything an LLM is ever allowed to touch — catalog
      items, values, known submitters, historical records. All READ.
    * ``commit_record`` is the ONLY write path. It is a plain function, never exposed as a
      tool to any model. In production this lives in a separate service with the only
      write-scoped credential to the downstream system.

Data is backed by CSV/JSON fixtures under ``data/reference/`` — the local stand-in for a
downstream system's read API.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import pandas as pd

from . import config


# --------------------------------------------------------------------------------------
# Read-only client — the ONLY surface exposed to LLM tools
# --------------------------------------------------------------------------------------
class ReferenceReadClient:
    """Read catalog items, values, submitters, historical records. No write methods exist."""

    def __init__(self, reference_dir: Path | None = None):
        self.reference_dir = reference_dir or config.REFERENCE_DIR

    @lru_cache(maxsize=8)
    def _load(self, name: str) -> pd.DataFrame:
        return pd.read_csv(self.reference_dir / f"{name}.csv")

    # ---- catalog items / values ----
    def search_items(self, query: str, limit: int = 5) -> list[dict]:
        """Fuzzy-ish catalog search over name + code (substring, case-insensitive)."""
        df = self._load("catalog_items")
        q = (query or "").lower().strip()
        if not q:
            return []
        mask = df["name"].str.lower().str.contains(q, na=False, regex=False) | df[
            "code"
        ].str.lower().str.contains(q, na=False, regex=False)
        # also try token overlap for multi-word queries
        if not mask.any():
            for token in q.split():
                if len(token) < 3:
                    continue
                mask = mask | df["name"].str.lower().str.contains(token, na=False, regex=False)
        return df[mask].head(limit).to_dict("records")

    def get_item(self, code: str) -> dict | None:
        df = self._load("catalog_items")
        hit = df[df["code"] == code]
        return hit.iloc[0].to_dict() if len(hit) else None

    def get_value(self, code: str, submitter_id: str | None = None) -> dict | None:
        """Contract/last-agreed value for a catalog code (optionally submitter-specific)."""
        df = self._load("values")
        hit = df[df["code"] == code]
        if submitter_id is not None and (hit["submitter_id"] == submitter_id).any():
            hit = hit[hit["submitter_id"] == submitter_id]
        return hit.iloc[0].to_dict() if len(hit) else None

    # ---- submitters ----
    def find_submitter_by_domain(self, domain: str) -> dict | None:
        df = self._load("submitters")
        hit = df[df["email_domain"].str.lower() == (domain or "").lower()]
        return hit.iloc[0].to_dict() if len(hit) else None

    def find_submitter_by_name(self, name: str) -> dict | None:
        df = self._load("submitters")
        q = (name or "").lower().strip()
        if not q:
            return None
        hit = df[df["name"].str.lower().str.contains(q, na=False, regex=False)]
        return hit.iloc[0].to_dict() if len(hit) else None

    # ---- historical records (feeds anomaly detection) ----
    def get_historical_context(self, submitter_id: str) -> dict:
        """Summarise a submitter's past records: median value, per-item max qty, categories."""
        df = self._load("record_history")
        h = df[df["submitter_id"] == submitter_id]
        if not h.empty:
            per_item_max = h.groupby("code")["quantity"].max().to_dict()
            categories = sorted(h["category"].dropna().unique().tolist())
            return {
                "n_records": int(h["record_id"].nunique()),
                "median_record_value": float(h.groupby("record_id")["line_total"].sum().median()),
                "max_record_value": float(h.groupby("record_id")["line_total"].sum().max()),
                "per_item_max_qty": {k: float(v) for k, v in per_item_max.items()},
                "categories_ever_seen": categories,
            }
        return {
            "n_records": 0,
            "median_record_value": None,
            "max_record_value": None,
            "per_item_max_qty": {},
            "categories_ever_seen": [],
        }


# --------------------------------------------------------------------------------------
# Write side — the committer. NOT a tool. Never handed to a model.
# --------------------------------------------------------------------------------------
def commit_record(record_row: dict, idempotency_key: str) -> dict:
    """Stand-in for ``POST /records`` on the downstream system, with an idempotency key.

    Appends to a local JSON file, deduping on the idempotency key so a retry after an
    ambiguous timeout never creates a duplicate — the same guarantee a real downstream
    system's idempotent write API gives.
    """
    committed_path = config.REFERENCE_DIR / "committed_records.json"
    existing = json.loads(committed_path.read_text()) if committed_path.exists() else {}
    if idempotency_key in existing:
        return {"status": "ALREADY_COMMITTED", "downstream_id": existing[idempotency_key]["downstream_id"]}
    downstream_id = f"REC-{len(existing) + 1:05d}"
    existing[idempotency_key] = {"downstream_id": downstream_id, "record": record_row}
    committed_path.write_text(json.dumps(existing, indent=2, default=str))
    return {"status": "COMMITTED", "downstream_id": downstream_id}
