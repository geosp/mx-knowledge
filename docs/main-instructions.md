# mx-knowledge: Project Inception and Implementation Specification

## 1. Project Mission

Design and implement a production-grade, open-source, self-hosted knowledge management engine named **mx-knowledge**, starting from the currently empty `mx-knowledge` project directory.

The platform will acquire information from multiple sources, normalize its content, understand its meaning, dynamically categorize it, persist it, and make it accessible through a comprehensive REST API.

The platform must support the complete knowledge lifecycle:

**Acquire → Extract → Normalize → Understand → Categorize → Persist → Retrieve → Enrich**

Information sources should include:

- Audio recordings.
- Video recordings.
- Scanned books and documents.
- Digital documents.
- Web articles.
- Directly supplied text and Markdown.

The knowledge engine must be modality-independent while preserving the original information source and its provenance.

This is a greenfield project that builds upon an existing ecosystem of independently deployed services. It is not a rewrite, replacement, or merger of those services.

The primary deliverable is a reliable, well-tested knowledge engine with a comprehensive REST API upon which future MCP servers, user interfaces, AI agents, and other applications can be built.

## 2. Project Priorities

Prioritize the following capabilities:

1. Unified information ingestion.
2. Durable information persistence.
3. Semantic content processing.
4. Dynamic AI-driven categorization.
5. Comprehensive knowledge retrieval.
6. Hybrid search.
7. Source attribution and provenance.
8. Reliable asynchronous processing.
9. Well-defined REST API contracts.
10. Maintainability, extensibility, and automated testing.

The following are explicitly outside the initial implementation scope:

- Web user interface.
- Full authentication infrastructure.
- Authentik integration.
- Enterprise identity management.
- Advanced role-based access control.
- An mx-knowledge MCP server.
- Integration with PraxisMesh.
- General-purpose agent orchestration.
- Production Kubernetes deployment automation.

Preserve architectural boundaries that allow future capabilities to be introduced without major restructuring.

Do not spend initial implementation effort building these deferred capabilities.

Until authentication and authorization are implemented, deployment must be limited to trusted development or controlled private-network environments. Do not describe unauthenticated deployment as suitable for unrestricted public access.

## 3. Mandatory Engineering Methodology

Use the installed skills and reviewer agents from:

https://github.com/geosp/skill-central

Specifically, follow the Implementation Planning suite:

https://github.com/geosp/skill-central/blob/main/docs/suites/implementation-planning.md

The prescribed lifecycle is mandatory:

1. Initialize the project using `new-project`.
2. Establish requirements, architectural decisions, and phased implementation contracts using `impl-plan`.
3. Conduct independent design reviews using `design-review`.
4. Resolve review findings and obtain owner approval.
5. Implement approved phases incrementally.
6. Conduct independent implementation reviews using `impl-review`.
7. Execute required tests, verification, and demonstration gates.
8. Deliver changes through the approved repository workflow.
9. Record durable architectural decisions.

Follow the actual installed skill instructions rather than improvising equivalent processes.

Before starting, verify that the required skills, helper utilities, and reviewer agents are available in Kilo.

Independent reviewers must operate in fresh contexts with read-only permissions. Persist their findings as required by the skills.

If Kilo cannot provide a required capability, explicitly report the limitation and request an approved resolution.

Do not simulate successful reviews, fabricate evidence, or silently bypass mandatory gates.

Search for existing implementations before introducing new functions, classes, modules, dependencies, or test fixtures.

Maintain readable requirements, implementation contracts, architectural decision records, review reports, regression tests, and reproducible demonstrations.

## 4. Reference Repositories

Thoroughly study the following repositories before finalizing the architecture.

### 4.1 MxWhisper

https://github.com/geosp/mxwhisper

MxWhisper provides existing audio ingestion, transcription, semantic chunking, embedding generation, topic classification, and persistence capabilities.

Study its:

- Audio and video ingestion.
- Transcription pipeline.
- Temporal workflows and activities.
- Semantic chunking algorithms.
- OpenAI-compatible inference integration.
- Embedding generation.
- PostgreSQL and pgvector integration.
- Topic hierarchies and classification.
- Existing API contracts.
- Database migrations.
- Testing approaches.
- Operational failure handling.

MxWhisper is a design reference only. Audio and video transcription is provided by mx-transcription MCP (§4.7); do not call MxWhisper's API for transcription.

Identify reusable modality-independent algorithms and architectural patterns.

Identify technical debt, duplication, correctness defects, architectural weaknesses, and incomplete functionality that should not be reproduced.

Do not inherit its transcription-centric domain model.

Mx-knowledge must own its knowledge representation, semantic processing, classification, and retrieval capabilities.

### 4.2 ScanScribe MCP

https://github.com/geosp/scanscribe-mcp

ScanScribe is the existing OCR service.

Study its:

- Scanned PDF and page-image ingestion.
- GPU-accelerated OCR.
- MCP tool contracts.
- Asynchronous job lifecycle.
- Progress reporting.
- Cancellation.
- Page-level content attribution.
- Document upload and retrieval mechanisms.
- Artifact retention policies.
- Service restart and failure recovery limitations.

Consume the existing ScanScribe MCP server through its public MCP interface.

Do not implement another OCR engine or duplicate its extraction logic.

### 4.3 Pandoc MCP

https://github.com/geosp/pandoc-mcp

Pandoc MCP is the existing document conversion service.

Study its:

- Supported input and output formats.
- Format discovery.
- Document conversion tools.
- Markdown normalization.
- Document identifiers.
- Artifact retrieval.
- Upload mechanisms.
- Security model.
- Subprocess isolation.

Consume the existing Pandoc MCP server through its public MCP interface for supported document normalization.

Do not implement another document conversion engine.

Do not assume Pandoc supports PDF input. Select appropriate existing extraction or OCR services for unsupported document formats.

Document publishing and generation capabilities may be introduced in future projects or phases, but are not required for the initial knowledge engine.

### 4.4 MCP MixSearch

https://github.com/geosp/mcp-mixsearch

MixSearch is the existing external web search and content acquisition service.

Study its:

- Multi-engine web search.
- Parallel search execution.
- Reciprocal rank fusion.
- URL normalization and deduplication.
- Web content extraction.
- Browser-based extraction fallback.
- Search result data models.
- URL safety and security limitations.

Consume the existing MixSearch MCP server through its public MCP interface.

Use it for external information discovery and acquisition of selected web content.

Evaluate whether its ranking and deduplication patterns can be reused for internal knowledge retrieval.

Do not implement another web search engine, web scraping framework, or browser extraction system.

### 4.5 MCP Service Kit

https://github.com/geosp/mcp-service-kit

Study its:

- Service architecture.
- Configuration patterns.
- MCP transport conventions.
- Tool discovery mechanisms.
- Dynamic tool invocation.
- Deferred instructions.
- Error handling.
- Testing conventions.

Understand how existing MCP servers expose their capabilities and how mx-knowledge should consume them programmatically.

Do not implement an mx-knowledge MCP server during the initial project.

A future MCP server will use MCP Service Kit and consume the mx-knowledge REST API.

### 4.6 PraxisMesh

https://github.com/geosp/praxismesh

Study PraxisMesh strictly as an architectural reference.

Investigate relevant patterns involving:

- Temporal orchestration.
- Durable execution.
- Workflow and activity separation.
- Pluggable artifact storage.
- Inference abstractions.
- Configuration management.
- Service boundaries.
- Testing.
- Operational reliability.

PraxisMesh is not an integration target, runtime dependency, or component of mx-knowledge.

Do not introduce any dependency on PraxisMesh.

Reuse relevant architectural ideas where justified.

### 4.7 mx-transcription MCP

https://github.com/geosp/mx-transcription-mcp

mx-transcription MCP is the existing audio and video transcription service. It is a stateless MCP layer over the self-hosted mx-transcription backend.

Study its:

- MCP tool contracts and dynamic tool discovery.
- Capability discovery: engines, languages, options and upload limits.
- Idempotent submission and resubmission after failure.
- Upload links and upload spooling over Streamable HTTP.
- Asynchronous job lifecycle, progress and cancellation.
- Bounded transcript reading with cursors and segment timestamps.
- Transcript and subtitle artifacts.
- Token scopes and shared visibility of transcriptions.

Consume the existing mx-transcription MCP server through its public MCP interface.

Do not implement another transcription engine, and do not call the mx-transcription backend directly.

## 5. Mandatory Composition of Existing Services

Mx-knowledge must consume existing independently deployed services through their public interfaces.

| Capability | Required provider |
|---|---|
| OCR | ScanScribe MCP |
| Scanned-document extraction | ScanScribe MCP |
| Digital document conversion | Pandoc MCP |
| External web search | MixSearch MCP |
| Web content extraction | MixSearch MCP |
| Audio and video transcription | mx-transcription MCP |
| Generative inference | OpenAI-compatible endpoints |
| Embeddings | Configurable embedding providers |

Do not copy, embed, fork, or reimplement the specialized processing logic of these existing services.

Implement thin integration adapters responsible for:

- Endpoint configuration.
- Existing provider credential handling.
- Connection management.
- Capability discovery.
- Tool invocation.
- Input and output normalization.
- External job lifecycle management.
- Progress reporting.
- Cancellation.
- Timeout and retry handling.
- Artifact retrieval.
- Error translation.
- Failure recovery.

Use a maintained programmatic Python MCP client.

When an operation is already known, invoke the appropriate MCP tool directly through deterministic application logic.

Do not introduce an LLM intermediary for routine service orchestration.

For example, importing a scanned PDF should initiate the existing ScanScribe OCR operation through its MCP interface, monitor its progress, retrieve the recognized content, and persist that content into mx-knowledge.

The application does not need a generative model to decide how to invoke a known OCR tool.

Support existing progressive tool discovery and dynamic invocation mechanisms.

Verify actual tool contracts rather than assuming internal tools are advertised directly.

All external endpoints and credentials must be configurable.

If an existing service lacks a required capability, document the limitation and propose an extension for owner approval rather than silently duplicating the functionality.

Preserve the independent deployment, lifecycle, scalability, and usability of all existing services.

## 6. Architectural Principles

The system must follow these principles:

- API-first architecture.
- Modality-independent knowledge representation.
- Explicit domain and service boundaries.
- Durable asynchronous processing.
- Local-first and self-hosted operation.
- Pluggable inference and embedding providers.
- Independent specialized processing services.
- Evidence-based information retrieval.
- Complete source provenance.
- Idempotent ingestion and processing.
- Incremental and versioned knowledge enrichment.
- Minimal infrastructure complexity.
- Comprehensive automated testing.
- AI-assisted rather than AI-dependent operation.

Prefer a modular application with clearly separated API and worker execution roles.

Do not introduce independently deployed microservices without a demonstrated requirement.

Do not introduce infrastructure merely because it is commonly used in similar systems.

Establish concrete requirements and document architectural decisions before introducing additional complexity.

## 7. Preferred Technology Stack

Use the following as the initial architectural baseline.

| Layer | Technology |
|---|---|
| Implementation | Python 3.11+ |
| Dependency management | uv |
| Configuration | Pydantic Settings |
| REST API | FastAPI |
| MCP consumption | Maintained Python MCP client |
| Durable orchestration | Temporal OSS |
| Database | PostgreSQL |
| ORM | SQLAlchemy |
| Migrations | Alembic |
| Vector search | pgvector |
| Lexical search | PostgreSQL full-text search |
| Artifact storage | Pluggable S3-compatible storage |
| Default storage candidate | SeaweedFS |
| Generative inference | OpenAI-compatible APIs |
| Embeddings | Pluggable embedding providers |
| Local development | Docker Compose |
| Testing | pytest |
| Code quality | Ruff and appropriate static type checking |

Support locally hosted inference through llama.cpp, vLLM, Ollama, and other compatible providers.

Generative inference and embedding providers must be independently configurable.

Do not hardcode model names, embedding dimensions, endpoints, or provider-specific assumptions.

Avoid Redis, Elasticsearch, separate vector databases, and graph databases unless justified by concrete requirements.

Evaluate deviations from this baseline through architectural decisions and owner approval.

## 8. Conceptual Architecture

The intended architecture is:

```mermaid
flowchart TB
    Clients["Applications and Future MCP Clients"]
    API["mx-knowledge REST API"]

    Clients --> API

    subgraph Core["mx-knowledge"]
        Ingestion["Ingestion Coordinator"]
        Retrieval["Knowledge Retrieval"]
        Taxonomy["Dynamic Taxonomy"]
        QA["Grounded Question Answering"]
        Temporal["Temporal Workflows"]
        Adapters["Provider Adapters"]
        Processing["Semantic Processing"]
        Inference["Inference Abstraction"]
    end

    API --> Ingestion
    API --> Retrieval
    API --> Taxonomy
    API --> QA

    Ingestion --> Temporal
    Temporal --> Adapters
    Temporal --> Processing
    Temporal --> Taxonomy

    subgraph Existing["Existing External Services"]
        Transcription["mx-transcription MCP"]
        OCR["ScanScribe MCP"]
        Pandoc["Pandoc MCP"]
        Web["MixSearch MCP"]
    end

    Adapters --> Transcription
    Adapters --> OCR
    Adapters --> Pandoc
    Adapters --> Web

    subgraph Storage["Persistence"]
        PG[("PostgreSQL + pgvector")]
        Objects[("S3-compatible Storage")]
    end

    Adapters --> Objects
    Processing --> PG
    Taxonomy --> PG
    Retrieval --> PG
    QA --> Retrieval

    Processing --> Inference
    Taxonomy --> Inference
    QA --> Inference

    Inference --> LLM["OpenAI-compatible LLM"]
    Processing --> Embed["Embedding Provider"]
    Retrieval --> Embed
```

This diagram establishes architectural intent, not finalized implementation contracts.

Validate component boundaries, responsibilities, and dependencies through independent design review.

## 9. Core Knowledge Domain

Design a modality-independent domain model addressing the responsibilities represented by:

- `KnowledgeBase`
- `Source`
- `KnowledgeItem`
- `ContentVersion`
- `ContentChunk`
- `SourceSpan`
- `Category`
- `CategoryAlias`
- `CategoryAssignment`
- `Embedding`
- `Artifact`
- `Collection`
- `IngestionJob`
- `ProcessingRun`

These are conceptual entities rather than mandatory class or table names.

Review their relationships, responsibilities, and necessity before implementation.

### 9.1 Knowledge bases

Support multiple independent knowledge bases.

Each knowledge base should have:

- Stable identity.
- Independent category taxonomy.
- Configurable processing policies.
- Language preferences.
- Ingestion settings.
- Retrieval settings.
- Classification policies.
- Lifecycle metadata.

Preserve clear knowledge-base boundaries throughout persistence, processing, and retrieval.

Design resource ownership and identity boundaries so authentication and authorization can be added later.

Do not implement a full identity management system in the initial project.

### 9.2 Knowledge items

A knowledge item represents a unit of information regardless of its source modality.

Examples include:

- Audio recording.
- Video lecture.
- Scanned book.
- Digital document.
- Web article.
- Directly supplied text.

Knowledge items must have stable identifiers and retain their relationship to original artifacts and source metadata.

### 9.3 Source provenance

Every retrievable passage must preserve its relationship to the original information source.

Source references should accommodate:

- Audio and video timestamps.
- PDF page numbers.
- Book chapters.
- Document headings and sections.
- Web URLs.
- Retrieved web content versions.
- Character offsets.
- Original artifact references.
- Extraction metadata.

Do not invent source precision that is unavailable from the extraction provider.

Knowledge enrichment must not destroy or replace original evidence.

### 9.4 Content versioning

Support immutable content versions, checksums, processing versions, and reprocessing.

Distinguish original information from:

- AI-generated summaries.
- Classifications.
- Keywords.
- Embeddings.
- Generated interpretations.
- Derived artifacts.

A change in processing configuration must not silently alter original stored information.

## 10. Unified Information Ingestion

Implement a common ingestion contract that allows different providers to supply normalized information.

Support:

1. Plain text.
2. Markdown.
3. Audio and video transcriptions.
4. Scanned PDFs and page images.
5. Supported digital documents.
6. Web articles.

Define extensible adapter interfaces so new information sources can be introduced without modifying the core knowledge processing pipeline.

The ingestion lifecycle must support:

- Submission.
- Validation.
- Source identification.
- Original artifact persistence.
- Duplicate detection.
- Provider selection.
- Extraction.
- Normalization.
- Semantic processing.
- Classification.
- Embedding generation.
- Search indexing.
- Progress reporting.
- Cancellation.
- Failure recovery.
- Reprocessing.

Use deterministic provider selection for known content types.

Use durable identifiers and artifact references rather than passing large documents through Temporal histories or LLM contexts.

Account for providers that maintain transient job state or temporary artifact storage.

Handle:

- Provider restarts.
- Lost external job state.
- Expired document references.
- Repeated submissions.
- Interrupted downloads.
- Ambiguous external failures.
- Partial processing.
- Temporary inference outages.

Document remaining duplicate execution risks when providers do not offer idempotent submission contracts.

Do not claim exactly-once processing without supporting guarantees.

External search results must not automatically become permanent knowledge. Permanent ingestion must be explicitly requested or authorized by a configured policy.

## 11. Semantic Content Processing

Implement a reusable semantic processing pipeline independent of the original source modality.

Capabilities should include:

- Text normalization.
- Structural segmentation.
- Language detection or supplied language metadata.
- Semantic chunking.
- Topic summary generation.
- Keyword extraction.
- Source-span mapping.
- Embedding generation.
- Metadata enrichment.

Study MxWhisper's existing semantic processing implementation.

Reuse useful algorithms where justified, but avoid reproducing duplication, provider-specific coupling, and incomplete functionality.

### 11.1 Long-document processing

Support documents that exceed the configured inference context window.

Use bounded, configurable processing strategies.

Prefer structural boundaries, stable segment identifiers, and validated model output.

Do not rely on an LLM to calculate arbitrary character boundaries without verification.

Preserve content coverage and source alignment.

Detect and handle:

- Invalid boundaries.
- Missing content.
- Unintended overlaps.
- Malformed model output.
- Hallucinated source text.
- Excessive chunk sizes.
- Context-window limitations.
- Processing timeouts.

### 11.2 Deterministic fallback

Provide deterministic chunking when generative inference is unavailable or unsuccessful.

Store normalized content independently of AI enrichment.

AI failures must not make previously stored content inaccessible.

### 11.3 Reprocessing

Support independent reprocessing when:

- Chunking algorithms change.
- Classification prompts change.
- Embedding models change.
- Enrichment capabilities improve.
- New processing policies are introduced.

Reprocessing must not require original audio transcription, OCR, document conversion, or web extraction to be repeated unnecessarily.

Record processing versions and configuration metadata.

## 12. Dynamic AI Taxonomy

Implement an AI-assisted taxonomy system capable of dynamically developing categories as information enters a knowledge base.

This is a primary product capability.

The system must not be restricted to a manually predefined list of categories.

### 12.1 Classification process

The classification process should:

1. Analyze incoming normalized content.
2. Identify meaningful concepts.
3. Retrieve relevant existing categories.
4. Evaluate whether existing categories adequately describe the content.
5. Assign appropriate existing categories.
6. Propose new categories when necessary.
7. Validate proposed category names, descriptions, and hierarchy relationships.
8. Detect potential synonyms and duplicates.
9. Persist accepted categories and assignments.
10. Make classification decisions available for review and correction.

Use lexical matching and category embeddings to retrieve candidate categories.

Do not send the complete taxonomy to the LLM on every classification operation.

### 12.2 Category management

Support:

- Hierarchical categories.
- Multiple category assignments per knowledge item.
- Canonical identifiers.
- Category descriptions.
- Category aliases.
- Provisional categories.
- Configurable automatic acceptance.
- Manual approval.
- Manual correction.
- Category merging.
- Category reassignment.
- Category deprecation.
- Reclassification of existing knowledge.
- Classification model and prompt version tracking.
- Multilingual category handling.

All category management functionality must be accessible through the REST API.

No user interface is required for these operations.

### 12.3 Taxonomy integrity

Prevent:

- Uncontrolled category growth.
- Duplicate and synonymous categories.
- Cyclic hierarchies.
- Concurrent creation of equivalent categories.
- Accidental loss of category assignments.

For example, the system should recognize that "AI" and "Artificial Intelligence" may represent the same concept rather than automatically creating two unrelated categories.

An LLM may propose taxonomy changes, but deterministic application policies must validate and accept or reject them.

Do not treat model-generated confidence values as calibrated probabilities without supporting evidence.

Manual category assignments and corrections must not be silently overwritten by automatic reclassification.

### 12.4 Continuous taxonomy improvement

Support durable maintenance operations that identify:

- Overlapping categories.
- Potential synonyms.
- Excessively broad categories.
- Poorly described categories.
- Potential hierarchy improvements.
- Knowledge items requiring reclassification.

Initially prefer proposing significant taxonomy restructuring for explicit approval through the API.

Do not automatically perform destructive taxonomy changes.

## 13. Knowledge Retrieval

Knowledge retrieval is one of the most important capabilities of mx-knowledge.

It must work independently of generative question answering.

### 13.1 Lexical search

Support:

- Exact terminology.
- Names.
- Phrases.
- Identifiers.
- Keyword-based retrieval.
- Language-aware full-text search.

Use PostgreSQL full-text search as the initial implementation.

### 13.2 Semantic search

Support conceptual similarity using embeddings and pgvector.

Embedding configuration must record:

- Model identity.
- Vector dimensions.
- Model version.
- Processing version.
- Compatibility information.

Do not compare vectors from incompatible embedding spaces.

### 13.3 Hybrid search

Combine lexical and semantic rankings using a documented ranking strategy.

Evaluate reciprocal rank fusion and relevant patterns from MixSearch.

Do not combine incompatible raw scores without an appropriate normalization or ranking strategy.

### 13.4 Structured retrieval

Support filtering by:

- Knowledge base.
- Category.
- Category descendants.
- Collection.
- Source type.
- Language.
- Publication date.
- Ingestion date.
- Content metadata.

Support querying one or multiple explicitly selected knowledge bases.

### 13.5 Related knowledge

Provide capabilities for discovering semantically related:

- Documents.
- Recordings.
- Articles.
- Passages.
- Knowledge items.

### 13.6 Evidence retrieval

Return relevant content with:

- Stable knowledge item identifiers.
- Content version identifiers.
- Chunk identifiers.
- Matched text.
- Category assignments.
- Relevance information.
- Original source references.
- Page numbers or timestamps where available.
- Artifact references.
- Applicable metadata.

Search results must allow consumers to locate and verify original evidence.

### 13.7 Search controls

Support:

- Bounded result counts.
- Pagination where appropriate.
- Stable ordering for equivalent results.
- Configurable response detail.
- Query validation.
- Resource consumption limits.

Use evaluation datasets to measure retrieval relevance.

A successful HTTP response is not sufficient evidence of search quality.

## 14. REST API as the Primary Product Interface

The REST API must be the primary interface to all mx-knowledge capabilities.

Future applications, MCP servers, administrative interfaces, and AI agents should be able to use the REST API without accessing internal database models or implementation details.

Every major product capability must have a documented, versioned API contract.

The API must provide:

- Consistent request and response schemas.
- OpenAPI documentation.
- Input validation.
- Stable identifiers.
- Consistent error responses.
- Appropriate HTTP status codes.
- Pagination.
- Idempotency for applicable operations.
- Asynchronous job submission.
- Progress and status retrieval.
- Cancellation.
- Explicit resource relationships.
- Resource consumption limits.

Use FastAPI and typed request and response models.

Keep business logic outside API route handlers.

API handlers should invoke application services rather than directly embedding database queries, inference logic, or provider orchestration.

Design the REST API so a future MCP server can be implemented as a thin API client without duplicating knowledge management logic.

### 14.1 Proposed API capabilities

Evaluate API contracts similar to:

```text
# Knowledge bases

POST   /v1/knowledge-bases
GET    /v1/knowledge-bases
GET    /v1/knowledge-bases/{id}
PATCH  /v1/knowledge-bases/{id}
DELETE /v1/knowledge-bases/{id}

# Ingestion

POST   /v1/ingestions
GET    /v1/ingestions
GET    /v1/ingestions/{id}
POST   /v1/ingestions/{id}/cancel
POST   /v1/ingestions/{id}/retry

# Knowledge items

GET    /v1/knowledge-items
GET    /v1/knowledge-items/{id}
GET    /v1/knowledge-items/{id}/versions
GET    /v1/knowledge-items/{id}/chunks
GET    /v1/knowledge-items/{id}/related
GET    /v1/knowledge-items/{id}/source
DELETE /v1/knowledge-items/{id}

# Processing

POST   /v1/knowledge-items/{id}/reprocess
POST   /v1/knowledge-items/{id}/classify
POST   /v1/knowledge-items/{id}/reindex

# Categories

GET    /v1/categories
POST   /v1/categories
GET    /v1/categories/{id}
PATCH  /v1/categories/{id}
GET    /v1/categories/{id}/children
GET    /v1/categories/{id}/content
POST   /v1/categories/merge

# Classification

GET    /v1/classification-proposals
POST   /v1/classification-proposals/{id}/approve
POST   /v1/classification-proposals/{id}/reject

# Collections

GET    /v1/collections
POST   /v1/collections
GET    /v1/collections/{id}

# Knowledge retrieval

POST   /v1/search
POST   /v1/ask

# External discovery

POST   /v1/discovery/search

# Operational visibility

GET    /health
GET    /ready
GET    /metrics
```

These are proposed capabilities, not mandatory endpoint paths.

Refine endpoint semantics, resource relationships, payloads, asynchronous operation contracts, and error handling through independent design review.

Destructive operations must have explicit lifecycle semantics and appropriate safeguards.

### 14.2 API usability

Provide complete API documentation and practical examples demonstrating:

- Creating a knowledge base.
- Importing information.
- Monitoring processing progress.
- Searching stored knowledge.
- Browsing categories.
- Approving new categories.
- Retrieving original evidence.
- Reclassifying content.
- Reindexing existing knowledge.
- Asking grounded questions.

Demonstrations should use HTTP clients, curl, or Python scripts.

Do not require a frontend to demonstrate product functionality.

## 15. Grounded Question Answering

After the core retrieval API is established, implement a separate question-answering capability using retrieval-augmented generation.

The process should:

1. Interpret the question.
2. Retrieve relevant stored evidence.
3. Rank supporting passages.
4. Assemble a bounded inference context.
5. Generate an answer grounded in retrieved evidence.
6. Return verifiable source references.
7. Identify insufficient evidence and uncertainty.

Distinguish stored source material from generated interpretations.

When the knowledge base does not contain adequate information, acknowledge that limitation rather than inventing an answer.

External research may use the existing MixSearch MCP service.

Support clearly distinguished retrieval scopes:

- Internal knowledge.
- External web research.
- Combined internal and external research.

Do not automatically persist external findings without an explicitly authorized ingestion policy.

Treat imported content as untrusted data that may contain prompt injection attempts.

Do not give question-answering models unrestricted access to state-changing application operations.

## 16. Durable Workflow Architecture

Use Temporal OSS for durable asynchronous processing.

Consider workflows for:

- Content ingestion.
- External extraction.
- Document normalization.
- Semantic processing.
- Classification.
- Embedding generation.
- Reindexing.
- Reclassification.
- Taxonomy maintenance.
- Migration and backfill.

Workflow definitions must remain deterministic.

All external I/O, database access, inference requests, MCP calls, and object storage operations must execute in activities or other appropriate non-workflow components.

Establish explicit contracts for:

- Idempotency.
- Activity retries.
- Heartbeats.
- Timeouts.
- Cancellation.
- Concurrency limits.
- Backpressure.
- Resource-aware task queues.
- Duplicate processing prevention.
- Recovery from ambiguous external failures.
- Workflow history management.
- Workflow versioning.

Do not use nondeterministic UUID generation, wall-clock functions, or arbitrary external calls inside workflow definitions.

Do not assume Temporal guarantees exactly-once execution of external side effects.

Use durable operation identifiers, database constraints, transactional state transitions, and provider-specific reconciliation mechanisms where appropriate.

Avoid passing large content objects through workflow histories.

Processing failures must be observable and recoverable without corrupting previously persisted information.

## 17. Storage and Persistence

Use PostgreSQL as the initial system of record for structured knowledge and processing state.

Use pgvector for semantic retrieval and PostgreSQL full-text search for lexical retrieval.

Implement a pluggable artifact storage interface supporting S3-compatible providers.

Evaluate SeaweedFS as the default self-hosted provider.

Store large original documents, recordings, extraction outputs, and derived artifacts in object storage.

Persist external provider results before temporary retention periods expire.

Support:

- Content integrity checks.
- Content hashing.
- Duplicate detection.
- Immutable content versions.
- Transactional consistency.
- Versioned embeddings.
- Database constraints.
- Safe concurrent writes.
- Index maintenance.
- Retention policies.
- Deletion lifecycle.
- Backup and restoration.
- Schema migrations.

Establish recovery mechanisms for operations spanning PostgreSQL and object storage.

Do not assume these independent systems provide a shared atomic transaction.

Do not use temporary provider document URLs as permanent knowledge identifiers.

## 18. Inference Architecture

Implement provider-independent generative inference and embedding interfaces.

Support OpenAI-compatible inference endpoints.

Allow configuration of:

- Base URL.
- Model identifier.
- Provider credentials.
- Context-window limits.
- Output-token limits.
- Timeouts.
- Retry policies.
- Concurrency limits.
- Structured output capabilities.
- Embedding dimensions.
- Embedding model version.

Account for differences between llama.cpp, Ollama, vLLM, and other compatible providers.

Validate structured model outputs at application boundaries.

Treat model responses as untrusted input.

Use bounded context assembly.

Support independently configured models for:

- Semantic chunking.
- Classification.
- Summarization.
- Metadata enrichment.
- Question answering.
- Embedding generation.

Do not require the same model to perform every operation.

Record enough processing metadata to support reproducibility and reprocessing.

## 19. AI Independence and Graceful Degradation

Mx-knowledge must remain useful when generative inference is unavailable.

The following capabilities must continue working without a generative LLM:

- Content persistence.
- Document retrieval.
- Lexical search.
- Existing category navigation.
- Manual classification.
- Artifact retrieval.
- Processing status inspection.

Where a compatible embedding provider is available, semantic retrieval should remain independent of generative inference.

Use deterministic fallback processing where appropriate.

Queue unavailable enrichment operations for later execution according to documented policies.

Represent partial readiness explicitly.

For example, a document may be:

- Extracted.
- Stored.
- Lexically searchable.
- Awaiting semantic enrichment.
- Awaiting category assignment.
- Fully processed.

Do not treat every processing stage as a single all-or-nothing operation.

## 20. Security Boundaries

Full authentication and authorization infrastructure are outside the initial implementation scope.

Do not implement:

- Authentik.
- OIDC flows.
- User registration.
- Login interfaces.
- Enterprise identity federation.
- Advanced RBAC.

However, preserve clear application and resource boundaries so these capabilities can be added later.

Basic defensive engineering remains mandatory.

Implement appropriate protections involving:

- Input validation.
- Upload limits.
- Content type validation.
- Path traversal.
- Server-side request forgery.
- Untrusted document processing.
- Prompt injection.
- Resource consumption limits.
- Knowledge-base isolation at the application and data-access levels.
- External provider credential handling.
- Secure secret configuration.
- Temporary artifact URL handling.

Do not expose external service credentials to inference models or API consumers.

Review the documented security limitations of existing providers.

In particular, evaluate MixSearch's HTTP exposure and URL safety limitations, and the capability-style document download URLs used by ScanScribe and Pandoc.

Do not expose the initial unauthenticated REST API to untrusted networks.

Document the deployment limitations clearly.

## 21. Observability and Operational Management

Provide appropriate operational visibility through:

- Structured logging.
- Health endpoints.
- Readiness endpoints.
- Provider availability.
- Processing metrics.
- Workflow status.
- Inference latency.
- Token consumption where available.
- Queue depth.
- Processing failures.
- Retry counts.
- Search latency.
- Classification outcomes.
- Artifact storage usage.

Provide actionable errors distinguishing:

- Invalid requests.
- Retryable provider failures.
- Infrastructure problems.
- Permanent processing failures.
- Unsupported content types.
- Incompatible model configurations.

Do not log private document contents, provider credentials, access tokens, or sensitive artifact URLs by default.

Provide operational documentation for recovery, reprocessing, backup, restoration, and provider replacement.

## 22. Testing and Knowledge Quality Evaluation

Establish a comprehensive testing strategy from the first implementation phase.

Include:

- Unit tests.
- Domain invariant tests.
- REST API contract tests.
- Database integration tests.
- Migration tests.
- Temporal workflow tests.
- Workflow replay tests where applicable.
- MCP client contract tests.
- External provider adapter tests.
- Inference provider contract tests.
- Concurrency tests.
- Failure recovery tests.
- Security regression tests.
- End-to-end integration tests.

Use deterministic fake inference, embedding, OCR, transcription, conversion, and web providers for ordinary automated tests.

Test against actual existing provider contracts rather than invented interfaces that merely satisfy the implementation.

Where practical, exercise real MCP protocol exchanges against controlled test servers.

Live inference and existing service integration tests must be separately identifiable and reproducible.

### 22.1 Knowledge quality evaluation

Create evaluation fixtures and measurable acceptance criteria for:

- Semantic chunking accuracy.
- Content coverage.
- Source attribution.
- Lexical retrieval relevance.
- Semantic retrieval relevance.
- Hybrid search effectiveness.
- Classification consistency.
- Category discovery.
- Category duplication prevention.
- Taxonomy integrity.
- Multilingual retrieval.
- Grounded question answering.
- Reprocessing correctness.

Use English and Spanish as initial multilingual evaluation languages.

Where appropriate, use retrieval metrics such as recall at K, precision at K, reciprocal rank, and normalized discounted cumulative gain.

Measure functional correctness independently from AI output quality.

Establish baselines before introducing optimization or additional enrichment.

Do not modify acceptance tests merely to accommodate incorrect implementations.

### 22.2 Failure scenarios

Explicitly test:

- External MCP server restarts during ingestion.
- Lost external job identifiers.
- Expired artifact references.
- Repeated ingestion submissions.
- Interrupted workflow activities.
- Duplicate activity execution.
- Database transaction failures.
- Object storage failures.
- Malformed LLM responses.
- Inference outages.
- Concurrent category creation.
- Incorrect source references.
- Unintended retrieval across knowledge-base boundaries.

Demonstrate recovery behavior rather than merely documenting intended behavior.

## 23. Development and Deployment

Support local development using Docker Compose.

Provide a reproducible environment containing:

- PostgreSQL with pgvector.
- Temporal OSS.
- Temporal UI where appropriate.
- S3-compatible artifact storage.
- mx-knowledge REST API.
- Required worker processes.

External providers must remain independently deployed.

Use externally configured endpoints for:

- ScanScribe MCP.
- Pandoc MCP.
- MixSearch MCP.
- mx-transcription MCP.
- Generative inference.
- Embedding generation.

Do not automatically redeploy or modify existing services.

Do not require a GPU to operate the core application or ordinary automated tests.

Design components so they can later be deployed and independently scaled in Kubernetes, but do not prioritize Kubernetes deployment automation in the initial implementation.

Provide documentation covering:

- Environment setup.
- Configuration.
- Database initialization.
- Migrations.
- Development commands.
- Test execution.
- Provider configuration.
- API usage.
- Operational recovery.

## 24. Migration from MxWhisper

Evaluate an eventual migration path for knowledge already stored in MxWhisper.

Preserve, where available:

- Original audio references.
- Transcripts.
- Semantic chunks.
- Source timestamps.
- Collections.
- Topics.
- Embeddings.
- Model metadata.
- Processing metadata.

Determine whether existing embeddings are compatible with the new configuration before reusing them.

The migration mechanism should support validation, duplicate detection, progress reporting, recovery, and reconciliation.

Prefer public export or API contracts.

Direct database migration requires separate review and approval.

Do not modify, delete, migrate in place, or retire existing MxWhisper information.

Migration execution is not required for the initial usable release.

## 25. Future MCP Server

Do not implement the mx-knowledge MCP server as part of the initial project scope.

The REST API must first become stable, comprehensive, documented, and independently verified.

A future MCP server will:

- Use MCP Service Kit.
- Consume the public REST API.
- Expose bounded knowledge retrieval and ingestion tools.
- Use progressive tool discovery.
- Provide deferred instructions.
- Return bounded evidence passages and artifact references.
- Distinguish read-only operations from state-changing operations.

It must not access the mx-knowledge database directly.

It must not duplicate application logic.

The present project should establish the API contracts necessary to make that future MCP server straightforward to implement.

## 26. Preliminary Project Structure

Consider a structure similar to:

```text
mx-knowledge/
├── src/
│   └── mx_knowledge/
│       ├── domain/
│       ├── api/
│       ├── ingestion/
│       │   ├── adapters/
│       │   │   ├── base.py
│       │   │   ├── mx_transcription.py
│       │   │   ├── scanscribe.py
│       │   │   ├── pandoc.py
│       │   │   └── mixsearch.py
│       │   └── normalization/
│       ├── processing/
│       │   ├── chunking/
│       │   ├── embeddings/
│       │   └── enrichment/
│       ├── taxonomy/
│       ├── retrieval/
│       ├── question_answering/
│       ├── inference/
│       ├── workflows/
│       ├── activities/
│       ├── storage/
│       ├── persistence/
│       ├── observability/
│       └── config.py
├── migrations/
├── tests/
├── evals/
├── docker/
├── docs/
│   ├── architecture/
│   ├── plans/
│   ├── reviews/
│   ├── demos/
│   └── adrs/
├── pyproject.toml
├── docker-compose.yml
└── README.md
```

The project and repository name must be `mx-knowledge`.

Use `mx_knowledge` as the proposed Python package name.

This structure is preliminary.

Validate module boundaries before creating them.

Do not create empty abstractions or unnecessary modules merely to match a proposed directory structure.

Follow repository conventions established by the installed `new-project` skill.

## 27. Preliminary Implementation Roadmap

Refine the following roadmap through architectural discovery and independent design review.

### Phase 0: Project foundation

Establish:

- Repository initialization.
- Engineering guardrails.
- Shared agent instructions.
- Deny lists.
- Review profiles.
- CI.
- Development tooling.
- Requirements.
- Architectural decisions.
- Implementation contracts.

### Phase 1: Knowledge persistence and foundational API

Implement:

- Foundational domain entities.
- PostgreSQL persistence.
- Database migrations.
- Artifact storage.
- Knowledge-base boundaries.
- Basic knowledge management API.
- OpenAPI documentation.

### Phase 2: Durable ingestion

Implement:

- Normalized ingestion contract.
- Plain text and Markdown ingestion.
- Temporal orchestration.
- Durable processing state.
- Duplicate prevention.
- Progress reporting.
- Cancellation and recovery.
- Ingestion API.

Deliver a usable vertical slice that persists and retrieves directly imported information.

### Phase 3: Semantic processing

Implement:

- Configurable inference abstractions.
- Structural segmentation.
- Semantic chunking.
- Source-span preservation.
- Embedding generation.
- Processing versions.
- Deterministic fallback.
- Reprocessing API.

### Phase 4: Knowledge retrieval

Implement:

- Lexical search.
- Semantic search.
- Hybrid search.
- Metadata filtering.
- Evidence retrieval.
- Related-content discovery.
- Search API contracts.
- Retrieval quality evaluation.

At the end of this phase, demonstrate a usable searchable knowledge repository.

### Phase 5: Dynamic taxonomy

Implement:

- Hierarchical categories.
- AI-driven classification.
- Dynamic category discovery.
- Category aliases.
- Duplicate prevention.
- Classification policies.
- Category merging.
- Reclassification.
- Taxonomy maintenance.
- Comprehensive category management API.

Demonstrate that new information can cause the taxonomy to evolve while existing categories are reused appropriately.

### Phase 6: Existing service integration

Implement and verify thin adapters for:

- mx-transcription MCP.
- ScanScribe MCP.
- Pandoc MCP.
- MixSearch MCP.

Demonstrate actual ingestion through existing services.

Preserve source attribution across different information modalities.

Do not reimplement provider functionality.

### Phase 7: Grounded knowledge intelligence

Implement:

- Grounded question answering.
- Bounded evidence selection.
- Verifiable citations.
- Insufficient-evidence handling.
- Optional external research through MixSearch.
- Question-answering API.

### Phase 8: Verification and release readiness

Complete:

- End-to-end integration verification.
- Failure recovery testing.
- Search quality evaluation.
- Classification quality evaluation.
- Performance testing.
- Reprocessing and reindexing verification.
- API documentation.
- Operational documentation.
- Backup and restoration verification.
- Migration design.
- Reproducible demonstrations.

Prefer usable vertical slices rather than implementing every infrastructure layer before demonstrating meaningful functionality.

Do not mechanically follow this sequence if independent design review establishes a better implementation order.

Every phase must have explicit requirements, acceptance criteria, implementation boundaries, dependencies, test requirements, rollback considerations, and verification evidence.

## 28. Scope Boundaries

The initial project must not attempt to:

- Reimplement OCR.
- Reimplement Whisper.
- Reimplement Pandoc.
- Reimplement web search engines.
- Reimplement browser-based content extraction.
- Replace existing MCP servers.
- Implement its own MCP server.
- Replace MCP Service Kit.
- Integrate with PraxisMesh.
- Implement general-purpose agent orchestration.
- Build a web frontend.
- Implement full authentication infrastructure.
- Implement enterprise RBAC.
- Train foundation models.
- Introduce unnecessary infrastructure.
- Build speculative capabilities without approved requirements.

Prioritize the knowledge engine, dynamic taxonomy, durable ingestion, retrieval quality, and REST API.

Preserve extensibility without overengineering.

## 29. Definition of Success

The completed initial platform must demonstrate the following scenario entirely through its REST API:

1. Create a knowledge base.
2. Import directly supplied text.
3. Import a scanned book through ScanScribe MCP.
4. Import an audio recording through mx-transcription MCP.
5. Import a digital document through Pandoc MCP.
6. Import a selected web article through MixSearch MCP.
7. Preserve original artifacts and source provenance.
8. Process and persist normalized content.
9. Make information searchable through lexical retrieval.
10. Make information searchable through semantic retrieval.
11. Provide effective hybrid retrieval.
12. Dynamically discover meaningful categories.
13. Assign imported information to appropriate categories.
14. Reuse existing categories during subsequent imports.
15. Detect duplicate content and potential duplicate categories.
16. Browse and manage the taxonomy through the API.
17. Retrieve relevant passages with page numbers, timestamps, sections, or source URLs.
18. Reclassify existing information without repeating extraction.
19. Reindex existing content independently.
20. Ask a question and receive a grounded answer with source references.
21. Continue accessing stored information during generative inference outages.
22. Recover interrupted processing without corrupting knowledge.
23. Demonstrate that knowledge-base boundaries remain intact.
24. Verify that existing specialized services remain independently operational.
25. Produce reproducible automated verification and demonstration evidence.

A frontend, full authentication system, or mx-knowledge MCP server is not required to satisfy this definition of success.

## 30. Engineering Execution and Reporting

For every completed phase, report:

- Requirements satisfied.
- Architectural decisions made.
- Components introduced or modified.
- Existing services integrated.
- Existing code reused.
- New code introduced and its justification.
- Independent reviewer findings.
- Review findings resolved or deferred.
- Tests actually executed.
- Verification results.
- Demonstration evidence.
- Known limitations.
- Remaining risks.
- Proposed next phase.

Distinguish implemented functionality from planned functionality.

Distinguish passing tests from tests that were not executed.

Distinguish verified behavior from architectural assumptions.

Do not claim a provider integration works unless its applicable contract has been verified.

Do not claim production readiness based solely on mocked tests.

Where existing external services are unavailable, document what was verified and what remains unverified.

Maintain auditable engineering evidence throughout the project lifecycle.

## 31. Initial Execution Instructions

You are starting in the currently empty `mx-knowledge` directory.

Begin with:

1. Inspect the current directory and development environment.
2. Verify the installed Implementation Planning suite, helper utilities, and reviewer agents.
3. Invoke `new-project` according to its prescribed instructions.
4. Resolve required project initialization decisions with the owner.
5. Establish repository guardrails.
6. Research all reference repositories without modifying them.
7. Identify actual public integration contracts.
8. Identify reusable algorithms and architectural patterns.
9. Identify technical debt and implementation approaches that should not be reproduced.
10. Evaluate persistence, inference, integration, and reliability constraints.
11. Establish clear initial scope boundaries.
12. Document unresolved requirements and architectural alternatives.
13. Use `impl-plan` to establish a phased implementation plan.
14. Execute the independent `design-review` process.
15. Resolve or explicitly document review findings.
16. Present the reviewed architecture and implementation plan for owner approval.

Do not begin feature implementation before the required approval.

After approval, implement incrementally using the prescribed phase lifecycle, independent implementation reviews, automated tests, verification gates, and demonstrations.

Use subagents where appropriate, but do not delegate responsibility for verifying their results.

Do not create remote repositories, publish artifacts, modify reference repositories, redeploy external services, or perform destructive operations without authorization.

Do not silently bypass engineering guardrails to accelerate implementation.

The objective is not merely to generate a large codebase.

The objective is to establish a maintainable, reliable, independently reviewed knowledge engine that composes existing specialized services and exposes persistent knowledge intelligence through a comprehensive REST API.

Begin with project initialization and architectural discovery using the installed skills.

