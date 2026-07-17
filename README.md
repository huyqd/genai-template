# GenAI Document Intake Template

A reusable, runnable template for an **agentic workflow that turns unstructured inbound
documents into validated structured records — safely and auditably.**

It generalizes a working case study (originally an order-intake pipeline for a specific
company) into a domain-neutral pattern: **classify/extract → independently review → validate
deterministically → route to one of a small set of typed outcomes.** Swap in your own domain
(support tickets, claims, applications, invoices, ...) by changing the extraction schema, the
reference-data lookups, and the policy thresholds — the architecture underneath does not change.

## Why this template exists

Most "agentic AI" demos are a single LLM with tools in a free-roaming loop. This one is not. It
is built on a small set of deliberate architectural choices that make it *safe to point at real
business data*:

- **A LangGraph `StateGraph`, not an agent loop.** Every stage is a named node with an explicit
  edge to the next. You can read the whole pipeline as a diagram, unit-test each node in
  isolation, and reason about exactly what happens on every input.
- **Dual-LLM pattern.** An **extractor** model turns unstructured text into a strict Pydantic
  schema (a hallucinated field simply fails validation). A **separate, different model** acts as
  an independent **reviewer**, re-checking faithfulness and plausibility — catching errors a
  self-check would miss. This template ships wired to two different model families (Anthropic
  Claude + Amazon Nova) specifically so the two roles don't share blind spots.
- **No LLM ever holds a write credential.** The only tools ever handed to a model are read-only
  lookups against reference data. The one function that writes to a downstream system
  (`reference.commit_record`) is a plain function, never exposed as a tool — in production it
  lives in a separate service with its own least-privilege credential. A fully successful prompt
  injection can, at worst, force a `pass` verdict or a bad extraction — it cannot cause a write.
- **Deterministic security screen.** Regex signatures for prompt-injection and malicious-payload
  patterns run before any untrusted text reaches an LLM; a hit *escalates to quarantine* rather
  than being silently scrubbed.
- **Two-store + policy-file routing.** A `policy.yaml` (not code) decides auto-approve vs.
  clarify vs. review vs. quarantine. Auto-approved records land in a clean store; everything else
  lands in a review store with full evidence attached for a human — the workflow **never blocks
  on a human**, it always exits after exactly one store write.
- **Fixture/live dual-mode LLM layer.** Every structured LLM call is keyed by a hash of
  `(model, system prompt, user prompt, schema)`. In `live` mode it calls a real model and records
  the JSON response as a fixture; in `fixture` mode it replays the recorded fixture with **zero
  network calls and zero credentials**. This is what makes the whole template — including the
  Quarto site — fully reproducible offline.
- **MLflow observability + an evaluation gate.** Every node and LLM call is traced
  (`mlflow.langchain.autolog()`); an evaluation suite runs the whole graph over a small labelled
  corpus and asserts 100% correct routing + idempotency as a regression gate.

## Quickstart

```bash
# 1. install dependencies (Python 3.13, managed with uv)
uv sync

# 2. generate the synthetic reference data + document corpus (deterministic, no LLM)
uv run python -m doc_intake.data.reference_fixtures
uv run python -m doc_intake.data.generate

# 3. run the workflow end to end in fixture mode (no network, no credentials)
LLM_MODE=fixture uv run python -c "
from doc_intake.workflow.graph import run_document
from doc_intake.workflow import stores, config
config.ensure_dirs(); stores.reset_db()
final = run_document('V-PDF-01', 'V-PDF-01.json')
print(final['decision'], final['route_to'])
"

# 4. run the full evaluation suite (asserts correct routing + idempotency across the corpus)
LLM_MODE=fixture uv run python -c "
from doc_intake.workflow.evaluation import run_evaluation
result = run_evaluation()
print(dict(result.metrics))
"

# 5. render the Quarto site fully offline
LLM_MODE=fixture uv run quarto render
```

The synthetic corpus + all recorded LLM fixtures are **committed to the repo** (see
`.gitignore`) specifically so step 5 works for anyone who clones it, with no AWS account, no API
key, and no network access.

## Swapping in a real model provider

The only provider-specific code in the entire template is `_get_chat()` in
`doc_intake/workflow/llm.py`. It currently builds a `ChatBedrockConverse` (Amazon Bedrock). To
point at a different provider:

1. Replace the body of `_get_chat()` with the equivalent LangChain chat-model constructor (e.g.
   `ChatOpenAI`, `ChatVertexAI`, `ChatAnthropic`, `ChatOllama`, ...).
2. Update `MODEL_EXTRACTOR` / `MODEL_REVIEWER` / `MODEL_SECURITY` in `doc_intake/workflow/config.py`
   to that provider's model IDs.
3. Set `LLM_MODE=live` and run the corpus once to record fresh fixtures:

   ```bash
   LLM_MODE=live uv run python -c "
   import json
   from doc_intake.workflow.graph import run_document
   from doc_intake.workflow import stores, config
   config.ensure_dirs(); stores.reset_db()
   manifest = json.loads((config.DATA_DIR / 'manifest.json').read_text())
   for m in manifest:
       run_document(m['document_id'], f\"{m['document_id']}.json\")
   "
   ```

Every other module (`graph.py`, `nodes/*.py`, `state.py`, `stores.py`, `policy.yaml`, ...) is
provider-agnostic and needs no change.

## Project layout

```
genai-template/
├── _quarto.yml                      # self-contained Quarto website
├── 00-06 *.qmd                      # exec summary, architecture, data, workflow, obs,
│                                     # business case, evaluation
├── 03a-03e *.qmd                    # per-node deep-dive sub-chapters
├── 00-executive-summary-slides.qmd  # reveal.js C-level deck
├── _partials/                       # narrative shared between chapters + slides
├── custom.css, slides-custom.scss   # site/deck styling
├── doc_intake/                      # the runnable package (single source of truth)
│   ├── workflow/
│   │   ├── state.py                 # graph state + Pydantic structured-output schemas
│   │   ├── config.py                # paths, model IDs, LLM_MODE, policy loader
│   │   ├── policy.yaml              # routing thresholds — a business dial, not code
│   │   ├── llm.py                   # fixture/live dual-mode structured LLM calls
│   │   ├── reference.py             # read-only reference-data client + the (non-tool) committer
│   │   ├── stores.py                # SQLite: clean store, review store, audit ledger
│   │   ├── observability.py         # MLflow tracing + audit decision records
│   │   ├── evaluation.py            # mlflow.genai.evaluate() harness
│   │   ├── parsers.py                # deterministic PDF/PPTX/XLSX -> text parsers
│   │   ├── graph.py                  # assembles the LangGraph StateGraph
│   │   └── nodes/                    # one module per graph node
│   └── data/
│       ├── reference_fixtures.py    # deterministic reference/lookup data generator
│       ├── generate.py              # synthetic document corpus generator
│       ├── documents/, attachments/, reference/  # generated inputs (committed)
│       └── fixtures/                # recorded LLM outputs for offline replay (committed)
└── pyproject.toml
```

## The one principle

> **The agent decides; deterministic services act. LLMs interpret · rules decide · humans
> authorize — and no LLM ever holds a write credential to the downstream system.**

## Dependencies

Managed with `uv`. Core: `langgraph`, `langchain`, `langchain-aws` (swap for another provider
integration if desired), `pydantic`, `mlflow`, `pyyaml`, `pandas`. Attachment parsing:
`pymupdf4llm`, `python-pptx`, `openpyxl`, `reportlab` (only needed if you keep real
PDF/PPTX/XLSX generation/parsing — trim these if your domain's inputs are plain text).
