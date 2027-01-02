# TASK-6986: AgentRegistry.unregister clears roost and policy state

**Feature**: FEAT-1105 — AgentRegistry.unregister clears roost and policy state
**Spec**: `sdd/specs/registry-registry-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:6f13e42a0e90`

---

## Context

Ledger `issue:6f13e42a0e90` (major bug, found by FEAT-1103's stateful tests):
`AgentRegistry.unregister(name)` pops the `BotMetadata` entry and clears its cached instance, and
nothing else. Two kinds of per-agent state survive:

1. The roost capability entries that `register()` mirrored into the capability index, so
   `capability_registry.find_exact(...)` still returns the removed agent.
2. `_policy_source_failures[name]` and `_pending_db_permissions[name]`, so
   `agent_policy_ready(name)` stays `False` for a removed name and a later registration under the
   same name inherits the old failure and the old pending DB permissions.

FEAT-1103 pinned both leaks as two strict-xfail tests in
`packages/ai-parrot/tests/registry/test_agent_registry_stateful.py`. Fixing the leak makes them
XPASS, which fails the run, so the markers are removed in this same task. Implements spec §2 and
§3 Module 1.

---

## Scope

**Ladder**: R6 · reuses `CapabilityRegistry.unregister_agent` (verified: `packages/ai-parrot/src/parrot/registry/capabilities/registry.py:257`) · est. 6 LOC

- In `AgentRegistry.unregister`, after a successful removal, drop the agent's capability entries
  (without creating the capability registry when it does not exist), its policy-source failures
  and its pending DB permissions. Update the method docstring.
- Remove both `@pytest.mark.xfail(...)` decorators from `test_agent_registry_stateful.py`, plus the
  then-unused `import pytest` and `PRODUCTION_ISSUE` constant.
- Add four directed tests to `TestUnregister` in `test_unregister.py`.

**NOT in scope**:
- `_agents_with_policy` and policies already loaded into the PDP evaluator (kept: fail closed).
- `clear_registry()`.
- Any cleanup when `name` is not registered (`unregister` returns `False` and changes nothing).
- `wiki/bots/testing/stateful-testing.md` — TASK-6987 owns it.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | Three cleanup statements in `unregister` + docstring |
| `packages/ai-parrot/tests/registry/test_agent_registry_stateful.py` | MODIFY | Remove the two xfail decorators, `import pytest`, `PRODUCTION_ISSUE` |
| `packages/ai-parrot/tests/registry/test_unregister.py` | MODIFY | Four new tests in `TestUnregister` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.registry.registry import AgentRegistry  # verified: packages/ai-parrot/src/parrot/registry/registry.py:337
from parrot.bots.abstract import AbstractBot  # verified: packages/ai-parrot/tests/registry/test_unregister.py:17
from parrot.roost.directory import RoostAgentConfig  # verified: packages/ai-parrot/tests/registry/test_agent_registry_stateful.py:13
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/registry/registry.py
class AgentRegistry:  # line 337
    self._policy_source_failures: Dict[str, set[str]] = {}  # line 394
    self._pending_db_permissions: Dict[str, Any] = {}  # line 396
    def agent_policy_ready(self, name: str) -> bool:  # line 503 — `not self._policy_source_failures.get(name)`
    def _mark_policy_source_failed(self, name: str, source: str) -> None:  # line 517
    def register_db_bot_policies(self, name, permissions) -> int:  # line 639
        # non-empty permissions + no evaluator: marks the "db" source failed, stores
        # self._pending_db_permissions[name] = permissions, returns 0 (lines 672-677)
    def unregister(self, name: str) -> bool:  # line 822; body lines 839-844:
        #     metadata = self._registered_agents.pop(name, None)
        #     if metadata is None:
        #         return False
        #     metadata._instance = None
        #     self.logger.info("Unregistered bot: %s", name)
        #     return True
    @property
    def capability_registry(self) -> "CapabilityRegistry":  # line 1744 — creates self._capability_registry on first access
    def _mirror_roost(self, name: str, metadata: BotMetadata, *, replace: bool) -> None:  # line 1753

# packages/ai-parrot/src/parrot/registry/capabilities/registry.py
class CapabilityRegistry:
    def unregister_agent(self, agent_name: str) -> int:  # line 257 — drops every AGENT entry of agent_name

# packages/ai-parrot/tests/registry/test_unregister.py
@pytest.fixture
def registry(tmp_path):  # line 21 — AgentRegistry(agents_dir=tmp_path / "agents"); no PDP evaluator
class _DummyBot(AbstractBot):  # line 26
class TestUnregister:  # line 30

# packages/ai-parrot/tests/registry/test_agent_registry_stateful.py
PRODUCTION_ISSUE: Final = "issue:6f13e42a0e90"  # line 17 — used only in the two xfail reasons
class PolicyBot(AbstractBot):  # line 28 — policy_rules: ClassVar[list[dict[str, Any]]] = [{"action": "agent:resolve", "groups": ["security"]}]
```

A bot class with a non-empty `policy_rules` class attribute, registered on a registry with no
evaluator, leaves `agent_policy_ready(name)` at `False` (that is the precondition the existing
`test_unregister_clears_policy_failure` asserts).

### Does NOT Exist
- ~~`AgentRegistry._pending_permissions`~~ — the attribute is `_pending_db_permissions`
- ~~`AgentRegistry.clear_agent_policy()` / `unregister_policies()`~~ — no per-agent policy removal method
- ~~`CapabilityRegistry.unregister(name)`~~ for agents — use `unregister_agent(agent_name)`
- ~~`AgentRegistry.has_capability_registry`~~ — test for the attribute with `getattr(self, "_capability_registry", None)` / `"_capability_registry" in vars(registry)`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/registry/registry.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/registry/test_agent_registry_stateful.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/registry/test_unregister.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.unregister",
    "sym:packages/ai-parrot/tests/registry/test_agent_registry_stateful.py#test_unregister_removes_roost_entry",
    "sym:packages/ai-parrot/tests/registry/test_agent_registry_stateful.py#test_unregister_clears_policy_failure",
    "sym:packages/ai-parrot/tests/registry/test_unregister.py#TestUnregister"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Do not access `self.capability_registry` (the property) inside `unregister`: it creates the
  registry and imports numpy. Read the attribute with `getattr`.
- Cleanup happens only on the success path, after the `if metadata is None: return False` guard.
- Keep the return contract and the log line unchanged.
- In the stateful test file keep `_StaleRoostEntry`, `_StalePolicyFailure` and the `raise`
  statements: the test bodies do not change, only the decorators go.

### References in Codebase
- `packages/ai-parrot/src/parrot/registry/registry.py:1753` — `_mirror_roost` already calls `unregister_agent(name)` on replace
- `packages/ai-parrot/src/parrot/registry/registry.py:1866` — `clear_registry` shows which policy dicts exist

---

## Implementation Blueprint

### Steps (in order)
1. Edit `unregister` in `registry.py` — *why*: this is the fix; do it first so the xfail tests start XPASSing.
2. Remove the two xfail decorators, `import pytest` and `PRODUCTION_ISSUE` from the stateful test file — *why*: a strict xfail that passes fails the run, and the leftovers would be unused (ruff F401).
3. Add the four tests to `TestUnregister` — *why*: they cover the pending-DB-permissions, re-registration, unknown-name and no-lazy-creation cases the two existing tests do not.
4. Run the Validation Commands and `ruff check` on the three files — *why*: the merge gate runs both.

### `packages/ai-parrot/src/parrot/registry/registry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'self.logger.info("Unregistered bot: %s", name)' packages/ai-parrot/src/parrot/registry/registry.py)
# BEFORE — insert above `        self.logger.info("Unregistered bot: %s", name)` (verified: registry.py:843),
# i.e. directly below `        metadata._instance = None` (registry.py:842)
        capabilities = getattr(self, "_capability_registry", None)
        if capabilities is not None:
            capabilities.unregister_agent(name)
        self._policy_source_failures.pop(name, None)
        self._pending_db_permissions.pop(name, None)
```
Also replace the first docstring paragraph of `unregister` so it reads:
```python
        """Remove a single agent from the registry.

        Drops the :class:`BotMetadata` entry and its cached ``_instance`` for
        ``name``, together with the agent's mirrored roost capability entries,
        its policy-source failures and its pending DB permissions, so a later
        registration under the same name starts clean. Policies already loaded
        into the PDP and the :meth:`has_agent_policy` record are kept. Works
        for agents registered via either :meth:`register` or
        :meth:`register_instance`. This is the per-agent counterpart to
        :meth:`clear_registry` (which wipes everything and is test-only) and
        to :meth:`delete_factory_agent` (which additionally deletes the
        on-disk YAML and is origin-gated).
```
Keep the existing `Args:` and `Returns:` sections as they are.

**Why**: `getattr` avoids creating the capability registry just to empty it (AC7). `pop(name, None)`
never raises, which keeps the "never raises" contract.

### `packages/ai-parrot/tests/registry/test_agent_registry_stateful.py` (MODIFY)
```python
# occurrences: 2 (verified: grep -c '^@pytest.mark.xfail($' packages/ai-parrot/tests/registry/test_agent_registry_stateful.py)
# The anchor is ambiguous by design: remove BOTH decorators, each five lines long.
# First (lines 98-102), directly above `def test_unregister_removes_roost_entry(tmp_path: Path) -> None:`
#   @pytest.mark.xfail(
#       strict=True,
#       raises=_StaleRoostEntry,
#       reason=f"{PRODUCTION_ISSUE}: unregister leaves the removed agent's roost capability entry",
#   )
# Second (lines 123-127), directly above `def test_unregister_clears_policy_failure(tmp_path: Path) -> None:`
#   @pytest.mark.xfail(
#       strict=True,
#       raises=_StalePolicyFailure,
#       reason=f"{PRODUCTION_ISSUE}: unregister leaves the removed agent's policy failure in place",
#   )
# Then delete line 8 `import pytest` and line 17 `PRODUCTION_ISSUE: Final = "issue:6f13e42a0e90"`.
# `Final` stays imported: AGENT_NAMES and ROOST_CAPABILITY still use it.
```
**Why**: the tests keep their bodies and become plain regression tests (AC5). Confirm with
`grep -n 'pytest\|PRODUCTION_ISSUE' <file>` that nothing else in the file uses either name before
deleting them; if something does, keep that name.

### `packages/ai-parrot/tests/registry/test_unregister.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_unregister_never_raises_for_missing(self, registry):' packages/ai-parrot/tests/registry/test_unregister.py)
# AFTER — insert below the body of `    def test_unregister_never_raises_for_missing(self, registry):`
# (verified: test_unregister.py:62; its body ends at line 67), still inside class TestUnregister.

    def test_unregister_clears_pending_db_permissions(self, registry):
        """A removed agent keeps no pending DB permissions and no policy failure."""
        registry.register("dummy", _DummyBot)
        # FILL IN: call registry.register_db_bot_policies("dummy", <non-empty permissions>) —
        #   any non-empty value works because the registry has no evaluator and returns 0
        #   before parsing; assert "dummy" in registry._pending_db_permissions and
        #   registry.agent_policy_ready("dummy") is False as preconditions — bounded by AC2
        assert registry.unregister("dummy") is True
        assert "dummy" not in registry._pending_db_permissions
        assert "dummy" not in registry._policy_source_failures
        assert registry.agent_policy_ready("dummy") is True

    def test_reregister_after_unregister_starts_policy_ready(self, registry):
        """A new agent under a removed name does not inherit the old policy failure."""
        registry.register("dummy", _PolicyBot)
        assert registry.agent_policy_ready("dummy") is False
        assert registry.unregister("dummy") is True
        registry.register("dummy", _DummyBot)
        assert registry.agent_policy_ready("dummy") is True

    def test_unregister_unknown_leaves_policy_state(self, registry):
        """An unknown name returns False and its recorded policy state is untouched."""
        registry._mark_policy_source_failed("ghost", "db")
        registry._pending_db_permissions["ghost"] = {"rules": []}
        assert registry.unregister("ghost") is False
        assert registry.agent_policy_ready("ghost") is False
        assert "ghost" in registry._pending_db_permissions

    def test_unregister_does_not_create_capability_registry(self, registry):
        """unregister never creates the lazily built capability registry."""
        registry.register("dummy", _DummyBot)
        # FILL IN: if register() already created the attribute, remove it with
        #   vars(registry).pop("_capability_registry", None) so the assertion is about
        #   unregister alone — bounded by AC7
        assert registry.unregister("dummy") is True
        assert "_capability_registry" not in vars(registry)
```
And add this class directly below `class _DummyBot(AbstractBot):` and its docstring (line 26-27):
```python
class _PolicyBot(AbstractBot):
    """Bot class that declares one class-level policy source."""

    policy_rules = [{"action": "agent:resolve", "groups": ["security"]}]
```
**Why**: the `registry` fixture has no evaluator, so a declared policy stays outstanding, which is
the state the fix must clear. `_PolicyBot` mirrors `PolicyBot` of the stateful test file; it is
redefined here because test modules do not import from each other.

### FILL IN checklist
- [ ] `test_unregister.py::test_unregister_clears_pending_db_permissions` — the permissions value and the two precondition asserts; bounded by AC2
- [ ] `test_unregister.py::test_unregister_does_not_create_capability_registry` — whether the attribute must be removed before the call; bounded by AC7

---

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC4, AC5, AC7

- [ ] `unregister` removes the agent's capability entries, policy-source failures and pending DB permissions on the success path only
- [ ] `test_agent_registry_stateful.py` has no `xfail` marker and no unused import
- [ ] Four new tests exist in `TestUnregister` and pass
- [ ] `ruff check` is clean on the three files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/registry/test_unregister.py -q`
- `pytest packages/ai-parrot/tests/registry/test_agent_registry_stateful.py -q`

---

## Test Specification

The tests are the blueprint blocks above plus the two existing directed tests, which must pass
without their markers:

- `test_agent_registry_stateful.py::test_unregister_removes_roost_entry`
- `test_agent_registry_stateful.py::test_unregister_clears_policy_failure`
- `test_agent_registry_stateful.py::test_agent_registry_machine` (unchanged, must still pass)

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug registry-registry-fixes --feature-id FEAT-1105`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** — confirm every import and signature above before writing code;
   if anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/registry-registry-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6986 registry-registry-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6986
- Feature: registry-registry-fixes
- Implementation SHA: 54b1a8e0c04089128d76f9b6964afcf5885c2829
- Closed at (UTC): 2027-01-01T01:52:32+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 83s · Tokens: 87649 total |
