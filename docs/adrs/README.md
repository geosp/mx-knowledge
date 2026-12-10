# Architecture decision records

ADRs record decisions that should outlive the plan that made them. `impl-plan` proposes them when a plan closes and writes them from its ADR template as `NNNN-<slug>.md`, numbered one past the highest existing ADR.

- Never edit an accepted ADR. A changed decision gets a new ADR that supersedes it.
- Smaller decisions, and decisions made outside a plan, go in the [decision log](../decision-log.md).

| ADR | Decision | Status |
| --- | --- | --- |
| [0001](0001-postgres-and-content-addressed-object-store.md) | PostgreSQL system of record and a content-addressed object store | accepted |
| [0002](0002-durable-ingestion-spine.md) | Durable ingestion on Temporal with ids-only payloads and compare-and-set job state | accepted |
| [0003](0003-evidence-separate-from-derived-content.md) | Original evidence is kept separate from derived content | accepted |
| [0004](0004-mcp-provider-adapters.md) | Providers are consumed as MCP servers through thin, rule-selected adapters | accepted |
