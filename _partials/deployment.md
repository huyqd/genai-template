* **Serverless, event-driven architecture:** An **inbound gateway** ingests documents into **object storage + a queue**. The workflow runs on autoscaling compute (e.g. containers), scaling on queue depth — zero cost when idle.

* **Three-service pipeline:** **Poller** → **Agentic Workflow** → **Committer**. Each is independent, fault-isolated, with its own least-privilege credential.

* **Only the committer writes downstream:** Workflow produces rows; the committer polls and commits. **No LLM touches the downstream system** — safety enforced by infrastructure.

* **Data residency & persistence:** A managed relational database for Records, Review, audit. Object storage (encrypted, versioned) for raw documents. Model calls routed through a region that matches your data-residency requirements.

* **Human-in-the-loop is async:** Workflow writes and exits; operators work the Review store on their schedule. Throughput scales with compute, not human response time.

* **CI/CD & observability:** Build and test on every change, run the evaluation-suite on every PR, deploy via blue-green rollout. Infrastructure as code. MLflow traces all decisions.
