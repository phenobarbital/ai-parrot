---
schema_version: 1
feature_id: FEAT-1103
spec_path: sdd/specs/stateful-test-hypothesis.spec.md
policy: optional
targets: {}
scenarios:
  - id: mcp-http-working-memory-machine
    tier: deterministic
    target_ids: []
    required: false
    node_ids:
      - packages/ai-parrot-server/tests/e2e/test_mcp_http_stateful.py::test_working_memory_machine_over_http
    timeout_s: 120
    assertions:
      - "A generated working-memory state machine agrees with its model on every step over the real HTTP MCP target"
run_timeout_s: 180
---

# Working memory over MCP HTTP

The pytest node owns one supervised loopback target for the entire machine run.
Use the gate profile, a fresh external `HYPOTHESIS_STORAGE_DIRECTORY` and `PARROT_TEST_E2E=1`.
Capture the current run's verdict under `artifacts/logs/` as described in §4 of the spec.

For feature acceptance, require exactly one result for the declared scenario and node.
Check exit code zero, passing setup, call, teardown and overall outcome, and a duration of at most
60 seconds. An optional scenario can fail even when the plan passes.
