# HOTFIX-80222ad2ca22-2: Scope the legacy get_context_for_query failure warnings to the requesting user

**Feature**: BRIEF-80222ad2ca22: Tool episodes and legacy failure warnings must not carry one user's text to others
**Spec**: `sdd/briefs/tool-episode-user-text.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: HOTFIX-80222ad2ca22-1
**Assigned-to**: unassigned

---

## Context

`UnifiedMemoryManager.get_context_for_query(query, user_id, session_id)` is the public, pre-scoping
retrieval API (the agent ask path uses `prepare_context`). Its episodic part, `_get_episodic_warnings`,
calls `EpisodicMemoryStore.get_failure_warnings(namespace=self.namespace, ...)`. In the mixin wiring that
namespace is agent-level (`tenant_id` + `agent_id` only), and `MemoryNamespace.build_filter` leaves an
unset `user_id` unconstrained. The call therefore matches **every user's** failure episodes and renders
their `situation` and error text (`error_message[:100]` when there is no lesson) into the prompt context of
whoever asks. The cross-domain branch builds `MemoryNamespace(tenant_id, agent_id=<other agent>)`, which
has the same flaw for other agents of the tenant.

The agent-facing `EpisodicMemoryToolkit._warnings_namespace` (`episodic/tools.py:247-260`) already fixed
this for the tool. It uses the identified user's own namespace with the session unset, and returns nothing
for a request without a user. Owner decision (brief Decision 3): fold this leak into the brief and give the
legacy path the same policy.

---

## Scope

- `get_context_for_query` passes its `user_id` to `_get_episodic_warnings`.
- `_get_episodic_warnings(self, query: str, user_id: str | None = None) -> str` resolves one namespace
  through a new private helper `_legacy_warnings_namespace(user_id)`:
  - an empty or `None` `user_id` → `None` → the method returns `""` (no warnings for an anonymous call);
  - a manager namespace that is already user-bound (`self.namespace.user_id` set) and a **different**
    `user_id` → `None` → `""`;
  - otherwise → `self.namespace.model_copy(update={"user_id": user_id, "session_id": None})`. That is the
    user's own failures across sessions, the same shape as `recall_scopes(scope)[0][0]` for an identified
    user.
- The local `get_failure_warnings` call uses that namespace instead of `self.namespace`.
- Every cross-domain namespace also carries `user_id=<resolved user>`. No cross-domain call is made when
  the helper returned `None`.
- Update the docstrings of `get_context_for_query`, `_get_episodic_warnings` and the class
  (`manager.py:72-77`): warnings are the requesting user's own failures, and an anonymous call gets none.
  Name the trade-off: agent-level failures (no user, no session) are not included on this legacy path,
  because `get_failure_warnings`' cached lookup cannot require an unset user (same note as `tools.py:251-252`).
- A real-store regression test in `tests/memory/unified/test_manager_real_store.py`.

**NOT in scope**: `prepare_context` and `_get_episodic_candidates` (already scoped); `EpisodicMemoryToolkit`
(its out-of-request fallback is left unchanged); `EpisodicMemoryStore.get_failure_warnings` itself (no
`null_dimensions` support is added); the `CrossDomainRouter`; the tool-episode redaction
(HOTFIX-80222ad2ca22-1).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/unified/manager.py` | MODIFY | User-scoped legacy warnings (local + cross-domain); docstrings |
| `packages/ai-parrot/tests/memory/unified/test_manager_real_store.py` | MODIFY | Two-user regression test |

---

## Codebase Contract (Anti-Hallucination)

> VERIFIED on `origin/feat-FEAT-889-agent-brain` at `f9a030dced` with
> `test -e <path> && sed -n '<line>p' <path>`. HOTFIX-80222ad2ca22-1 modifies `manager.py` first, and a
> parallel `/sdd-fix` session may too: re-verify these line numbers before editing.

### Verified Imports

```python
# manager.py already has (line 28): from parrot.memory.episodic.models import EpisodeCategory, EpisodeOutcome, MemoryNamespace
# manager.py already has (line 30): from parrot.memory.episodic.visibility import recall_scopes, visible_to_scope
# test_manager_real_store.py already has: MemoryNamespace (line 16), EpisodicMemoryStore (line 18),
#   UnifiedMemoryManager (line 20), MemoryConfig (line 21). No new import is needed.
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/memory/unified/manager.py
class UnifiedMemoryManager:
    # lines 72-77: class docstring paragraph on get_context_for_query / cross_domain_router
    self.namespace = namespace                                       # line 115
    async def get_context_for_query(self, query: str, user_id: str, session_id: str) -> MemoryContext:  # line 173
        # line 193 (verbatim): episodic_task = self._get_episodic_warnings(query)
    async def _get_episodic_warnings(self, query: str) -> str:       # line 577
        # line 594 (verbatim): local_warnings = await self.episodic.get_failure_warnings(
        # line 595 (verbatim): namespace=self.namespace,
        # lines 622-631: cross_ns_tasks = [ self.episodic.get_failure_warnings(
        #                    namespace=MemoryNamespace(tenant_id=self.namespace.tenant_id, agent_id=agent_id),
        #                    current_query=query, max_warnings=2) for agent_id in relevant_agents ]

# packages/ai-parrot/src/parrot/memory/episodic/models.py
class MemoryNamespace(BaseModel):
    def build_filter(self, *, null_dimensions: Collection[str] = ()) -> dict[str, Any]:  # line 239
        # an unset dimension is left unconstrained (lines 242-245, 260-261)

# packages/ai-parrot/src/parrot/memory/episodic/store.py
async def get_failure_warnings(self, namespace, current_query=None, max_warnings=5) -> str:  # line 1132
    # line 1200 (verbatim): lines_mistakes.append(f"- {ep.situation[:100]}{tool_info} — {ep.error_message[:100]}")

# packages/ai-parrot/src/parrot/memory/episodic/tools.py (precedent, do not modify)
def _warnings_namespace(self) -> MemoryNamespace | None:              # line 247
    # line 258 (verbatim): if scope.user_id is None or not self._request_allowed(scope):
    # line 260 (verbatim): return recall_scopes(scope)[0][0]

# packages/ai-parrot/src/parrot/memory/unified/models.py
class MemoryContext(BaseModel):                                      # line 69
    episodic_warnings: str                                           # line 77

# packages/ai-parrot/tests/memory/unified/test_manager_real_store.py
_QUERY = "deploy rollout"                                            # line 102
@pytest.fixture
def recall_manager(store) -> UnifiedMemoryManager:                   # line 106
    # namespace=MemoryNamespace(tenant_id="acme", agent_id="planner"), config=MemoryConfig(episodic_max_recall=0)
async def _private_failure(store, secret: str, **dimensions: str) -> None:  # line 309
    # records situation f"deploy rollout failed for {secret}", error_message f"rollout timed out for {secret}",
    # generate_reflection=False, under MemoryNamespace(tenant_id="acme", agent_id="planner", **dimensions)
```

### Does NOT Exist

- ~~`get_failure_warnings(..., null_dimensions=...)`~~: the method takes only `namespace`, `current_query`,
  `max_warnings`. Do not add the parameter (out of scope).
- ~~`UnifiedMemoryManager._legacy_warnings_namespace`~~: created by this task.
- ~~`MemoryContext.warnings`~~: the field is `episodic_warnings`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/memory/unified/manager.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/memory/unified/test_manager_real_store.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/memory/unified/manager.py#UnifiedMemoryManager.get_context_for_query",
    "sym:packages/ai-parrot/src/parrot/memory/unified/manager.py#UnifiedMemoryManager._get_episodic_warnings"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- `get_context_for_query`'s public signature is unchanged (`user_id: str` stays). Only the private
  `_get_episodic_warnings` gains a parameter.
- The existing mock tests call `get_context_for_query(..., "user1", ...)`, so a single local
  `get_failure_warnings` call and the cross-domain call counts in `test_manager_routing.py` must not change
  for an identified user.
- Never widen: a user-bound manager namespace must never be swapped for a different user's.
- Keep the existing exception handling and logging (only exception types or messages from the store, never
  episode text).

---

## Implementation Blueprint

### Steps (in order)

1. Add `_legacy_warnings_namespace(self, user_id: str | None) -> MemoryNamespace | None` next to
   `_namespace_for_scope`.
2. Thread `user_id` from `get_context_for_query` into `_get_episodic_warnings`, return `""` when the helper
   returns `None`, and use the resolved namespace for the local call.
3. Add `user_id=<resolved>.user_id` to each cross-domain `MemoryNamespace(...)`.
4. Docstrings, then the regression test.

### `packages/ai-parrot/src/parrot/memory/unified/manager.py` (MODIFY)

```python
    def _legacy_warnings_namespace(self, user_id: str | None) -> MemoryNamespace | None:
        """Pick the namespace whose failures ``get_context_for_query`` may render as warnings.

        The requesting user's own failures across sessions (issue:80222ad2ca22). A call without a user
        gets none, and so does a user outside a user-bound manager namespace: the cached failure lookup
        cannot require an unset user, so agent-level failures are not included on this legacy path.
        """
        if not user_id:
            return None
        if self.namespace.user_id is not None and self.namespace.user_id != user_id:
            return None
        return self.namespace.model_copy(update={"user_id": user_id, "session_id": None})

# line 193:
        episodic_task = self._get_episodic_warnings(query, user_id)

# _get_episodic_warnings:
    async def _get_episodic_warnings(self, query: str, user_id: str | None = None) -> str:
        if self.episodic is None:
            return ""
        namespace = self._legacy_warnings_namespace(user_id)
        if namespace is None:
            return ""
        ...  local call: namespace=namespace
        ...  cross-domain: MemoryNamespace(tenant_id=self.namespace.tenant_id, agent_id=agent_id,
                                           user_id=namespace.user_id)
```

### FILL IN checklist

- [ ] Docstrings: class (lines 72-77), `get_context_for_query`, `_get_episodic_warnings`.
- [ ] Test: two users plus an agent-level failure, one identified call and one anonymous call (below).
- [ ] Test: a user-bound manager (`namespace` with `user_id="u1"`) asked for `"u2"` returns no warnings.

---

## Acceptance Criteria

- [ ] `get_context_for_query(q, "u1", s)` never renders a failure recorded for another user (neither its
      situation nor its error text), locally or cross-domain.
- [ ] `get_context_for_query(q, "", s)` returns empty `episodic_warnings`.
- [ ] A user-bound manager namespace is never swapped for a different user's.
- [ ] An identified user still gets their own failures from every session.
- [ ] `tests/memory/unified/test_manager.py` and `test_manager_routing.py` pass unchanged.
- [ ] `ruff check` is clean on `manager.py`.

---

## Validation Commands

> File-level pytest only. Run from the worktree root with `PYTHONPATH=packages/ai-parrot/src`.

- `pytest packages/ai-parrot/tests/memory/unified/test_manager_real_store.py -q`
- `pytest packages/ai-parrot/tests/memory/unified/test_manager.py -q`
- `pytest packages/ai-parrot/tests/memory/unified/test_manager_routing.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/memory/unified/test_manager_real_store.py (additions)


async def test_legacy_context_warnings_never_show_another_users_failure(recall_manager, store) -> None:
    """issue:80222ad2ca22: get_context_for_query renders only the requester's own failures."""
    await _private_failure(store, "alpha", user_id="u1", session_id="s1")
    await _private_failure(store, "bravo", user_id="u2", session_id="s9")
    await _private_failure(store, "charlie")  # agent-level

    ctx = await recall_manager.get_context_for_query(_QUERY, "u1", "s2")
    assert "alpha" in ctx.episodic_warnings
    assert "bravo" not in ctx.episodic_warnings

    anonymous = await recall_manager.get_context_for_query(_QUERY, "", "s2")
    assert anonymous.episodic_warnings == ""


async def test_legacy_context_warnings_respect_a_user_bound_namespace(store) -> None:
    """A manager bound to one user never renders warnings for another."""
    await _private_failure(store, "bravo", user_id="u2", session_id="s9")
    manager = UnifiedMemoryManager(
        namespace=MemoryNamespace(tenant_id="acme", agent_id="planner", user_id="u1"),
        episodic_store=store,
        config=MemoryConfig(episodic_max_recall=0),
    )
    ctx = await manager.get_context_for_query(_QUERY, "u2", "s9")
    assert ctx.episodic_warnings == ""
```

---

## Agent Instructions

1. Start only after HOTFIX-80222ad2ca22-1 is committed. Re-verify the contract line numbers on the current
   tip.
2. Implement exactly the files listed, run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`,
   and run `ruff check` on `manager.py`.
3. Commit code as
   `fix(agent-brain): HOTFIX-80222ad2ca22-2 — legacy failure warnings show only the requester's own failures`.

---

## Completion Note

Implemented as specified: `_legacy_warnings_namespace` scopes the local and cross-domain warning lookups to
the requesting user, with docstrings and two real-store regression tests. No review fixes. The cross-domain
`user_id` filter has no dedicated assertion; it was checked by reading the diff.

Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 244s · Tokens: n/a

Verification: the brief's five test files, 138 passed; `ruff check` clean on `manager.py`.

The engine's merge-tier validation was **not green**: its only failure is
`test_user_knowledge_reaches_new_session`, which predates this brief (`issue:23138187a8dc`).
