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


def _poll_until(kb: str, job_id: str, states: set[str], timeout_s: float = 15) -> str:
    """Poll the status read until the job is in ``states`` or the window closes."""
    deadline = time.time() + timeout_s
    state = ""
    while time.time() < deadline:
        status, body = call("GET", f"/v1/ingestions/{job_id}", kb=kb)
        assert status == 200, (status, body)
        state = body["state"]
        if state in states:
            return state
        time.sleep(0.15)
    return state


def check_cancellation() -> bool:
    # N6: a cancellation demo that merely reports a state and accepts a later
    # completion would PASS even if cancel were a pure no-op (the job still reaches
    # ready). Require cancellation to actually LAND: submit a body big enough that
    # processing outlives the cancel request, cancel while processing, and prove the
    # landing job committed no knowledge. A genuine completion race is a reason to
    # RETRY, not to pass; if no attempt ever cancels, that is a regression.
    # Each attempt gets a FRESH base so a race-winning attempt's published item can
    # never poison the assertion made on a later, genuinely-cancelled attempt (the
    # base-wide count is only meaningful on an isolated base).
    payload = ("cancellation probe line " * 20000).encode()  # a big body to widen the window
    attempts = 10
    for attempt in range(attempts):
        kb = new_base("cancel")
        status, job_id = submit(kb, "cancel-key", payload)
        if status not in {200, 202} or not job_id:
            print(f"    submission failed: {status}")
            return False
        # Race a live run: wait until it is processing (or it settles, which is the race).
        _poll_until(kb, job_id, {"processing", "ready", "failed", "cancelled"})
        cancel_status, cancel_body = call("POST", f"/v1/ingestions/{job_id}/cancel", kb=kb)
        reported = cancel_body.get("state")
        final = wait_settled(kb, job_id)
        print(f"    attempt {attempt}: cancel {cancel_status} reported={reported} final={final}")
        if final == "cancelled":
            # Race-independent invariant: THIS job's status read must show it settled
            # cancelled having committed no item, and its (isolated) base is empty.
            _, job_read = call("GET", f"/v1/ingestions/{job_id}", kb=kb)
            _, items = call("GET", "/v1/knowledge-items", kb=kb)
            ok = (
                cancel_status == 200
                and reported == "cancelled"  # the API reports the state it committed
                and set(cancel_body) == {"id", "state"}
                and job_read.get("state") == "cancelled"
                and job_read.get("knowledge_item_id") is None  # R8: no item published by it
                and items.get("total", 1) == 0  # its base stayed empty
            )
            print(
                "    cancellation landed: cancelled, "
                f"job item={job_read.get('knowledge_item_id')}, base items={items.get('total')}"
            )
            return bool(ok)
        if final == "failed":
            print(
                f"    FAIL: attempt {attempt} settled failed (expected cancel or completion race)"
            )
            return False
        # final == ready: the run completed before the cancel landed - a legitimate
        # race for THIS attempt; retry with a fresh base until a working cancel is proven.
    print(
        f"    FAIL: cancellation never landed across {attempts} attempts "
        "(cancellation is not taking effect)"
    )
    return False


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
