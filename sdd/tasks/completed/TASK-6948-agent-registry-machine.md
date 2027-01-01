# TASK-6948: Model AgentRegistry and isolate two unregister leaks

**Feature**: FEAT-1103 — Model-Based Stateful Testing with Hypothesis State Machines
**Spec**: `sdd/specs/stateful-test-hypothesis.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2–4h)
**Depends-on**: TASK-6946
**Assigned-to**: unassigned

---

## Context

§3 M3 — The public lifecycle and the two persistent side effects need independent verdicts. A successful unregister can leave capability or policy state behind.

---

## Scope

**Ladder**: R7 · reuses `AgentRegistry` — verified: `packages/ai-parrot/src/parrot/registry/registry.py:337`. No machine exists: Does NOT Exist `RuleBasedStateMachine` usage (query: `grep -rnE "RuleBasedStateMachine\|hypothesis\.stateful" packages tests scripts`) · est. ~150 LOC

- Test registry lifecycle and two separately marked cleanup regressions.

**NOT in scope**: Changes under `packages/*/src`, new dependencies beyond §7, or files outside the table.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/registry/test_agent_registry_stateful.py` | CREATE | Test registry lifecycle and two separately marked cleanup regressions |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports

```python
from __future__ import annotations
from pathlib import Path
from tempfile import mkdtemp
from types import ModuleType
from typing import Any, ClassVar, Final
import pytest
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test
from parrot.registry.registry import AgentRegistry
from parrot.bots.abstract import AbstractBot
from parrot.roost.directory import RoostAgentConfig
```

### Existing Signatures to Use

Use capability_registry.find_exact with the exact capability string. Inspect entry.metadata["agent_name"]. The constructor needs an explicit agents_dir to avoid writing in the checkout.

- `packages/ai-parrot/src/parrot/registry/registry.py:337` — `AgentRegistry`
- `packages/ai-parrot/src/parrot/registry/registry.py:376` — `AgentRegistry.__init__(self, agents_dir: Optional[Path]=None, *, extra_agent_dirs: Optional[Iterable[Path]]=None)`
- `packages/ai-parrot/src/parrot/registry/registry.py:721` — `AgentRegistry.register(self, name: str, factory: Type[AbstractBot], *, singleton: bool=False, tags: Optional[Iterable[str]]=None, priority: int=0, dependencies: Optional[List[str]]=None, replace: bool=False, at_startup: bool=False, startup_config: Optional[Dict[str, Any]]=None, bot_config: Optional['BotConfig']=None, roost: Optional[RoostAgentConfig]=None, **kwargs: Any) -> None`
- `packages/ai-parrot/src/parrot/registry/registry.py:822` — `AgentRegistry.unregister(self, name: str) -> bool`
- `packages/ai-parrot/src/parrot/registry/registry.py:819` — `AgentRegistry.has(self, name: str) -> bool`
- `packages/ai-parrot/src/parrot/registry/registry.py:1671` — `AgentRegistry.list_agents(self) -> List[BotMetadata]`
- `packages/ai-parrot/src/parrot/registry/registry.py:846` — `AgentRegistry.get_metadata(self, name: str) -> Optional[BotMetadata]`
- `packages/ai-parrot/src/parrot/registry/registry.py:1744` — `AgentRegistry.capability_registry(self) -> 'CapabilityRegistry'`
- `packages/ai-parrot/src/parrot/registry/registry.py:503` — `AgentRegistry.agent_policy_ready(self, name: str) -> bool`
- `packages/ai-parrot/src/parrot/registry/capabilities/registry.py:264` — `CapabilityRegistry.find_exact(self, query: str, *, resource_types: Optional[list[ResourceType]]=None, limit: int=10) -> list[CapabilityEntry]`
- `packages/ai-parrot/src/parrot/bots/abstract.py:466` — `AbstractBot`
- `packages/ai-parrot/src/parrot/roost/directory.py:28` — `RoostAgentConfig`

### Does NOT Exist

AgentRegistry.has_policy does not exist. Use agent_policy_ready for the policy regression. Avoid the module-level singleton.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/tests/registry/test_agent_registry_stateful.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.__init__",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.register",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.unregister",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.has",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.list_agents",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.get_metadata",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.capability_registry",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry.agent_policy_ready",
    "sym:packages/ai-parrot/src/parrot/registry/capabilities/registry.py#CapabilityRegistry.find_exact",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot",
    "sym:packages/ai-parrot/src/parrot/roost/directory.py#RoostAgentConfig"
  ]
}
```

---

## Implementation Notes

Consumes TASK-6946 machine_settings through stateful_support. Each registry gets a private directory under tmp_path.

Use the activated shared environment with worktree sources first on PYTHONPATH. Before pytest, unset HYPOTHESIS_PROFILE and PARROT_TEST_E2E and export HYPOTHESIS_STORAGE_DIRECTORY="$(mktemp -d /tmp/parrot-stateful.XXXXXXXX)". Use fresh external storage for each run. Keep logs under `artifacts/logs/` and leave existing caches untouched.

---

## Implementation Blueprint

### Steps (in order)

1. The production ledger record for both leaks is **`issue:6f13e42a0e90`** (already filed by the orchestrator in the shared ledger; it will not appear in `sdd/ledger/*.jsonl` of this checkout, so do not search for it or file another). Cite it in both xfail reasons. `issue:742ecec3f7fb` covers only the spec review.
2. Use a fresh directory per example because the constructor writes registry files. Never instantiate the bot classes.
3. Verify each precondition and successful removal using ordinary assertions before raising a specific private exception. This keeps fixture and setup errors visible.

### `packages/ai-parrot/tests/registry/test_agent_registry_stateful.py` (CREATE)

```python
"""Registry properties and independent unregister regressions."""
from __future__ import annotations
from pathlib import Path
from tempfile import mkdtemp
from types import ModuleType
from typing import Any, ClassVar, Final
import pytest
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test
from parrot.registry.registry import AgentRegistry
from parrot.bots.abstract import AbstractBot
from parrot.roost.directory import RoostAgentConfig

AGENT_NAMES: Final = ("a", "b", "c", "d")
ROOST_CAPABILITY: Final = "hr.people.read"

class PlainBotA(AbstractBot):
    """First factory identity."""

class PlainBotB(AbstractBot):
    """Second factory identity."""

class PolicyBot(AbstractBot):
    """Declare one policy source."""
    policy_rules: ClassVar[list[dict[str, Any]]] = [{"action": "agent:resolve", "groups": ["security"]}]

def make_agent_registry_machine(tmp_root: Path) -> type[RuleBasedStateMachine]:
    """Build a registry lifecycle machine."""
    class Machine(RuleBasedStateMachine):
        """Track name to bot class."""
        def __init__(self) -> None:
            """Isolate all files for one example."""
            super().__init__()
            self.registry = AgentRegistry(agents_dir=Path(mkdtemp(dir=tmp_root)))
            # FILL IN: AC7 snapshot names and factories from list_agents.

        @rule(name=st.sampled_from(AGENT_NAMES), factory=st.sampled_from((PlainBotA, PlainBotB)), replace=st.booleans())
        def register(self, name: str, factory: type[AbstractBot], replace: bool) -> None:
            """Apply conditional replacement."""
            # FILL IN: AC7 update only for replacement or absence.

        @rule(name=st.sampled_from(AGENT_NAMES))
        def unregister(self, name: str) -> None:
            """Check presence then discard."""
            # FILL IN: AC7 compare boolean and remove from the model.

        @invariant()
        def check_model(self) -> None:
            """Compare sorted listing, has and metadata factory identity."""
            # FILL IN: AC7 include absent names and require None for their metadata.
    return Machine

def test_agent_registry_machine(stateful_support: ModuleType, tmp_path: Path) -> None:
    """Run the ordinary lifecycle machine."""
    run_state_machine_as_test(make_agent_registry_machine(tmp_path), settings=stateful_support.machine_settings())

class _StaleRoostEntry(AssertionError):
    """The removed name persists in the capability index."""

class _StalePolicyFailure(AssertionError):
    """A policy failure persists after removal."""

@pytest.mark.xfail(strict=True, raises=_StaleRoostEntry, reason="FILL IN: AC8 production issue ID, stale roost entry")
def test_unregister_removes_roost_entry(tmp_path: Path) -> None:
    """Detect only a retained capability for the removed agent."""
    # FILL IN: AC8 PlainBotA, RoostAgentConfig(capabilities=[ROOST_CAPABILITY], categories=["hr"]).
    # Verify metadata["agent_name"] in find_exact before and inspect that same name after removal.

@pytest.mark.xfail(strict=True, raises=_StalePolicyFailure, reason="FILL IN: AC8 production issue ID, stale policy")
def test_unregister_clears_policy_failure(tmp_path: Path) -> None:
    """Detect only a retained policy failure."""
    # FILL IN: AC8 no evaluator or roost. Check readiness True then False with PolicyBot before removal.
```

**Why**: Strict exception-specific xfails expose each future fix as an independent XPASS and leave the generated machine unmarked.

### FILL IN checklist

- [ ] `packages/ai-parrot/tests/registry/test_agent_registry_stateful.py` — Test registry lifecycle and two separately marked cleanup regressions. Check the constraints above against AC1, AC7, AC8, AC14.

---

## Acceptance Criteria

Covers: AC1, AC7, AC8, AC14

- [ ] The unmarked machine runs in the core package with fresh registries, verifies replacement and compares factory identities on every step.
- [ ] Both directed tests use separate registries and assert registration, unregister(name) is True and absence through has(name).
- [ ] Only the same stale name or a still-false readiness check raises its corresponding private exception. Both strict reasons cite the production issue.
- [ ] Review statistics and timing with external storage under the gate profile.

## Validation Commands

- `pytest -q -rxX --hypothesis-show-statistics packages/ai-parrot/tests/registry/test_agent_registry_stateful.py`

---

## Test Specification

Expect one ordinary pass and two narrow xfails while both defects remain. A fixed side effect must produce its own strict XPASS. Unexpected exceptions, failed setup and ordinary assertion failures must remain red.

---

## Agent Instructions

Use the FEAT-1103 implementation worktree and check prerequisites in `sdd/tasks/index/stateful-test-hypothesis.json`. Reverify the contracts before editing. Complete every planning gap, run the focused checks and inspect the scoped diff. Use the SDD lifecycle to record validation evidence and finalize against the implementation commit.

---

## Completion Note

- Task: TASK-6948
- Feature: stateful-test-hypothesis
- Implementation SHA: 869a7de2f12dcbca81817f3cc190d89249621c01
- Closed at (UTC): 2026-12-31T20:09:45+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: haiku · Backend: native · Model: haiku · Attempts: 3 · Duration: 324s · Tokens: n/a |
