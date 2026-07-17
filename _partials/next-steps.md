*   **Content-level deduplication:** catch semantic duplicates and amendments (same record, different document) via reference-number and content fingerprinting — beyond today's exact-message dedup.

*   **Amendments & cancellations:** extend beyond *create* to *update* / *delete*, routed through the **same committer**.

*   **Smarter anomaly detection:** per-submitter and seasonal baselines, plus a feedback loop where every operator decision tunes the thresholds.

*   **PII tokenization** as a dedicated upstream service (detect → tokenize → re-hydrate only in the committer), keeping real PII out of every model and trace.

*   **Model cost tuning:** measure whether a smaller model can do the same job as a larger one at lower cost, and switch models without changing the workflow.
