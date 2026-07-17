"""Central paths, model IDs, and policy loading.

Everything that differs between "local/offline demo" and "cloud production" is funnelled
through here (see the Architecture chapter of the Quarto site for the deployment mapping).
"""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

# --------------------------------------------------------------------------------------
# Paths (the local stand-ins for object storage / a managed database in production)
# --------------------------------------------------------------------------------------
PKG_DIR = Path(__file__).resolve().parent
PROJECT_DIR = PKG_DIR.parent.parent
DATA_DIR = PKG_DIR.parent / "data"
BLOB_DIR = DATA_DIR / "attachments"       # object-storage stand-in: raw attachments on disk
DOCUMENT_DIR = DATA_DIR / "documents"     # inbox stand-in: .json document envelopes
REFERENCE_DIR = DATA_DIR / "reference"    # read-only reference/lookup data (CSV/JSON)
FIXTURE_DIR = DATA_DIR / "fixtures"       # recorded LLM outputs for offline replay
STORE_DB = DATA_DIR / "records.db"        # database stand-in: SQLite (two stores + audit)
POLICY_PATH = PKG_DIR / "policy.yaml"

# --------------------------------------------------------------------------------------
# Model selection. Extractor and reviewer are DELIBERATELY different models (even
# different providers/families where possible) for error diversity — the whole point of
# the dual-LLM pattern is that a second, independently-behaving model catches mistakes a
# self-check would miss.
#
# This template ships wired to Amazon Bedrock because that's what was available/verified
# while building it, but nothing in workflow/ is Bedrock-specific except llm.py's
# `_get_chat()` — swap that one function for any LangChain chat model (OpenAI, Vertex,
# Anthropic direct, local Ollama, ...) and everything else keeps working unchanged.
# --------------------------------------------------------------------------------------
BEDROCK_REGION = os.environ.get("BEDROCK_REGION", "eu-central-1")
MODEL_EXTRACTOR = os.environ.get("MODEL_EXTRACTOR", "eu.anthropic.claude-sonnet-4-20250514-v1:0")  # LLM #1 — accuracy on messy documents
MODEL_REVIEWER = os.environ.get("MODEL_REVIEWER", "eu.amazon.nova-pro-v1:0")                        # LLM #2 — different model/provider, adversarial persona
MODEL_SECURITY = os.environ.get("MODEL_SECURITY", "eu.anthropic.claude-3-haiku-20240307-v1:0")     # cheap/fast pre-screen classifier

# --------------------------------------------------------------------------------------
# LLM execution mode: "live" (real model calls, recording fixtures as it goes) or
# "fixture" (replay recorded fixtures, zero network/credentials).
# Set LLM_MODE=fixture to run/render the whole template fully offline.
# --------------------------------------------------------------------------------------
LLM_MODE = os.environ.get("LLM_MODE", "fixture")

# MLflow tracking — a local SQLite-backed store by default; point at any MLflow server
# in production by overriding MLFLOW_TRACKING_URI.
MLFLOW_TRACKING_URI = os.environ.get("MLFLOW_TRACKING_URI", f"sqlite:///{PROJECT_DIR / 'mlflow.db'}")
MLFLOW_EXPERIMENT = "doc_intake_workflow"


@lru_cache(maxsize=1)
def load_policy() -> dict:
    """Load policy.yaml once. decide_route + validation read thresholds from here."""
    with open(POLICY_PATH) as f:
        return yaml.safe_load(f)


def ensure_dirs() -> None:
    for d in (DATA_DIR, BLOB_DIR, DOCUMENT_DIR, REFERENCE_DIR, FIXTURE_DIR):
        d.mkdir(parents=True, exist_ok=True)
