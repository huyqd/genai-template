```{mermaid}
%%{init: {"flowchart": {"nodeSpacing": 100, "rankSpacing": 100, "useMaxWidth": false}, "themeVariables": {"fontSize": "16px"}}}%%
flowchart LR
    poller["Inbox / Intake Poller"] -->|document| wf["🤖 AGENTIC<br/>WORKFLOW"]
    wf -->|route record| ds["Downstream System"]

    classDef agent fill:#e8f0fe,stroke:#1a73e8,stroke-width:3px;
    classDef service fill:#f3f3f3,stroke:#666,stroke-width:1px;
    class wf agent;
    class poller,ds service;
```

**Core insight:** **Separation of concerns via independent services.** The agentic AI is isolated to document processing only — it **has no real access** to the downstream system and **cannot retrieve** documents from the inbox itself. Each service has a single responsibility and restricted permissions.

*   **Intake Poller:** Owns the inbox/queue and document retrieval. The workflow never touches the source — it only receives prepared document payloads.

*   **Agentic Workflow:** Processes document content and extracts structured data. Makes routing decisions (approve / escalate) but **cannot write to the downstream system or read the inbox.**

*   **Downstream Committer:** The only component with write access to the downstream system. It executes the workflow's routing decision — deterministic, auditable, no LLM involvement.
