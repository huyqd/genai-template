Each document flows through named stages, and **every branch ends in a single store write, then stops**:

1.  **Ingest & parse** (RULE) — decode the document and each attachment (PDF/PPTX/XLSX), layout-preserving.
2.  **Security screen** (RULE / AGENT) — deterministic patterns + a classifier catch **prompt injection / malicious payloads** → **quarantine**.
3.  **Extract** (AGENT) — extract structured data from the document **subject, body, and attachments** into a strict schema; hallucinated fields simply fail validation.
4.  **Resolve** (RULE) — match submitter & catalog items against **read-only** reference data; pull the submitter's historical records.
5.  **Review** (AGENT) — an **independent LLM** checks the record is **faithful** to the source and **plausible** vs. history.
6.  **Deterministic validation** (RULE) — business rules: totals, value tolerance, completeness, **historical anomaly**.
7.  **Route** (RULE) — a **policy engine** (config, not code) decides: **auto-approve · clarify · review · quarantine**.
