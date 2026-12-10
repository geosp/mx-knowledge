---
status: accepted
date: 2026-12-10
supersedes: null
plan: docs/plans/2026-12-08-store-find-imported-knowledge
---

# ADR-0003: Original evidence is kept separate from derived content

## Context

mx-knowledge must stay independent of modality: text, scans, documents, recordings and web pages
are all knowledge items. Answers must be checkable against the original source, and reprocessing
must never alter what was originally received. MxWhisper's single transcription-shaped table
mixed source and derived data and tied the model to one modality. A generic model keeps evidence,
normalized content and AI-derived data apart.

## Decision

We will model knowledge as `Source` (an artifact plus its provenance) → `ContentVersion`
(immutable, checksummed, recording its processing version and config and the ingestion job that
created it) → `ContentChunk` (anchored by character offset, plus a native unit such as a page,
timestamp or byte when the provider supplied one). AI-derived summaries, keywords, categories and
embeddings attach to versions as separate data that is always distinguishable from evidence.

## Consequences

- Every chunk traces back to its source; precision is never invented (no page number unless the
  provider gave one).
- Reprocessing makes a new version and keeps the old one, so new settings never cost the original
  evidence and earlier OCR or transcription needn't be repeated.
- Each provider adapter must map its native positions (OCR pages, transcript segment times) onto
  chunk spans, and the native-unit vocabulary grows with each modality.
- Derived data needs its own provenance (which model, which version) and can't be stored inline on
  chunks.
