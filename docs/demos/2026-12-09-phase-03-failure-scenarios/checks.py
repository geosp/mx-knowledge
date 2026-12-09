#!/usr/bin/env python3
"""Phase 03 failure-scenario demos as executable checks (task 3.2).

Three checks over HTTP against the local Compose stack: repeated import (R6),
knowledge-base isolation (R12), cancellation (R8). Exits non-zero if any
behavior regresses - these are checks, not prose. Stdlib only.

Run with the stack up (see README.md):    python3 checks.py
"""

from __future__ import annotations

import json
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE = "http://127.0.0.1:8000"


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


def new_base(name: str) -> str:
    status, kb = call(
        "POST", "/v1/knowledge-bases", json_body={"name": f"{name}-{uuid.uuid4().hex[:8]}"}
    )
    assert status == 201, (status, kb)
    base_id: str = kb["id"]
    return base_id


def submit(kb: str, key: str, payload: bytes, content_type: str = "text/plain") -> tuple[int, str]:
    status, body = call(
        "POST", "/v1/ingestions", kb=kb, key=key, body=payload, content_type=content_type
    )
    job_id: str = body.get("id", "")
    return status, job_id


def wait_settled(kb: str, job_id: str, timeout_s: float = 120) -> str:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        status, body = call("GET", f"/v1/ingestions/{job_id}", kb=kb)
        assert status == 200, (status, body)
        state: str = body["state"]
        if state in {"ready", "failed", "cancelled"}:
            return state
        time.sleep(0.4)
    raise AssertionError(f"job {job_id} never settled")


def one_shape(body: dict) -> bool:
    return set(body) == {"error"} and set(body["error"]) == {"code", "message"}


def check_duplicate_import() -> bool:
    kb = new_base("dup")
    payload = b"repeated submission must create no duplicate knowledge"

    first_status, first = submit(kb, "dup-key", payload)
    second_status, second = submit(kb, "dup-key", payload)
    ok = first_status == 202 and second_status == 200 and first == second
    print(f"    same-key POST: {first_status} then {second_status}, same job: {first == second}")

    ok &= wait_settled(kb, first) == "ready"
    # A different key over identical bytes must also yield exactly one item (R6).
    other_status, other = submit(kb, "dup-other-key", payload)
    ok &= other_status == 202 and wait_settled(kb, other) == "ready"
    status, items = call("GET", "/v1/knowledge-items", kb=kb)
    print(f"    items after three submissions over one content: {items.get('total')}")
    ok &= status == 200 and items.get("total") == 1

    # Reusing the key with different bytes is the 409 conflict, in one error shape.
    conflict_status, conflict = call(
        "POST",
        "/v1/ingestions",
        kb=kb,
        key="dup-key",
        body=b"different bytes",
        content_type="text/plain",
    )
    ok &= conflict_status == 409 and one_shape(conflict)
    print(f"    same key + different bytes -> {conflict_status}")
    return bool(ok)


def check_kb_isolation() -> bool:
    kb_a = new_base("iso-a")
    kb_b = new_base("iso-b")
    _, job_a = submit(kb_a, "i1", b"harbor lighthouses blink across the quiet bay tonight")
    _, job_b = submit(kb_b, "i1", b"glacier crevasses groan under the arctic midday sun")
    ok = wait_settled(kb_a, job_a) == "ready" and wait_settled(kb_b, job_b) == "ready"

    def search_count(kb: str, term: str) -> int | None:
        status, body = call("GET", f"/v1/search?q={term}&limit=5", kb=kb)
        if status != 200:
            return None
        return len(body.get("results", []))

    ok &= search_count(kb_a, "lighthouses") == 1
    ok &= search_count(kb_a, "crevasses") == 0  # A must never see B's content
    ok &= search_count(kb_b, "crevasses") == 1
    ok &= search_count(kb_b, "lighthouses") == 0
    print("    searches return zero cross-base chunks")

    # Cross-base resource reads are 404 in the one error shape (R1/R12).
    status, a_items = call("GET", "/v1/knowledge-items", kb=kb_a)
    item_a = a_items["items"][0]["id"]
    status, body = call("GET", f"/v1/knowledge-items/{item_a}", kb=kb_b)
    ok &= status == 404 and one_shape(body)
    status, body = call("GET", f"/v1/ingestions/{job_a}", kb=kb_b)
    ok &= status == 404 and one_shape(body)
    print("    cross-base item/job reads -> 404 with the one error shape")
    return bool(ok)


def check_cancellation() -> bool:
    kb = new_base("cancel")
    payload = ("cancellation probe line " * 2000).encode()  # a little body to race against
    status, job_id = submit(kb, "cancel-key", payload)
    if status != 202 or not job_id:
        print(f"    submission failed: {status}")
        return False
    cancel_status, cancel_body = call("POST", f"/v1/ingestions/{job_id}/cancel", kb=kb)
    reported = cancel_body.get("state")
    print(f"    POST cancel -> {cancel_status}, reported state={reported}")
    ok = cancel_status == 200 and reported in {"queued", "processing", "cancelled", "ready"}
    if reported is None:
        return False

    # The job must SETTLE (R8): whatever the API reported must match, or the run
    # completed under the race; either way a nonterminal/unknown state is a regression.
    final = wait_settled(kb, job_id)
    ok &= final in {"cancelled", "ready"}
    ok &= (final == "cancelled") == (reported == "cancelled")
    status, items = call("GET", "/v1/knowledge-items", kb=kb)
    if final == "cancelled":
        # Cancelled before content committed: nothing searchable was published.
        ok &= items.get("total", 1) == 0
        print(f"    settled cancelled with no published item (final={final})")
    else:
        ok &= items.get("total") == 1
        print(f"    settled ready before the cancel landed (final={final})")
    return bool(ok)


def main() -> int:
    checks = [
        ("repeated import (R6)", check_duplicate_import),
        ("knowledge-base isolation (R12)", check_kb_isolation),
        ("cancellation (R8)", check_cancellation),
    ]
    failures = 0
    for name, check in checks:
        print(f"== {name}")
        try:
            passed = check()
        except Exception as exc:  # noqa: BLE001 - a crash is a failed check
            print(f"    raised: {exc!r}")
            passed = False
        print(f"    {'PASS' if passed else 'REGRESSED'}\n")
        failures += 0 if passed else 1
    print("CHECKS OK" if failures == 0 else f"CHECKS FAILED: {failures} scenario(s) regressed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
