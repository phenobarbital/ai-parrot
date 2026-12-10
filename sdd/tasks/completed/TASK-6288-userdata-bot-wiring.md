# TASK-6288: Wire userdata through bot prompts and configuration

**Feature**: FEAT-999 — Session userdata Layer, UserToolkit and EmployeeToolkit
**Spec**: `sdd/specs/session-userdata-layer.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6285, TASK-6287
**Assigned-to**: unassigned

## Context

Implement spec §3 Module 4 for FEAT-999.


## Scope

**Ladder**: R6 · reuses `create_system_prompt` funnel (`abstract.py:4885`), FEAT-707 layer-ensure pattern (`abstract.py:4910-4921`), `_build_prompt` `**kwargs` passthrough (`abstract.py:2033`), `_apply_prompt_config` (manager.py:794, registry.py:884), `Chatbot._from_db` (`chatbot.py:173`) · est. ~55 LOC

Binding spec row:

| M4: Bot wiring + config entry points | R6 | `create_system_prompt` funnel (`abstract.py:4885`), FEAT-707 layer-ensure pattern (`abstract.py:4910-4921`), `_build_prompt` `**kwargs` passthrough (`abstract.py:2033`), `_apply_prompt_config` (manager.py:794, registry.py:884), `Chatbot._from_db` (`chatbot.py:173`) | G2, G3, AC3-AC8 | ctor kwarg, 1 resolution block, 6 one-line config reads | ~55 |

Wire programmatic userdata, DB JSONB, YAML PromptConfig and the prompt funnel. Keep existing user_context and legacy non-builder behavior. Extend the dependency-owned test file instead of introducing a CREATE target for this R6 module.

**NOT in scope**: unrelated refactors, new dependencies, new public APIs beyond the spec,
provider client changes, database migrations, or changes outside the file table.

**Parallelism**: `parallel: true`. Consumes USERDATA_LAYER from TASK-6285 and UserdataConfig/SessionProfileResolver/render_userdata from TASK-6287. Also serializes the test_userdata_layer.py writer after TASK-6285 creates it.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/abstract.py` | MODIFY | Make create_system_prompt the single request-resolution funnel. |
| `packages/ai-parrot/src/parrot/bots/base.py` | MODIFY | Forward trusted permissions before the later ambient binding occurs. |
| `packages/ai-parrot/src/parrot/bots/chatbot.py` | MODIFY | Read the existing JSONB prompt_config field on the core DB path. |
| `packages/ai-parrot/src/parrot/registry/registry.py` | MODIFY | Normalize YAML userdata before the builder-none early return. |
| `packages/ai-parrot-server/src/parrot/manager/manager.py` | MODIFY | Normalize DB userdata even when there are no layer mutations. |
| `packages/ai-parrot/tests/bots/prompts/test_userdata_layer.py` | MODIFY | prompt integration and all config entry points |

## Codebase Contract (Anti-Hallucination)

Verified against `c14e2b5b1b55376f1ecf09827718d2c36d799c36`. Imports supplied by dependencies are explicitly prospective,
not claims that those modules exist on the base branch. Reverify after dependencies land.

### Verified Imports

```python
from parrot.auth.session_profile import UserdataConfig, SessionProfileResolver, SessionProfile, render_userdata  # TASK-6287
from parrot.bots.prompts.layers import USERDATA_LAYER  # TASK-6285
from typing import Optional, Dict, Any
import pytest
from unittest.mock import AsyncMock
from parrot.auth.permission import PermissionContext, UserSession
from parrot.auth.userinfo import EmployeeProfile
from parrot.bots.abstract import AbstractBot
from parrot.registry.registry import AgentRegistry, PromptConfig
from parrot.manager.manager import BotManager
```

Standard-library imports are runtime built-ins; `pydantic` and `asyncdb` are already declared
in `packages/ai-parrot/pyproject.toml:54,137`; pytest is declared in root `pyproject.toml:64`.
Retain existing imports in MODIFY files unless this task explicitly removes their last use.

### Existing Signatures to Use

`abstract.py:4885`: async create_system_prompt(self, user_context="", vector_context="", kb_context="", pageindex_context="", metadata=None, memory_context=None, **kwargs); _build_prompt at 1982 merges **kwargs at 2033. `base.py:1934,2765`: ask/ask_stream prompt call sites. `chatbot.py:421`: custom_kbs DB load. `registry.py:243,884`: PromptConfig and static AgentRegistry._apply_prompt_config(bot, prompt_config). `manager.py:794`: static BotManager._apply_prompt_config(bot, prompt_config). `builder.py:200,242`: add(layer) and get(name); layer ensure pattern is abstract.py:4915-4920.

Verified symbol IDs:
- `sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.create_system_prompt`
- `sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.__init__`
- `sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask`
- `sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream`
- `sym:packages/ai-parrot/src/parrot/registry/registry.py#PromptConfig`
- `sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry._apply_prompt_config`
- `sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._apply_prompt_config`

### Does NOT Exist

- userdata_config and _session_profile_resolver do not exist on AbstractBot yet.
- PromptConfig.userdata does not yet exist; its skeleton is Optional[Dict[str, Any]], not an invented YAML bool API.
- No new DB column or migration is needed; prompt_config is existing JSONB.
- RequestContext.user_id and ask(user_id=) are not trusted profile selectors.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/abstract.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/base.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/bots/chatbot.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/registry/registry.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot-server/src/parrot/manager/manager.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/bots/prompts/test_userdata_layer.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.create_system_prompt",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.__init__",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask",
    "sym:packages/ai-parrot/src/parrot/bots/base.py#BaseBot.ask_stream",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#PromptConfig",
    "sym:packages/ai-parrot/src/parrot/registry/registry.py#AgentRegistry._apply_prompt_config",
    "sym:packages/ai-parrot-server/src/parrot/manager/manager.py#BotManager._apply_prompt_config"
  ]
}
```

## Implementation Notes

Use the shared virtualenv from the main checkout. In the implementation worktree set
`PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-server/src`
so tests import the worktree. Keep logs under `artifacts/logs/FEAT-999/`.
Use black (120 columns), ruff on changed Python files, strict type hints, Google docstrings,
and async I/O. Blueprint gaps are planning markers: remove all unfinished placeholders
from completed implementation files. Do not copy ellipses or FILL IN markers into a final commit.
No Delegation Contract is signed: the remaining test bodies and behavior checks need implementation judgment.

## Implementation Blueprint

### Steps (in order)

1. Add constructor state and explicit permission forwarding — because ambient permissions bind after prompt creation.
2. Ensure the layer only when enabled and render per request — because default prompts and cached prefixes must stay unchanged.
3. Apply DB/YAML coercion before early returns — because userdata is independent of remove/add/customize.
4. Append integration tests — because concurrent users, streaming and the off switch must use the same safe funnel.

### `packages/ai-parrot/src/parrot/bots/abstract.py` (MODIFY)

Anchor `        use_kb: bool = False,` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/bots/abstract.py:385` (literal line search; re-check before editing).

Anchor `        self.use_kb: bool = use_kb` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/bots/abstract.py:678` (literal line search; re-check before editing).

Anchor `            kwargs.pop("active_skill_body", None)` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/bots/abstract.py:4922` (literal line search; re-check before editing).

```python
# Add module imports from the Verified Imports below.
from parrot.auth.session_profile import UserdataConfig, SessionProfileResolver, render_userdata
from parrot.bots.prompts.layers import USERDATA_LAYER
# AFTER use_kb in AbstractBot.__init__ keyword parameters:
userdata: "UserdataConfig | dict | bool | None" = None,
# AFTER self.use_kb initialization:
self.userdata_config: UserdataConfig = UserdataConfig.coerce(userdata)
self._session_profile_resolver: SessionProfileResolver = SessionProfileResolver()
# AFTER kwargs.pop("active_skill_body", None), inside the builder branch:
permission_context = kwargs.pop("permission_context", None)
# FILL IN: enabled-only layer ensure, then resolve(permission_context,
# include_hierarchy=self.userdata_config.hierarchy); put rendered text or ""
# in kwargs["userdata"]. Never place a snapshot/text on self; AC3/4/6/7.
# Treat userdata as server-owned at this funnel: caller kwargs cannot replace it.
# Preserve the surrounding active-skill try/finally and legacy path.
```

**Why**: Make create_system_prompt the single request-resolution funnel.

### `packages/ai-parrot/src/parrot/bots/base.py` (MODIFY)

Anchor `                memory_context=memory_context or None,` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/bots/base.py:1939` (literal line search; re-check before editing).

Anchor `                memory_context=_routed_skill_context or None,` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/bots/base.py:2770` (literal line search; re-check before editing).

```python
# In ask's create_system_prompt call, AFTER memory_context=memory_context or None,:
permission_context=permission_context,
# In ask_stream's create_system_prompt call, AFTER memory_context=_routed_skill_context or None,:
permission_context=permission_context,
```

**Why**: Forward trusted permissions before the later ambient binding occurs.

### `packages/ai-parrot/src/parrot/bots/chatbot.py` (MODIFY)

Anchor `        self.custom_kbs = self._from_db(bot, "custom_kbs", default=[])` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/bots/chatbot.py:421` (literal line search; re-check before editing).

```python
# Add module import:
from parrot.auth.session_profile import UserdataConfig
# AFTER self.custom_kbs = self._from_db(bot, "custom_kbs", default=[]):
self.userdata_config = UserdataConfig.coerce(
    (self._from_db(bot, "prompt_config", default={}) or {}).get("userdata")
)
```

**Why**: Read the existing JSONB prompt_config field on the core DB path.

### `packages/ai-parrot/src/parrot/registry/registry.py` (MODIFY)

Anchor `    customize: Dict[str, Dict[str, Any]] = Field(default_factory=dict)` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/registry/registry.py:253` (literal line search; re-check before editing).

Anchor `        has_prompt_mutations = bool(prompt_config.remove or prompt_config.add or prompt_config.customize)` — occurrences: 1; verified at `packages/ai-parrot/src/parrot/registry/registry.py:897` (literal line search; re-check before editing).

```python
# Add module import:
from parrot.auth.session_profile import UserdataConfig
# AFTER customize in PromptConfig:
userdata: Optional[Dict[str, Any]] = None
# BEFORE has_prompt_mutations in AgentRegistry._apply_prompt_config:
if prompt_config.userdata is not None:
    bot.userdata_config = UserdataConfig.coerce(prompt_config.userdata)
```

**Why**: Normalize YAML userdata before the builder-none early return.

### `packages/ai-parrot-server/src/parrot/manager/manager.py` (MODIFY)

Anchor `        has_prompt_mutations = any(prompt_config.get(key) for key in ("remove", "add", "customize"))` — occurrences: 1; verified at `packages/ai-parrot-server/src/parrot/manager/manager.py:814` (literal line search; re-check before editing).

```python
# Add module import:
from parrot.auth.session_profile import UserdataConfig
# BEFORE has_prompt_mutations in BotManager._apply_prompt_config:
if "userdata" in prompt_config:
    bot.userdata_config = UserdataConfig.coerce(prompt_config["userdata"])
```

**Why**: Normalize DB userdata even when there are no layer mutations.

### `packages/ai-parrot/tests/bots/prompts/test_userdata_layer.py` (MODIFY)

Prospective anchor `def test_userdata_layer_condition() -> None:` — occurrences in dependency CREATE blueprint: 1. This file does not exist on the base branch. Reverify the actual anchor/count after TASK-6285 lands; do not treat the planned line number as source evidence.

```python
"""FEAT-999: prompt integration and all config entry points."""
import pytest
from unittest.mock import AsyncMock
from parrot.auth.permission import PermissionContext, UserSession
from parrot.auth.session_profile import SessionProfile, UserdataConfig
from parrot.auth.userinfo import EmployeeProfile
from parrot.bots.abstract import AbstractBot
from parrot.registry.registry import AgentRegistry, PromptConfig
from parrot.manager.manager import BotManager

@pytest.mark.asyncio
async def test_create_system_prompt_userdata() -> None:
    """Verify create system prompt userdata."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_ask_passes_permission_context() -> None:
    """Verify ask passes permission context."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError

@pytest.mark.asyncio
async def test_prompt_config_userdata_paths() -> None:
    """Verify prompt config userdata paths."""
    # FILL IN: arrange isolated fakes and assert the behavior in Test Specification.
    raise NotImplementedError
```

**Why**: prompt integration and all config entry points

### FILL IN checklist

- [ ] Complete enabled-only funnel logic and safe handling of server-owned userdata.
- [ ] Append integration tests and reverify the test anchor after TASK-6285 lands.

## Acceptance Criteria

- [ ] AC3/4: enabled requests show their own escaped userdata; concurrent users on one bot never mix.
- [ ] AC3: default/off prompt and static cache prefix remain byte-identical; enabled layer is added once.
- [ ] AC1: explicit permissions beat forged ask(user_id=); request-controlled userdata cannot replace trusted rendering.
- [ ] AC6/7: absent profile/backend failures do not fail ask; hierarchy failure retains profile fields.
- [ ] AC8: programmatic True/dict/False, core DB, manager DB and YAML dictionary configuration work.
- [ ] Both ask and ask_stream forward permission_context; no permissions object reaches prompt interpolation.
- [ ] Complete every declared file; no unfinished placeholders; changed Python passes black/ruff.

## Validation Commands

- `pytest packages/ai-parrot/tests/bots/prompts/test_userdata_layer.py packages/ai-parrot/tests/unit/bots/test_memory_key_id.py -q`

## Test Specification

Append to TASK-6285 tests without replacing its layer tests. Mock the resolver and LLM/backend calls; exercise disabled/default byte identity, enabled request rendering, hierarchy failure, two concurrent users, repeat calls without duplicate layers, explicit permission forwarding for ask and ask_stream, and all four configuration paths. Use the existing test_memory_key_id regression as a read-only check. Keep server imports in tests requiring the installed server package; do not skip required config assertions silently.

## Agent Instructions

1. Use `$sdd-start TASK-6288` and the FEAT-999 feature worktree; do not implement on `dev`.
2. Read the spec, confirm dependencies are done, and reverify the Codebase Contract and anchors.
3. Implement only the declared paths, completing the bounded blueprint gaps.
4. Run the Validation Commands and applicable formatting/lint checks; retain test evidence.
5. Commit scoped implementation changes, then use `parrot sdd task finalize` with real
   TaskCompletionEvidence and the implementation HEAD. The finalizer owns the Completion Note
   and active-to-completed move; do not manually move the task or fabricate verification.

## Completion Note


- Task: TASK-6288
- Feature: session-userdata-layer
- Implementation SHA: cba21d26d63d3c7c082020e66ceb82155a0954f3
- Closed at (UTC): 2026-12-09T17:43:10+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 375.6s · Tokens: 3955k/16k (attempt ended salvaged; delivery verified complete) |
