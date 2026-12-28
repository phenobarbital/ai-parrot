---
id: F012
query_id: Q025
type: glob
intent: "List existing repl_worker tests."
executed_at: 2026-12-18T22:43:53.387Z
merged_from: [FC-016]
parent_id: null
depth: 0
---

# F012 — Existing repl_worker test files

## Summary

16 files, 4473 lines, all under `packages/ai-parrot/tests/repl_worker/`: one conftest, an empty `__init__.py` and 14 test modules covering bootstrap diagnostics, call sites, cold start, e2e, handle, inprocess, integration, interrupt, memory guardrails, observer, pool, protocol, transport and worker.

## Citations

- path: `packages/ai-parrot/tests/repl_worker/`
  lines: n/a
  symbol: `directory listing (line count, path), part 1`
  excerpt: |
    31 packages/ai-parrot/tests/repl_worker/conftest.py
    0 packages/ai-parrot/tests/repl_worker/__init__.py
    227 packages/ai-parrot/tests/repl_worker/test_bootstrap_diagnostics.py
    164 packages/ai-parrot/tests/repl_worker/test_callsites.py
    171 packages/ai-parrot/tests/repl_worker/test_cold_start.py
    123 packages/ai-parrot/tests/repl_worker/test_e2e.py
    662 packages/ai-parrot/tests/repl_worker/test_handle.py
    206 packages/ai-parrot/tests/repl_worker/test_inprocess.py

- path: `packages/ai-parrot/tests/repl_worker/`
  lines: n/a
  symbol: `directory listing (line count, path), part 2`
  excerpt: |
    295 packages/ai-parrot/tests/repl_worker/test_integration.py
    224 packages/ai-parrot/tests/repl_worker/test_interrupt.py
    184 packages/ai-parrot/tests/repl_worker/test_memory_guardrails.py
    418 packages/ai-parrot/tests/repl_worker/test_observer.py
    680 packages/ai-parrot/tests/repl_worker/test_pool.py
    663 packages/ai-parrot/tests/repl_worker/test_protocol.py
    119 packages/ai-parrot/tests/repl_worker/test_transport.py
    306 packages/ai-parrot/tests/repl_worker/test_worker.py

## Notes

- Largest: test_pool.py (680), test_protocol.py (663), test_handle.py (662), test_observer.py (418). `test_transport.py` is only 119 lines - shm leak/cancellation cases for AC6 likely need new tests there.
