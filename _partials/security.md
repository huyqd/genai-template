Security is **architectural, not a prompt trick**:

*   **Agent has access to document text only** — no connection to production systems, downstream databases, or write APIs. Read-only access to reference/lookup data, nothing more.

*   **Guardrails against injection & malware:** Deterministic pattern detection + a classifier catch prompt injection and malicious payloads early — any hit escalates to quarantine.

*   **Untrusted content is always data, never instructions** — document body and attachments are treated as inert data blocks, never as commands.

*   **Sender authentication:** SPF/DKIM/DMARC (or the channel-appropriate equivalent) validation ensures the document genuinely came from an authorized source. Authentication failure forces human review.

*   **All decisions audit-logged:** Every extraction, review decision, and routing is stored in an append-only audit database — full traceability for compliance and forensics.
