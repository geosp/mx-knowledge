---
status: accepted
date: 2026-12-10
supersedes: null
plan: docs/plans/2026-12-08-store-find-imported-knowledge
---

# ADR-0004: Providers are consumed as MCP servers through thin, rule-selected adapters

## Context

OCR, document conversion, web search and extraction, and transcription already exist as
independently deployed services: ScanScribe MCP, Pandoc MCP, MixSearch MCP and mx-transcription
MCP. The spec forbids reimplementing them. The servers built on mcp-service-kit default to dynamic
discovery: a client sees only `search_tools`, `call_tool` and `get_instructions`, and must reach
real tools through them. Some keep job and upload state only in memory and purge it. Letting an
LLM choose how to call a known tool would add cost and nondeterminism to what is a lookup.
Transcription was first planned against MxWhisper's REST API; the owner chose mx-transcription MCP
instead on 2026-12-10, so all four providers share one integration style (decision log).

## Decision

We will consume every provider through `fastmcp.Client` (floor `>=4.1.3`), routing
`search_tools` → `call_tool`, behind thin adapters that pin each server's release tag and never
reimplement provider logic. A known content type selects its provider by deterministic rule; no
generative model takes part in routine orchestration. Adapters fetch results promptly and persist
them in our own storage, and make submission effectively-once in our own layer.

## Consequences

- One client seam, one fake MCP server and one set of provider fakes cover all four providers,
  and ordinary tests need no network or GPU.
- Per-tool annotations and approval hints are invisible under dynamic discovery, so the adapters
  must enforce their own call policy.
- Provider state is not our system of record: the adapters copy outputs into the object store
  before a provider can purge them.
- Providers aren't idempotent, so external side effects need the claim-then-store
  `idempotency_keys` table and advisory-lock fencing that the integration plan adds.
- Providers that share one backend identity (mx-transcription shows every transcription to every
  client) give no isolation; knowledge-base isolation stays entirely ours, and adapters never
  discover jobs by listing them.
- Every server we consume must have a release tag to pin; a server with no tag blocks its adapter.
