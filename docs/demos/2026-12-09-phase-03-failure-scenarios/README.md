# Phase 03 manual check · failure scenarios as executable checks (task 3.2)

- **Result:** pass (all three scenarios; rerun green; exit 0).
- **Machine:** x86_64 GNU/Linux, no GPU.
- **Versions:** code verified `460d18d` (+ this record); same stack as
  `2026-12-09-phase-03-api-http-e2e` (FastAPI 0.166.0, PostgreSQL 16.16,
  Temporal 1.29.1 pinned digest, SeaweedFS 4.53).
- **Who ran it:** agent, delegated by the owner in the phase-close session.

## Commands

Stack up and demo record's stack state applies; the checks are `checks.py` in
this folder, stdlib Python over HTTP, exiting non-zero on any regression:

```bash
python3 docs/demos/2026-12-09-phase-03-failure-scenarios/checks.py
```

Input: per-run knowledge bases and keys; fixed payloads per scenario. No GPU,
no inference (R11/R13 spirit: plain HTTP against the local stack).

## Observations

- **Repeated import (R6):** same-key POST -> `202` then `200`, same job id; a
  third submission with a *different* key over identical bytes still left the
  item list at `total=1` (effectively-once across keys); same key + different
  bytes -> `409` in the one error shape. PASS.
- **KB isolation (R12):** two bases, one unique term each; searches returned
  zero cross-base chunks in both directions, and cross-base reads of A's item
  and job under B's header both `404` with `{"error":{"code","message"}}`. PASS.
- **Cancellation (R8):** import then immediate cancel -> `200` reported
  `cancelled`, the job settled `cancelled`, and the item list stayed at `0` -
  no content published under a cancelled job. The check tolerates the honest
  race (settling `ready` before the cancel lands) and fails on any
  nonterminal/stranded state. PASS.
- Re-ran the whole file: second `CHECKS OK`, exit 0.
- Script-authoring note: two harness bugs (helper returning a job-id string
  where the tuple was used; error body swallowed by the submit helper) caught
  and fixed before first green; the API behaviors themselves were green on the
  first corrected execution.
