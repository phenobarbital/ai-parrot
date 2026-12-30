---
schema_version: 1
feature_id: FEAT-1087
spec_path: sdd/specs/browsing-cdp-tab-inspection.spec.md
policy: required
targets: {}
scenarios:
  - id: cdp-tab-isolation
    tier: deterministic
    target_ids: []
    required: true
    node_ids:
      - packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py::test_cdp_tab_isolation
    timeout_s: 240
    prerequisites: []
    assertions:
      - Two identical URLs, distinct console markers, exception, HTTP 500 and abort. Only B is observed. Confirm an action on B and verify A is unchanged.
  - id: cdp-client-lifecycle
    tier: deterministic
    target_ids: []
    required: true
    node_ids:
      - packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py::test_cdp_client_lifecycle
    timeout_s: 240
    prerequisites: []
    assertions:
      - Same-tab reselection, reload, popup, clear, close, stale IDs, reconnection, EOF and independent ownership verification.
  - id: cdp-diagnostics
    tier: deterministic
    target_ids: []
    required: true
    node_ids:
      - packages/ai-parrot-tools/tests/scraping/test_browsing_cdp_stdio.py::test_cdp_diagnostics
    timeout_s: 240
    prerequisites: []
    assertions:
      - Authorized and denied JSON, sanitized HAR, bidirectional frames, metrics, rule expiry and restored traffic.
run_timeout_s: 900
---

# FEAT-1087 — CDP tab inspection deterministic E2E plan

Node IDs frozen in TASK-6821. There are no supervised targets: each test owns a temporary
Chromium profile, the loopback HTTP fixture and the `parrot mcp-local browsing` stdio process.

Prerequisites: Playwright 1.60.0 and a Chromium binary (set `PARROT_TEST_CHROMIUM` if it is not
found). A missing browser makes the test skip, which leaves the required gate unsatisfied.
No live model or remote account is used.

Run from the worktree root with `PYTHONPATH` pointing at this worktree's `packages/*/src`,
otherwise the shared venv imports the main checkout.
