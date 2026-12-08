# Design review round 3 · zoom out · plan · 2026-12-08
Rev: HEAD dacfaf2c123ddc15e5dc06978bb8f54b28f78324 (branch docs/store-find-imported-knowledge-plan)
Input: plan.md, all three phase files, notes.md, plus docs/main-instructions.md, docs/reference-research.md, docs/decision-log.md, .github/workflows/ci.yml, .github/scripts/ci_gate.py, pyproject.toml (read-only). ADRs: none in force. Report written verbatim from the reviewer's returned text (transcribed; save-report supports only the Claude Code transcript store).

# Zoom-Out Review · design-review round 3 · 2026-12-08-store-find-imported-knowledge

**Q1 Root cause — no finding.** The Why states correctness rests on the durable spine plus an evidence-vs-derived model; the plan builds exactly that spine first with duplicate-prevention, cancellation and recovery as explicit acceptance criteria (R5–R8), tested by failure injection — a cause fix, not a symptom fix.

**Q2 Simplicity — no Major.** The plan already shed machinery (per reviews.md R2-M2: no tombstones/sweep/fencing/idempotency-keys this slice; fusion seam, embeddings table, provider fakes all deferred with reasons). Nits N1/N2 are the only consumerless remnants.

**Q3 Placement — no finding.** Package layout matches spec §26 and AGENTS.md; the repo is greenfield, so there is no existing logic to misplace it away from. CI claims match reality (`REQUIRED_JOBS` at .github/scripts/ci_gate.py:22-31 with `tests/test_ci_gate.py` checking it, as R14 requires).

## Findings

**Major — plan.md R5/R6 + phases/02 Task 1.3: the ingestion-job row's lifecycle against the Temporal start is unspecified, and its failure paths are unowned.**
Nothing states who writes the `ingestion_job` row, in what order relative to `put` and workflow start, nor with what constraint, so two failure modes are unhandled: (a) row committed, start fails (Temporal briefly down) → job sits `queued` forever with no workflow and no recovery task; (b) concurrent duplicate POSTs — R6's "the response returns the existing job (200/202)" (plan.md:92) requires looking the job up by idempotency key, but the losing request gets Temporal's already-started error while the winner's job row may not be committed yet, and the key is only "present and indexed" (phases/02:25), not declared unique. R5's guarantee covers only "no orphan artifact row" (plan.md:86) and notes.md#d2 only the "unreferenced blob" (notes.md:13) — nothing guarantees a job row can never be orphaned or stranded. Spec §16 requires explicit idempotency/state-transition contracts (main-instructions.md:1022-1037). Fix: state the write order, make the idempotency key a UNIQUE constraint with `INSERT … ON CONFLICT` (mirroring d9), and define start-failure-after-commit behavior. Not in the round-1/2 ledger (DR2-05 fixed the policy and duplicate response but not the row lifecycle).

**Major — plan.md R7 + notes.md#d9 + phases/02 Tasks 2.2/3.2: retried chunk writes have no idempotency guarantee.**
R7's twice-run justification is only "(the content-addressed artifact write is idempotent)" (plan.md:97), and notes.md#d9's unique-key list covers `artifact`, `source`, `content_version` but no `content_chunk` constraint (notes.md:30); no task specifies whether ContentVersion+ContentChunks commit in one transaction or whether a re-run skips an existing version's chunk insert. A worker crash after commit-but-before-ack followed by a retry can therefore duplicate or fail chunk inserts — the exact MxWhisper defect this project swore not to reproduce: "chunking activity retry is not idempotent" (reference-research.md:27). notes.md:26 promises a "forced duplicate activity execution" injection, but no task's Verify names it (phases/02:36 injects only a mid-request kill, the rollback case). Fix: name a chunk uniqueness key (e.g. `(content_version_id, start_offset)`) or the version+chunks transactional boundary, and assign the duplicate-execution injection to a Verify.

**Major — no request-size / content-type limit on ingestion, despite the round-2 triage promising the fix.**
Spec §20: "Basic defensive engineering remains mandatory… - Input validation. - Upload limits. - Content type validation." (main-instructions.md:1168-1174). No requirement or task bounds the `POST /v1/ingestions` body, which the API stages entirely through `put` (notes.md:13) — an unbounded-bytes path to memory/disk exhaustion; Phase 03 1.2's "pagination, bounded result counts" (phases/03:24) bounds output only. This was logged (reviews.md DR2-25) and the round-2 triage committed to fixing the "load-bearing" nits "…request-size…" (reviews.md:47), yet the post-round-2 reconciliation table (reviews.md:103-114) contains no such fix and the plan has no size-limit task ("KB limits" in Phase 01 1.1 is the only candidate, is ambiguous, and has no verify).

## Nits

- phases/01 Tasks 4.1–4.2 vs Terms "Delete path (deferred)": `delete`/`list_objects` ship with contract suites this slice despite nothing deleting and cross-base refcounting deferred (notes.md:30) — the same consumerless abstraction D10 rejects, and the green-tested `delete` is unsafe while `sha256/<hex>` keys are shared across bases.
- phases/01 Task 1.1: an "inference placeholders" settings group with zero consumers in a slice where R11 forbids constructing an inference client.
- notes.md:26 is stale post-d2: "crash after DB-before-bytes" is no longer a reachable crash point (bytes now land before any row; phases/01 4.3 tests the inverse "row written but before present"), and the "outlives its timeout" injection has no assigned Verify.
- plan.md R6 "returns the existing job (200/202)" pins no single status code while R10 demands "correct status codes"; and idempotency-key reuse with a *different* payload has no defined semantics.

**Q5 Rollout — no finding.** plan.md:200-202 and phases/01:52 state the build order (01→02→03), the absence of backfill (greenfield), forward-only migrations with `alembic downgrade base` as the honest undo, and code revert as rollback — all asked-for elements are present.

**Risks section verdict:** the KB-isolation, divergence and scope-creep mitigations would work as written; the "durable spine" mitigation is incomplete until the two job/chunk lifecycle Majors above close its remaining gaps.

END OF ZOOM-OUT REPORT
