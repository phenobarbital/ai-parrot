# TASK-6586: Per-agent REPL pool settings for PandasAgent

**Feature**: FEAT-1046 — REPL worker pool lifecycle and session isolation
**Spec**: `sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6581
**Assigned-to**: unassigned

---

## Context

Spec §2 **B** ("Agent attributes"), §3 **Module 4**, AC2. Today the four REPL pool keys are process-global
(`PYTHON_REPL_MAX_WORKERS`, `PYTHON_REPL_PREWARM_WORKERS`, `PYTHON_REPL_IDLE_TTL_SECONDS` in `conf.py`). Resolved
decision U4: agents override them through class attributes / constructor kwargs. This task adds
`PYTHON_REPL_POOL_SCOPE` (default `"turn"`), the five `PandasAgent` attributes, precedence resolution with validation and
startup provenance logging, and passes the effective `WorkerConfig` to the agent's `PythonPandasTool`. The registry
(TASK-6587) reads the resolved scope/config to register `agent`-scoped agents.

---

## Scope

**Ladder**: M4 · R7 · reuses `default_worker_config()` (`pythonrepl.py:112`) and the FEAT-931 kwargs-before-super pattern · est. ~45 of M4's 180 LOC

- `conf.py`: `PYTHON_REPL_POOL_SCOPE = config.get("PYTHON_REPL_POOL_SCOPE", fallback="turn")` below the three existing keys.
- `PandasAgent` class attributes (spec §3 M4 skeleton): `repl_pool_scope: Optional[Literal["turn", "agent"]] = None`,
  `repl_max_workers: Optional[int] = None`, `repl_idle_ttl_seconds: Optional[int] = None`,
  `repl_prewarm_workers: Optional[int] = None`, `enable_repl_retirement_tool: bool = False`.
- Read the same five names from the existing `**kwargs` ("Use existing PandasAgent kwargs") BEFORE `super().__init__()`
  (it calls `_get_default_tools()` at :690). Precedence by presence (`is not None` — zero is a real value): explicit kwarg,
  then class attribute, then global conf. Reject unknown scope, negative counts and nonpositive TTL with `ValueError`
  naming the setting. Keep resolution in a private classmethod `_resolve_repl_settings(kwargs)` so tests need no LLM client.
- Store `self._repl_pool_scope`, `self._repl_worker_config` (`default_worker_config().model_copy(update=...)` — retains the
  standalone defaults for every field not overridden), `self._repl_settings_source` (field → `"kwarg" | "class" | "global"`)
  and `self._enable_repl_retirement_tool`; log effective values and their source at INFO once.
- Pass `worker_config=self._repl_worker_config` to the `PythonPandasTool(...)` built in `_get_default_tools()` (its
  executor auto-sizing already derives from the config). The process cap stays the GLOBAL setting (TASK-6584).

**NOT in scope**: registering with the registry (TASK-6587); clamping shared spares to one (TASK-6585, at register time);
the retirement tool itself (TASK-6591).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/conf.py` | MODIFY | `PYTHON_REPL_POOL_SCOPE` |
| `packages/ai-parrot/src/parrot/bots/data.py` | MODIFY | Class attributes, kwargs resolution, validation, provenance, effective config to the tool |
| `packages/ai-parrot/tests/unit/test_startup_memory_settings.py` | MODIFY | Precedence incl. zero, invalid values, provenance, default scope |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from typing import Any, AsyncIterator, ClassVar, Iterator, List, Dict, Sequence, Tuple, Union, Optional  # data.py:7 — ADD Literal
from ..tools.pythonrepl import resolve_execution_mode     # data.py:34 — extend to: resolve_execution_mode, default_worker_config
from parrot import conf                                    # test file already imports it (test_startup_memory_settings.py)
from parrot.tools.repl_worker.protocol import WorkerConfig # test file already imports it
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/conf.py
PYTHON_REPL_MAX_WORKERS = config.getint("PYTHON_REPL_MAX_WORKERS", fallback=0)      # :438
PYTHON_REPL_PREWARM_WORKERS = config.getint("PYTHON_REPL_PREWARM_WORKERS", fallback=2)  # :439
PYTHON_REPL_IDLE_TTL_SECONDS = config.getint("PYTHON_REPL_IDLE_TTL_SECONDS", fallback=1800)  # :440
# packages/ai-parrot/src/parrot/tools/pythonrepl.py
def default_worker_config() -> "WorkerConfig":   # :112 — validates the three globals, raises ValueError naming them
# packages/ai-parrot/src/parrot/bots/data.py
class PandasAgent(IntentRouterMixin, BasicAgent):                 # :522
    dataset_router_timeout: float = 3.0                           # :545  (insert attributes below)
    def __init__(self, ..., python_repl_executor_max_workers: Optional[int] = None, ..., **kwargs):  # :563, kwarg :581
        cls = type(self)   # FEAT-931 block starts :638
        self._python_repl_executor_max_workers = python_repl_executor_max_workers   # :656
        super().__init__(...)                                     # :690 — calls _get_default_tools()
    def _get_default_tools(self, tools: list = None, use_tools: bool = True) -> List[AbstractTool]:  # :1301
            executor_max_workers=self._python_repl_executor_max_workers,   # :1324 (PythonPandasTool kwargs)
# test anchor: test_startup_memory_settings.py:145 def test_repl_tool_uses_the_worker_settings(monkeypatch):
```

### Does NOT Exist
- ~~`PYTHON_REPL_POOL_SCOPE`~~ — `rg 'PYTHON_REPL_POOL_SCOPE' packages/*/src` returned nothing (spec §6); created here
- ~~`PandasAgent.repl_pool_scope`~~ and the other four attributes — created here
- ~~a per-agent process cap~~ — the process cap is global only (spec §2 B)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/conf.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/bots/data.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/unit/test_startup_memory_settings.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent.__init__",
    "sym:packages/ai-parrot/src/parrot/bots/data.py#PandasAgent._get_default_tools"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Presence, not truthiness: `repl_prewarm_workers=0` as a kwarg beats a class attribute of 2 (AC2 "precedence including zero").
- Never log user or session identifiers; the provenance line names only the agent and the settings.
- Pop the five names from `kwargs` so they do not reach `BasicAgent.__init__`.

---

## Implementation Blueprint

### Steps (in order)
1. Add the conf key — *why*: global default `turn` keeps A unless opted in.
2. Add class attributes and `_resolve_repl_settings` — *why*: testable precedence without constructing an agent.
3. Call it in the FEAT-931 block before `super().__init__` — *why*: `_get_default_tools` needs the config.
4. Pass `worker_config` to the tool; log provenance — *why*: spec "Log effective values and source at startup".

### `packages/ai-parrot/src/parrot/conf.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'PYTHON_REPL_IDLE_TTL_SECONDS = config.getint("PYTHON_REPL_IDLE_TTL_SECONDS", fallback=1800)' conf.py) — :440
# AFTER — insert below that line
#: FEAT-1046: "turn" (private pool per turn, default) or "agent" (registry-shared, opt-in per agent).
PYTHON_REPL_POOL_SCOPE = config.get("PYTHON_REPL_POOL_SCOPE", fallback="turn")
```

### `packages/ai-parrot/src/parrot/bots/data.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc '    dataset_router_timeout: float = 3.0' data.py) — :545 ; AFTER
    # FEAT-1046: REPL pool settings; kwargs override these, which override parrot.conf (by presence).
    repl_pool_scope: Optional[Literal["turn", "agent"]] = None
    repl_max_workers: Optional[int] = None
    repl_idle_ttl_seconds: Optional[int] = None
    repl_prewarm_workers: Optional[int] = None
    enable_repl_retirement_tool: bool = False

    @classmethod
    def _resolve_repl_settings(cls, kwargs: Dict[str, Any]) -> Tuple[str, "WorkerConfig", Dict[str, str], bool]:
        """Pop the REPL settings from kwargs and resolve each: kwarg, then class attribute, then global conf."""
        # FILL IN: for each of the four settings pick the first present (is not None) value and its source;
        #          validate (scope in {"turn","agent"}, counts >= 0, ttl > 0) raising ValueError naming the setting;
        #          config = default_worker_config().model_copy(update={...only overridden fields...});
        #          enable flag: kwarg if present else class attribute — bounded by spec §2 B, AC2
        raise NotImplementedError
```
```python
# occurrences: 1 (verified: grep -Fc '        self._python_repl_executor_max_workers = python_repl_executor_max_workers' data.py) — :656 ; AFTER
        (
            self._repl_pool_scope,
            self._repl_worker_config,
            self._repl_settings_source,
            self._enable_repl_retirement_tool,
        ) = type(self)._resolve_repl_settings(kwargs)
        # FILL IN: one INFO log line with the effective values and their sources (no identities)
# occurrences: 1 (verified: grep -Fc '            executor_max_workers=self._python_repl_executor_max_workers,' data.py) — :1324 ; AFTER
            worker_config=self._repl_worker_config,
```
**Why**: the kwargs route is the one the spec declares ("Use existing PandasAgent kwargs"); a classmethod keeps the
precedence testable without an LLM client.

### `packages/ai-parrot/tests/unit/test_startup_memory_settings.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'def test_repl_tool_uses_the_worker_settings(monkeypatch):' test_startup_memory_settings.py) — :145 ; add below the parametrized invalid-settings test
def test_pool_scope_defaults_to_turn(): ...                                   # FILL IN
def test_agent_repl_precedence_including_zero(monkeypatch): ...               # FILL IN: kwarg 0 > class 2 > global
@pytest.mark.parametrize("name,value", [("repl_pool_scope", "process"), ("repl_max_workers", -1),
                                        ("repl_prewarm_workers", -1), ("repl_idle_ttl_seconds", 0)])
def test_invalid_agent_repl_settings_are_rejected(name, value): ...           # FILL IN
def test_resolution_reports_provenance(monkeypatch): ...                      # FILL IN
```

### FILL IN checklist
- [ ] `_resolve_repl_settings` body — AC2
- [ ] provenance log — spec §2 B
- [ ] four tests

---

## Acceptance Criteria

- [ ] `conf.PYTHON_REPL_POOL_SCOPE == "turn"` by default.
- [ ] Precedence kwarg > class attribute > global, by presence (zero honoured); invalid values raise `ValueError` naming the setting.
- [ ] The agent's `PythonPandasTool` receives the effective `WorkerConfig`; untouched fields keep the standalone defaults.
- [ ] Effective values and their sources are logged once at startup; no identities in the log.
- [ ] Existing settings tests pass; `ruff check` clean.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/unit/test_startup_memory_settings.py -q`

---

## Test Specification

See the blueprint. Call `PandasAgent._resolve_repl_settings(...)` (and a subclass with class attributes) directly.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `dev`
   (`parrot sdd worktree ensure --slug repl-worker-pool-lifecycle-redesign --feature-id FEAT-1046 --spec sdd/specs/repl-worker-pool-lifecycle-redesign.spec.md --index sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`).
   Run every test with `PYTHONPATH=packages/ai-parrot/src` — the shared venv otherwise imports the main checkout.
2. **Read the spec** for full context (§2 Overview, the module section named in Context, §5 ACs).
3. **Check dependencies** — `TASK-6581` must be `"done"` in `sdd/tasks/index/repl-worker-pool-lifecycle-redesign.json`.
4. **Verify the Codebase Contract** before writing code; if an anchor moved, update this file first.
5. **Update status** → `"in-progress"` (set `started_at`) and commit only the index file.
6. **Implement** from the Implementation Blueprint; complete every `# FILL IN:` and never change a signature or path it fixes.
7. **Verify** — run the Validation Commands.
8. **Commit the code** — stage only the files listed above (never `git add .` / `-A`).
9. **Close the task** with `parrot sdd task close TASK-6586 repl-worker-pool-lifecycle-redesign verified` (from a worktree, `close_task.sh` if that command targets the main checkout).
10. **Fill in the Completion Note**, then commit the staged SDD state.

---

## Completion Note


- Task: TASK-6586
- Feature: repl-worker-pool-lifecycle-redesign
- Implementation SHA: 5058a366fda9292c981930d7a384d030cc4a52d6
- Closed at (UTC): 2026-12-19T04:11:05+00:00
- Fix commits: 5058a366fda9292c981930d7a384d030cc4a52d6

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 291.2s · Tokens: n/a |
