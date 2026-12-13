# TASK-6305: BasicAgent a2ui_authoring flag, lifecycle setup, and prompt bootstrap

**Feature**: FEAT-1002 — Catalog-driven A2UI authoring skill
**Spec**: `sdd/specs/a2ui-authoring-skill.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6304
**Assigned-to**: unassigned

---

## Context

Implements the Python activation and lifecycle portion of spec §3 Module 3 for FEAT-1002.
Opting into `BasicAgent(..., a2ui_authoring=True)` (inherited by `Agent` and `PandasAgent`
without changing their MRO) lazily installs one per-instance `A2UIAuthoringToolkit` and one
short literal prompt bootstrap (<=1,000 characters) during `configure()`, while keeping
disabled agents completely untouched and preserving existing output selection, skills, and
tenant views.

---

## Scope

**Ladder**: R7 · reuses `BasicAgent` configure `packages/ai-parrot/src/parrot/bots/agent.py:188`; toolkit registration `packages/ai-parrot/src/parrot/tools/manager.py:1294`; `PromptBuilder.add` `packages/ai-parrot/src/parrot/bots/prompts/builder.py:200`. Flag/setup absent (§6 N3). · est. ~70 Python lines

- Add class attribute `a2ui_authoring: bool = False` on `BasicAgent` in `packages/ai-parrot/src/parrot/bots/agent.py`.
- In `BasicAgent.__init__`, consume `a2ui_authoring` from `kwargs` (so it never leaks to `super().__init__` / provider kwargs), enforce strict `isinstance(value, bool)` (rejecting `"false"`, `1`, `None`, etc. with `ValueError`), allow explicit `a2ui_authoring=False` to override a subclass's `a2ui_authoring = True` default, and initialize instance tracking state (`self._a2ui_authoring_toolkit = None`).
- Add `async def _configure_a2ui_authoring(self) -> None` on `BasicAgent`:
  - Return immediately without importing `parrot_tools` when `self.a2ui_authoring` is `False` (validate strict `bool` if mutated after `__init__`).
  - Lazily import `A2UIAuthoringToolkit` from `parrot_tools.a2ui_authoring` (raising an actionable error if the optional satellite is missing; no auto-install).
  - Construct (passing `skill_max_tokens=getattr(self, "skill_max_tokens", None)`) and `await toolkit._ensure_open()` BEFORE mutating `tool_manager` or prompt state.
  - Preflight all four tool names (`a2ui_load_skill`, `a2ui_read_skill_asset`, `a2ui_describe_catalog`, `a2ui_validate_surface`) with `self.tool_manager.get_tool` so any collision fails atomically without partial registration.
  - Register via `self.tool_manager.register_toolkit(toolkit)`, retain `self._a2ui_authoring_toolkit`, and be independently idempotent across repeat configure / CLI-to-server transitions.
  - Add a short, literal, cacheable `REQUEST`-phase `PromptLayer(name="a2ui_authoring", ...)` (<=1,000 characters) via `self._prompt_builder.add(...)` when a builder exists; otherwise append the same constant bootstrap once to `self.system_prompt_template` preserving caller text.
- Update `BasicAgent.configure(self, app=None)` to check `if not self.configure_is_noop(app): await self._configure_a2ui_authoring()` BEFORE `await super().configure(app)` so both normal and streaming prompts see the tools and bootstrap, while preserving the post-super `configure_skipped` guard and existing configure steps.
- Create `packages/ai-parrot/tests/unit/bots/test_a2ui_authoring.py` covering flag precedence, strict bool validation, no provider-kwargs leakage, disabled isolation (zero toolkit imports/reads/tools/prompt changes), missing satellite/asset errors, atomic collision preflight, idempotence across repeat and CLI-to-server configures, normal and streaming prompt paths, `Agent` and `PandasAgent` end-to-end tool usage with a fake client, `SkillRegistryMixin` tenant coexistence, and legacy `system_prompt` preservation.

**NOT in scope**: Bundled skill assets (TASK-6303), `A2UIAuthoringToolkit` implementation (TASK-6304), wiki documentation page `wiki/outputs/a2ui-authoring-skill.md` (TASK-6306), adding `SkillRegistryMixin` to `Agent`, modifying `clients/base.py`, or adding `ai-parrot-tools` as a mandatory core dependency.

**Parallelism**: `parallel: true`. Depends on TASK-6304 (lazily imports `A2UIAuthoringToolkit` from `parrot_tools.a2ui_authoring` and awaits `_ensure_open` inside `BasicAgent._configure_a2ui_authoring`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/bots/agent.py` | MODIFY | Add `a2ui_authoring` flag, strict `__init__` validation, `_configure_a2ui_authoring`, and pre-super `configure` hook |
| `packages/ai-parrot/tests/unit/bots/test_a2ui_authoring.py` | CREATE | Unit and integration tests for flag semantics, isolation, error handling, idempotence, coexistence, and prompts |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `c7381f0626` on 2026-12-09.

### Verified Imports
```python
from parrot.bots.agent import Agent, BasicAgent  # verified: packages/ai-parrot/src/parrot/bots/agent.py:41,1585
from parrot.bots.data import PandasAgent  # verified: packages/ai-parrot/src/parrot/bots/data.py:491
from parrot.bots.prompts import LayerPriority, PromptBuilder, PromptLayer, RenderPhase  # verified: packages/ai-parrot/src/parrot/bots/prompts/__init__.py:15-28
from parrot.tools.manager import ToolManager  # verified: packages/ai-parrot/src/parrot/tools/manager.py:303
from parrot.models.outputs import OutputMode  # verified: packages/ai-parrot/src/parrot/models/outputs.py:23
# Prospective lazy import provided by TASK-6304 (enabled path only):
from parrot_tools.a2ui_authoring import A2UIAuthoringToolkit
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/bots/agent.py:41,87,110,188
class BasicAgent(AgentMemoryMixin, Chatbot, NotificationMixin):
    system_prompt_template: str = AGENT_PROMPT  # line 85
    def __init__(self, name: str = "Agent", ..., **kwargs): ...  # line 87
    # line 110: for memory_option in (...)
    async def configure(self, app=None) -> None: ...  # line 188

# packages/ai-parrot/src/parrot/bots/abstract.py:2496 (synchronous predicate)
def configure_is_noop(self, app=None) -> bool: ...

# packages/ai-parrot/src/parrot/bots/prompts/layers.py:39,55
class RenderPhase(str, Enum):
    CONFIGURE = "configure"
    REQUEST = "request"

@dataclass(frozen=True)
class PromptLayer:
    name: str
    priority: LayerPriority | int
    template: str
    phase: RenderPhase = RenderPhase.REQUEST
    condition: Optional[Callable[[Dict[str, Any]], bool]] = None
    required_vars: frozenset[str] = field(default_factory=frozenset)
    cacheable: Optional[bool] = field(default=None)
    literal: bool = False

# packages/ai-parrot/src/parrot/bots/prompts/builder.py:200
def add(self, layer: PromptLayer) -> PromptBuilder: ...  # adds or replaces by layer.name

# packages/ai-parrot/src/parrot/tools/manager.py:1294,1496
def register_toolkit(self, toolkit: Union[str, AbstractToolkit, type], **kwargs) -> List[AbstractTool]: ...
def get_tool(self, tool_name: str) -> Optional[Any]: ...
```

### Does NOT Exist
- ~~`BasicAgent.enable_a2ui` / `BasicAgent.a2ui_enabled`~~ — does not exist; the sole new setting is `a2ui_authoring: bool = False`.
- ~~`Agent._skill_file_registry`~~ — `Agent` does NOT inherit `SkillRegistryMixin`; do not assume `_skill_file_registry` exists on `BasicAgent` or `Agent`.
- ~~`ai-parrot-tools` top-level import in `packages/ai-parrot/src/parrot/bots/agent.py`~~ — forbidden (creates circular package dependency and breaks disabled-agent isolation); import `A2UIAuthoringToolkit` lazily inside `_configure_a2ui_authoring` only when `self.a2ui_authoring` is `True`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/bots/agent.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/unit/bots/test_a2ui_authoring.py",
      "action": "CREATE"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#BasicAgent",
    "sym:packages/ai-parrot/src/parrot/bots/agent.py#Agent",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent",
    "sym:packages/ai-parrot/src/parrot/bots/abstract.py#AbstractBot.configure_is_noop",
    "sym:packages/ai-parrot/src/parrot/bots/prompts/layers.py#PromptLayer",
    "sym:packages/ai-parrot/src/parrot/bots/prompts/layers.py#RenderPhase",
    "sym:packages/ai-parrot/src/parrot/bots/prompts/builder.py#PromptBuilder.add",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.get_tool",
    "sym:packages/ai-parrot/src/parrot/tools/manager.py#ToolManager.register_toolkit"
  ]
}
```

---

## Implementation Notes

- Keep the static bootstrap constant `<= 1,000` characters, literal (`literal=True`), `phase=RenderPhase.REQUEST`, and `cacheable=True` when added as `PromptLayer(name="a2ui_authoring", ...)` so `PromptBuilder.add` replaces by name idempotently and provider prompt caching remains effective.
- For legacy callers without `_prompt_builder` (e.g., explicit `system_prompt=...`), append the exact same constant once to `self.system_prompt_template` (checking `if _A2UI_AUTHORING_BOOTSTRAP not in self.system_prompt_template:`) so repeated configures or CLI-to-server transitions never duplicate it.
- Remember: in Python `isinstance(True, int)` is True, whereas `isinstance(1, bool)` is False. Validate with `type(value) is bool` / `isinstance(value, bool)` so `"false"`, `"true"`, `1`, `0`, and `None` all raise `ValueError`.
- Always check `self.configure_is_noop(app)` BEFORE calling `await self._configure_a2ui_authoring()` so a repeat `configure()` no-op does not re-run setup, while a CLI-to-server transition (`configure()` then `configure(app)`) reuses `self._a2ui_authoring_toolkit` cleanly without colliding with its own four registered tools.
- Run tests in worktree with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-visualizations/src`; format with `black` (120 cols) and lint with `ruff check`.
- No Delegation Contract is signed: collision recovery, CLI-to-server idempotence, and integration test fixtures (fake client, `SkillRegistryMixin` host) require implementation verification.

### References in Codebase
- `packages/ai-parrot/src/parrot/bots/agent.py:41-210` — `BasicAgent` attributes, `__init__`, and `configure`
- `packages/ai-parrot/src/parrot/bots/abstract.py:2496-2530` — `configure_is_noop` and `reconfigure` lifecycle contract
- `packages/ai-parrot/tests/unit/bots/test_data_a2ui_authoring_contract.py` — existing A2UI authoring contract tests

---

## Implementation Blueprint

### Steps (in order)
1. Add the `_A2UI_AUTHORING_BOOTSTRAP` constant and `BasicAgent.a2ui_authoring: bool = False` class attribute in `packages/ai-parrot/src/parrot/bots/agent.py` — *why*: expose the opt-in setting to `BasicAgent`, `Agent`, and `PandasAgent` without altering MRO.
2. Pop and strictly validate `a2ui_authoring` in `BasicAgent.__init__` — *why*: ensure kwargs override subclass defaults (including explicit `False`), reject non-booleans, and prevent leakage into provider kwargs.
3. Implement `BasicAgent._configure_a2ui_authoring` and call it before `await super().configure(app)` when `not self.configure_is_noop(app)` — *why*: install the toolkit and prompt bootstrap atomically before base prompt/tool finalization so both normal and streaming paths see them.
4. Create `packages/ai-parrot/tests/unit/bots/test_a2ui_authoring.py` — *why*: verify flag precedence, disabled isolation, error paths, idempotence, `SkillRegistryMixin` coexistence, legacy prompts, and end-to-end tool calls on `Agent` and `PandasAgent`.

### `packages/ai-parrot/src/parrot/bots/agent.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'class BasicAgent(AgentMemoryMixin, Chatbot, NotificationMixin):' packages/ai-parrot/src/parrot/bots/agent.py)
# AFTER — insert class attribute alongside `task_memory_runtime` inside `BasicAgent` (verified: packages/ai-parrot/src/parrot/bots/agent.py:41,63)
    a2ui_authoring: bool = False
```
```python
# occurrences: 1 (verified: grep -Fc '        for memory_option in (' packages/ai-parrot/src/parrot/bots/agent.py)
# AFTER — insert immediately before `        for memory_option in (` in `BasicAgent.__init__` (verified: packages/ai-parrot/src/parrot/bots/agent.py:110)
        if "a2ui_authoring" in kwargs:
            authoring_flag = kwargs.pop("a2ui_authoring")
        else:
            authoring_flag = self.a2ui_authoring
        if not isinstance(authoring_flag, bool):
            raise ValueError(
                f"a2ui_authoring must be a bool, got {type(authoring_flag).__name__}: {authoring_flag!r}"
            )
        self.a2ui_authoring = authoring_flag
        self._a2ui_authoring_toolkit: Optional[Any] = None
```
```python
# occurrences: 1 (verified: grep -Fc '    async def configure(self, app=None) -> None:' packages/ai-parrot/src/parrot/bots/agent.py)
# AFTER — update `BasicAgent.configure` and add `_configure_a2ui_authoring` right below it (verified: packages/ai-parrot/src/parrot/bots/agent.py:188)
    async def configure(self, app=None) -> None:
        if not self.configure_is_noop(app):
            await self._configure_a2ui_authoring()
        await super().configure(app)
        if self.configure_skipped:
            return
        # ... retain existing post-super configure lines unchanged ...

    async def _configure_a2ui_authoring(self) -> None:
        """Install the instance's read-only authoring toolkit and one short bootstrap when opted in.

        Missing dependency/assets, invalid flag or occupied names fail clearly; no auto-install,
        shared skill mutation or duplicate registration. Disabled instances return without imports.
        """
        # FILL IN: validate bool on self.a2ui_authoring; return immediately if False (no parrot_tools import);
        # if self._a2ui_authoring_toolkit is None, lazily import A2UIAuthoringToolkit (raising actionable
        # RuntimeError/ImportError when ai-parrot-tools is missing), construct with
        # skill_max_tokens=getattr(self, "skill_max_tokens", None), await toolkit._ensure_open(), preflight all
        # 4 tool names via self.tool_manager.get_tool (raise ValueError/RuntimeError before registering if any
        # collides), register via self.tool_manager.register_toolkit(toolkit), store self._a2ui_authoring_toolkit;
        # install <=1000-char literal cacheable REQUEST-phase PromptLayer(name="a2ui_authoring", ...) on
        # self._prompt_builder if present, else append the same constant once to self.system_prompt_template —
        # bounded by spec §2, §3 M3, AC1, AC2, AC9, AC10.
        raise NotImplementedError
```
**Why**: Keeps all changes inside `BasicAgent` (automatically covering `Agent` and `PandasAgent`), validates before any side effects, preserves disabled-agent zero-cost isolation, and respects `configure_is_noop` and `configure_skipped`.

### `packages/ai-parrot/tests/unit/bots/test_a2ui_authoring.py` (CREATE)
```python
"""Unit and integration tests for BasicAgent/Agent/PandasAgent a2ui_authoring activation."""
from __future__ import annotations

import sys
import pytest

from parrot.bots.agent import Agent, BasicAgent
from parrot.bots.data import PandasAgent
from parrot.bots.prompts import PromptBuilder


class TestA2UIAuthoringActivation:
    def test_flag_precedence_and_strict_bool(self) -> None:
        """Default false, subclass true, explicit false override, non-bool rejected, no provider kwargs leak."""
        # FILL IN: test default False, subclass default True, explicit False overriding subclass True,
        # non-bool values ("false", 1, None) raising ValueError, and kwargs not forwarded to client — bounded by AC1, AC2.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_disabled_isolation(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Disabled agents do not import parrot_tools.a2ui_authoring, register tools, or alter prompt."""
        # FILL IN: remove parrot_tools.a2ui_authoring from sys.modules / block import, configure Agent(llm=fake),
        # assert no import occurred, no a2ui_* tools registered, no a2ui_authoring layer/text — bounded by AC1, AC10.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_missing_satellite_and_atomic_collision_preflight(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Missing satellite or pre-occupied a2ui_* tool name fails cleanly with zero partial registration."""
        # FILL IN: simulate ImportError for parrot_tools.a2ui_authoring -> actionable error; pre-register one
        # conflicting tool (e.g. a2ui_describe_catalog) -> configure fails and none of the other 3 tools or
        # bootstrap are installed — bounded by AC9, AC10.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_enabled_agent_and_pandas_agent_prompts_idempotence_and_tools(self) -> None:
        """Enabled Agent/PandasAgent install 4 tools + <=1000-char bootstrap across normal/streaming and repeat configures."""
        # FILL IN: configure opted-in Agent and PandasAgent with fake client; verify repeat configure() and
        # CLI-to-server transition do not duplicate tools or bootstrap; inspect normal and streaming system prompts;
        # execute generated a2ui_load_skill, a2ui_describe_catalog, and a2ui_validate_surface on a packaged example —
        # bounded by AC1, AC2, AC3, AC9, AC10.
        raise NotImplementedError

    @pytest.mark.asyncio
    async def test_legacy_prompt_and_skill_registry_mixin_coexistence(self) -> None:
        """Legacy explicit system_prompt survives with one bootstrap; SkillRegistryMixin host keeps its tools/views."""
        # FILL IN: test Agent(system_prompt="Custom prompt.", a2ui_authoring=True) preserves caller text with
        # single bootstrap; test a host subclass mixing SkillRegistryMixin retains unprefixed skill tools,
        # existing registry, and tenant views alongside the 4 a2ui_* tools — bounded by AC9, AC10.
        raise NotImplementedError
```
**Why this shape**: Covers every M3 unit and integration requirement from spec §4 deterministically without live LLMs or external services.

### FILL IN checklist
- [ ] `agent.py::_A2UI_AUTHORING_BOOTSTRAP` — define constant <=1,000 characters telling the agent when to call `a2ui_load_skill`, `a2ui_describe_catalog`, and `a2ui_validate_surface`; bounded by spec §2 & AC2.
- [ ] `agent.py::BasicAgent._configure_a2ui_authoring` — lazy import, `_ensure_open`, atomic 4-name collision preflight, `register_toolkit`, idempotent reuse, and PromptBuilder / legacy template bootstrap; bounded by spec §3 M3, AC1, AC2, AC9, AC10.
- [ ] `test_a2ui_authoring.py` — complete all five test methods covering flag precedence, disabled isolation, missing satellite / collision failure, Agent + PandasAgent normal/streaming/idempotence, legacy prompt, and `SkillRegistryMixin` coexistence; bounded by spec §4 & AC1–AC3, AC9–AC10.

---

## Acceptance Criteria

- [ ] `BasicAgent`, `Agent`, and `PandasAgent` default `a2ui_authoring` to `False`; subclass `True` defaults work; explicit `a2ui_authoring=False` overrides subclass `True`; non-bool values raise `ValueError`; flag never leaks to provider kwargs (AC1, AC2).
- [ ] Disabled agents perform zero imports of `parrot_tools.a2ui_authoring`, read no skill assets, and add no tools or prompt text (AC1, AC10).
- [ ] Enabled agents install exactly four prefixed tools (`a2ui_load_skill`, `a2ui_read_skill_asset`, `a2ui_describe_catalog`, `a2ui_validate_surface`) and one `<=1,000`-character literal bootstrap reaching both normal and streaming prompts without changing `OutputMode` selection (AC2, AC10).
- [ ] Missing `ai-parrot-tools`, invalid/oversize bundles, or pre-existing tool-name collisions raise actionable errors without partially installing tools or prompt text (AC9, AC10).
- [ ] Repeat `configure()`, CLI-to-server transitions, explicit legacy `system_prompt`, and hosts with `SkillRegistryMixin` / tenant views work without duplicating tools/bootstrap or mutating existing registries (AC9).
- [ ] All tests pass, `ruff check` and `black --check` pass, and no unfinished placeholders remain (AC11).

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/bots/test_a2ui_authoring.py -q`

---

## Test Specification

See the scaffold in `packages/ai-parrot/tests/unit/bots/test_a2ui_authoring.py` above. Run with:
```bash
PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-tools/src:packages/ai-parrot-visualizations/src \
  pytest packages/ai-parrot/tests/unit/bots/test_a2ui_authoring.py -v
```
All tests use a deterministic fake client and real `ToolManager` with no live LLM or external services.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug a2ui-authoring-skill --feature-id FEAT-1002`)
2. **Read the spec** at `sdd/specs/a2ui-authoring-skill.spec.md` for full context
3. **Check dependencies** — confirm `TASK-6304` is `"done"` in `sdd/tasks/index/a2ui-authoring-skill.json`
4. **Verify the Codebase Contract** — confirm imports, signatures, and anchors in `agent.py` before editing
5. **Update status** in `sdd/tasks/index/a2ui-authoring-skill.json` → `"in-progress"` and commit only the index
6. **Implement** — start from the Implementation Blueprint blocks, complete every `# FILL IN:` marker, and leave zero placeholders
7. **Verify** — run the Validation Commands plus `black --check` and `ruff check`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6305 a2ui-authoring-skill verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6305
- Feature: a2ui-authoring-skill
- Implementation SHA: 12930315e11140750aa556203b33cc002f9df3a3
- Closed at (UTC): 2026-12-09T19:50:59+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 2 · Duration: 594s · Tokens: 7.0M in / 24k out |
