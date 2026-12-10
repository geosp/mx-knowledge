#!/usr/bin/env python3
"""Phase 03 reproducible HTTP demo: create a base -> import text + Markdown ->
poll progress -> search -> retrieve a chunk with its source span, entirely over
HTTP against the local Compose stack (R10, R11). Stdlib only (no venv needed).

Run with the stack up (see README.md):    python3 demo.py
Exits non-zero on any failed step.
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = "http://127.0.0.1:8000"

TEXT_PAYLOAD = (
    "The heliograph flashed a semaphore warning across the canyon at dawn.\n"
    "Mirrors and brass, nothing electronic, yet it carried a full message.\n"
)
MARKDOWN_PAYLOAD = (
    "# Heliograph notes\n\n"
    "A heliograph uses sun flash signalling; the semaphore flag set is distinct.\n"
)
TERM = "heliograph"


def call(
    method: str,
    path: str,
    *,
    kb: str | None = None,
    key: str | None = None,
    body: bytes | None = None,
    content_type: str | None = None,
    json_body: dict | None = None,
) -> tuple[int, dict]:
    headers: dict[str, str] = {}
    if kb:
        headers["X-Knowledge-Base"] = kb
    if key:
        headers["Idempotency-Key"] = key
    data: bytes | None = body
    if json_body is not None:
        data = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    elif content_type:
        headers["Content-Type"] = content_type
    request = urllib.request.Request(f"{BASE}{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = response.read()
            return response.status, json.loads(payload) if payload else {}
    except urllib.error.HTTPError as error:
        payload = error.read()
        return error.code, json.loads(payload) if payload else {}


def check(condition: bool, label: str, detail: object = "") -> bool:
    mark = "ok " if condition else "FAIL"
    print(f"[{mark}] {label}" + (f" -- {detail}" if not condition else ""))
    return condition


def wait_ready(kb: str, job_id: str, timeout_s: float = 120) -> dict:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        status, body = call("GET", f"/v1/ingestions/{job_id}", kb=kb)
        assert status == 200, (status, body)
        if body["state"] in {"ready", "failed", "cancelled"}:
            return body
        print(f"       ... job {job_id[:8]} state={body['state']}")
        time.sleep(0.5)
    raise AssertionError(f"job {job_id} did not settle within {timeout_s}s")


def main() -> int:
    ok = True

    status, kb = call(
        "POST",
        "/v1/knowledge-bases",
        json_body={"name": f"demo-p03-{uuid.uuid4().hex[:8]}", "language": "english"},
    )
    ok &= check(status == 201 and "id" in kb, f"create knowledge base ({status})")
    base_id = kb["id"]

    status, job_text = call(
        "POST",
        "/v1/ingestions",
        kb=base_id,
        key=f"demo-text-{uuid.uuid4().hex[:8]}",
        body=TEXT_PAYLOAD.encode(),
        content_type="text/plain",
    )
    ok &= check(status == 202, f"import text/plain accepted ({status})")
    status, job_md = call(
        "POST",
        "/v1/ingestions",
        kb=base_id,
        key=f"demo-md-{uuid.uuid4().hex[:8]}",
        body=MARKDOWN_PAYLOAD.encode(),
        content_type="text/markdown",
    )
    ok &= check(status == 202, f"import text/markdown accepted ({status})")

    settled_text = wait_ready(base_id, job_text["id"])
    settled_md = wait_ready(base_id, job_md["id"])
    ok &= check(
        settled_text["state"] == "ready" and settled_md["state"] == "ready",
        "both jobs reach ready (progress observable via GET)",
    )

    status, items = call("GET", "/v1/knowledge-items", kb=base_id)
    ok &= check(
        status == 200 and items.get("total") == 2,
        "both imports browsable as knowledge items",
        items,
    )

    status, results = call("GET", f"/v1/search?q={TERM}&limit=5", kb=base_id)
    hits = results.get("results", []) if status == 200 else []
    ok &= check(status == 200 and len(hits) == 2, "search finds both imports", (status, results))
    ok &= check(
        all(h["knowledge_item_id"] and h["content_version_id"] for h in hits),
        "hits carry knowledge-item and content-version ids",
    )
    ordered = all(hits[i]["score"] >= hits[i + 1]["score"] for i in range(len(hits) - 1))
    ok &= check(ordered, "results are ranked (score never increases)")

    hit = hits[0]
    status, chunk = call("GET", f"/v1/chunks/{hit['chunk_id']}", kb=base_id)
    ok &= check(status == 200, "chunk retrieved by id with its span")
    ok &= check(chunk.get("text") == hit["text"], "retrieved chunk text matches the hit")
    span_ok = (chunk.get("start_offset"), chunk.get("end_offset")) == (
        hit["start_offset"],
        hit["end_offset"],
    )
    ok &= check(span_ok, "source span (char offsets) matches the hit")
    ok &= check(
        chunk.get("native_unit") is None, "no native-unit precision invented for text/Markdown (R3)"
    )

    print("DEMO OK" if ok else "DEMO FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
