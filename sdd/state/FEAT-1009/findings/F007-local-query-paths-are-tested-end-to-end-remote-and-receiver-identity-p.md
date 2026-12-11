---
id: F007
query_id: Q025
type: grep
intent: "Existing tests of a query across endpoints and of remote/squawk paths."
executed_at: 2026-12-11T01:33:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-008]
---

# F007 — Local query paths are tested end to end; remote and receiver-identity paths are not

## Summary

`packages/ai-parrot/tests/roost/` exercises in-process query conversations thoroughly (authority
stamping, grant denial, hop limit, token budget, schema validation, trace id, onward queries from a
woken agent, toolkit-level grant denial). Remote coverage is limited to the locality classifier and
the bridge's degraded/stubbed behaviour. No test asserts that a woken (LLM-backed) receiver runs
under the caller's `PermissionContext`.

## Citations

- path: `packages/ai-parrot/tests/roost/test_endpoint.py`
  lines: 302-302
  symbol: `test_query_outside_grant_is_denied`
  excerpt: |
    async def test_query_outside_grant_is_denied() -> None:

- path: `packages/ai-parrot/tests/roost/test_endpoint.py`
  lines: 173-173
  symbol: `test_find_and_mount_degrades_when_satellite_is_missing`
  excerpt: |
    async def test_find_and_mount_degrades_when_satellite_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:

- path: `packages/ai-parrot/tests/roost/test_toolkit.py`
  lines: 134-134
  symbol: `test_send_query_outside_the_grant_is_denied`
  excerpt: |
    async def test_send_query_outside_the_grant_is_denied() -> None:

- path: `packages/ai-parrot/tests/roost/test_endpoint_background_turns.py`
  lines: 91-91
  symbol: `test_woken_agent_can_make_an_onward_query`
  excerpt: |
    async def test_woken_agent_can_make_an_onward_query() -> None:

- path: `packages/ai-parrot/tests/roost/test_agent_tool_roost.py`
  lines: 122-122
  symbol: `test_call_permission_context_is_bound_only_during_the_query`
  excerpt: |
    async def test_call_permission_context_is_bound_only_during_the_query() -> None:

- path: `packages/ai-parrot/tests/roost/test_directory.py`
  lines: 40-40
  symbol: `test_locality_of_remote_registry_kinds`
  excerpt: |
    def test_locality_of_remote_registry_kinds(kind: str) -> None:

- path: `packages/ai-parrot/tests/roost/test_squawk_bridge.py`
  lines: 39-39
  symbol: `test_stub_satellite_selects_adapter_envelope_and_mounts`
  excerpt: |
    async def test_stub_satellite_selects_adapter_envelope_and_mounts(monkeypatch: pytest.MonkeyPatch) -> None:

## Notes

- Tests build endpoints through a local `make_endpoint(name, carrier, config=..., tool_result=...)`
  helper with an `InProcessCarrier` (`test_endpoint.py` L521-523) — the reference for assembling an
  endpoint, since no production assembler exists (FC-006).
- `test_query_trace.py::test_remote_sweep_timeout_retains_trace` (L222) concerns the *remote side of a
  local conversation* timing out, not a `Locality.REMOTE` agent.
- Gaps 4 and 5 have no test that would fail today: nothing covers "woken receiver sees the caller's
  principal" or "query to a REMOTE entry".
