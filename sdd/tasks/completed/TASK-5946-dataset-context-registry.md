# TASK-5946: Dataset context registry in the DatasetManager config

**Feature**: FEAT-949 — Dataset context profiles for AgentTalk
**Spec**: `sdd/specs/agenttalk-dataset-context-profiles.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 1. A *dataset context* (`verizon`, `pokemon`) is declared on the server, in the agent's
`dataset_manager` toolkit configuration, as a list of FEAT-593 datasource descriptors (G1). This task adds
the `contexts` field to `DatasetManagerConfig`, carries the mapping to the agent's own `DatasetManager`
at bot build time, and fixes the Studio secret split so a `dsn` / `credentials` inside a context is
vaulted like one in `datasources` (AC 11). Every later task reads `DatasetManager.contexts`.

---

## Scope

**Ladder**: R6 · reuses `DatasetManagerConfig.datasources` (`config.py:140`), `_register_dataset_manager`
(`interfaces/tools.py:334`), `DatasetManager.__init__` (`tool.py:741`), `secret_paths`
(`config_schema.py:169`) · est. 40 LOC

- Add `CONTEXT_NAME_PATTERN` and `DatasetManagerConfig.contexts: dict[str, list[DatasourceSpec]]` with a
  validator (context name pattern; no duplicate datasource names inside one context).
- Add the `contexts` keyword to `DatasetManager.__init__`, stored as `self.contexts` (never replayed).
- In `ToolInterface._register_dataset_manager`, pop `contexts` from `params` and assign it to the bot's
  `DatasetManager` — reused and newly built instance alike.
- In `secret_paths.walk_object`, fall back to the node's `additionalProperties` schema for a key that is
  not a declared property.
- Create `test_dataset_contexts.py` with the M1 unit tests.

**NOT in scope**: request models (TASK-5947), session handling (TASK-5948), HTTP handlers
(TASK-5949, TASK-5950), the name-based `_named_secret_paths` in the Studio storage models.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py` | MODIFY | `CONTEXT_NAME_PATTERN`, `contexts` field, `_validate_contexts` |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `contexts` constructor keyword → `self.contexts` |
| `packages/ai-parrot/src/parrot/interfaces/tools.py` | MODIFY | pop `contexts`, assign to the bot's DatasetManager |
| `packages/ai-parrot/src/parrot/tools/config_schema.py` | MODIFY | `additionalProperties` fallback in `secret_paths.walk_object` |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_contexts.py` | CREATE | M1 unit tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

### Verified Imports
```python
import re  # stdlib
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator  # config.py:8
from parrot.tools.dataset_manager import DatasetManager  # tools/dataset_manager/__init__.py:12
from parrot.tools.dataset_manager.config import DatasetManagerConfig, DatasourceSpec  # config.py:115, :131
from parrot.tools.config_schema import secret_paths  # config_schema.py:169
from parrot.interfaces.tools import ToolInterface  # interfaces/tools.py:24
from parrot.tools.manager import ToolManager  # used by tests/interfaces/test_apply_tooling_specs.py:8
from parrot.tools.spec import ToolkitSpec  # tools/spec.py:21
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/tools/dataset_manager/config.py
FILE_SUFFIXES = (".csv", ".xls", ".xlsx", ".xlsm", ".xlsb", ".parquet")  # :11
class _DatasourceBase(BaseModel):            # :14 — extra="forbid"; name: str; description; metadata; is_active: bool = True
DatasourceSpec = Annotated[Union[...], Field(discriminator="kind")]  # :115
class DatasetManagerConfig(BaseModel):       # :131 — model_config = ConfigDict(extra="forbid")
    datasources: list[DatasourceSpec] = Field(default_factory=list)  # :140
    @model_validator(mode="after")
    def _validate_unique_names(self) -> "DatasetManagerConfig":      # :143 — pattern to mirror

# packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py
class DatasetManager(AbstractToolkit):
    config_model = DatasetManagerConfig      # :690
    def __init__(self, df_prefix: str = "df", generate_guide: bool = True,
                 include_summary_stats: bool = False, auto_detect_types: bool = True,
                 policy_guard=None, dataplane_guard=None, usage_rules: Optional[str] = None,
                 expose_admin_tools: bool = False, **kwargs):  # :741-752; anchor :750
        ...
        self._usage_rules: Optional[str] = usage_rules         # :760
    @classmethod config_schema(cls, slug) -> dict  # toolkit.py:742 — envelope {slug, class_name, source, schema}
# typing names already imported in tool.py:19: Dict, List, Optional, Any

# packages/ai-parrot/src/parrot/interfaces/tools.py
class ToolInterface:                                            # :24
    async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:  # :331
        registered: list[str] = []                              # :333
        datasources = params.pop("datasources", [])             # :334
        existing = getattr(self, "_dataset_manager", None)      # :335
        if isinstance(existing, DatasetManager):                # :336
            dataset_manager = existing
        else:                                                   # builds via self.tool_manager.build_toolkit(...)
            ...
            self._dataset_manager = dataset_manager             # :343
            registered.extend(tool.name for tool in tools)
        await dataset_manager.replay_datasources(datasources)   # :345
        return registered

# packages/ai-parrot/src/parrot/tools/config_schema.py
def secret_paths(schema: dict[str, Any], params: dict[str, Any]) -> list[str]:  # :169
    def walk_object(node, value, path, results) -> None:        # :200
        node = resolve(node)
        if not isinstance(value, dict): return
        properties = node.get("properties", {})                  # :204
        for key, item_value in value.items():
            prop_schema = properties.get(key)                    # :206  ← anchor
            if prop_schema is None:                              # :207
                continue                                         # :208
            new_path = f"{path}.{key}" if path else key          # :209
            walk_value(prop_schema, item_value, new_path, results)
```

Pydantic renders `dict[str, list[DatasourceSpec]]` as
`{"type": "object", "additionalProperties": {"type": "array", "items": {"oneOf": [...], "discriminator": ...}}}`
(verified 2026-12-03). With the fallback, `secret_paths` returns
`['datasources.0.dsn', 'contexts.vz.0.dsn', 'contexts.vz.0.credentials']` for a table descriptor with
`dsn` and `credentials` under context `vz` (verified with a scratch patch).

### Does NOT Exist
- ~~`DatasetManagerConfig.contexts`~~, ~~`DatasetManager.contexts`~~, ~~`CONTEXT_NAME_PATTERN`~~ — created here
- ~~`DatasetManager.set_contexts()` / `load_context()`~~ — no such API; `contexts` is a plain attribute
- ~~`PandasAgent.dataset_contexts`~~ — the mapping lives on the agent's `DatasetManager`
- ~~a `contexts` replay at build time~~ — `_register_dataset_manager` must NOT replay contexts
- ~~`additionalProperties` handling anywhere in `secret_paths`~~ — absent before this task (`grep -n additionalProperties config_schema.py` is empty)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/tools/dataset_manager/config.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/interfaces/tools.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/tools/config_schema.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/tools/dataset_manager/test_dataset_contexts.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#DatasetManagerConfig",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py#DatasetManagerConfig._validate_unique_names",
    "sym:packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py#DatasetManager.__init__",
    "sym:packages/ai-parrot/src/parrot/interfaces/tools.py#ToolInterface._register_dataset_manager",
    "sym:packages/ai-parrot/src/parrot/tools/config_schema.py#secret_paths"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `DatasetManagerConfig` keeps `extra="forbid"`; adding the field is what lets Studio accept `contexts`
  (`handlers/studio/tooling_store.py:114-116` validates stored params with `config_model(**masked)`).
- Context names start with a letter: the vault's dotted paths read an all-digit segment as a list index
  (`tooling_store.py:53` `_pop_dotted`). Names can never contain `.`.
- A datasource name may repeat across contexts and may repeat a base `datasources` name — each context gets
  its own `DatasetManager` later.
- `self.contexts` is a plain dict copy: `dict(contexts or {})`.

### References in Codebase
- `tests/interfaces/test_apply_tooling_specs.py:47-64` — `_Bot(ToolInterface)` harness with a real `ToolManager`
- `tests/tools/dataset_manager/test_replay_datasources.py:204` — `DatasetManager.config_schema("dataset_manager")`

---

## Implementation Blueprint

### Steps (in order)
1. Add `CONTEXT_NAME_PATTERN`, the `contexts` field and `_validate_contexts` to `config.py` — *why*: the
   field is the registry (G1) and the pattern is shared by TASK-5947/5949/5950.
2. Add the `contexts` ctor keyword in `tool.py` — *why*: `_register_dataset_manager` and the session layer
   read the mapping from the agent's own `DatasetManager`.
3. Pop and assign `contexts` in `interfaces/tools.py` before `_filter_ctor_params` sees the params — *why*:
   the reused-instance path never calls the constructor, so assignment must happen after both branches.
4. Add the `additionalProperties` fallback in `config_schema.py` — *why*: AC 11; without it the Studio
   tooling store persists a context `dsn` in clear.
5. Write the tests, run `ruff check --fix` on the touched files and the Validation Commands.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'FILE_SUFFIXES = (' config.py)
# AFTER — insert below `FILE_SUFFIXES = (".csv", ".xls", ".xlsx", ".xlsm", ".xlsb", ".parquet")` (verified: config.py:11)
# A dataset context name: lowercase, starts with a letter (vault dotted paths read digits as list indexes).
CONTEXT_NAME_PATTERN = r"^[a-z][a-z0-9_-]{0,63}$"
```
```python
# occurrences: 1 (verified: grep -c 'datasources: list\[DatasourceSpec\] = Field(default_factory=list)' config.py)
# AFTER — insert below `    datasources: list[DatasourceSpec] = Field(default_factory=list)` (verified: config.py:140)
    # FEAT-949: named dataset contexts; each is activated per user session, never replayed at build time.
    contexts: dict[str, list[DatasourceSpec]] = Field(default_factory=dict)
```
```python
# occurrences: 1 — add a second validator AFTER the body of `_validate_unique_names` (config.py:143-150)
    @model_validator(mode="after")
    def _validate_contexts(self) -> "DatasetManagerConfig":
        """Reject a context name outside CONTEXT_NAME_PATTERN and duplicate datasource names inside one context.

        Names may repeat across contexts and may repeat a base ``datasources`` name.

        Raises:
            ValueError: on the first invalid context name, or on duplicates inside one context.
        """
        # FILL IN: for each (name, sources) — re.fullmatch(CONTEXT_NAME_PATTERN, name) or raise ValueError
        #   naming the context; count source.name inside `sources` like _validate_unique_names does and raise
        #   ValueError(f"Duplicate datasource name(s) in context '{name}': ...") — bounded by AC 1
        return self
```
Add `import re` at the top of the module (stdlib, below `from __future__ import annotations`).
**Why this shape**: mirrors `_validate_unique_names` so errors read the same way in Agent Studio; the
pattern constant is public because three later tasks validate client input against it.

### `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        expose_admin_tools: bool = False,' tool.py)
# AFTER — insert below `        expose_admin_tools: bool = False,` (verified: tool.py:750)
        contexts: Optional[Dict[str, List[Any]]] = None,
```
```python
# occurrences: 1 (verified: grep -c '        self._usage_rules: Optional\[str\] = usage_rules' tool.py)
# AFTER — insert below `        self._usage_rules: Optional[str] = usage_rules` (verified: tool.py:760)
        # FEAT-949: context name -> datasource descriptors (models or dicts); activated per session by the
        # server, never replayed by the constructor.
        self.contexts: Dict[str, List[Any]] = dict(contexts or {})
```
Also add one `contexts:` line to the constructor docstring's Args section, next to `expose_admin_tools`.
**Why**: the keyword makes Studio's `DatasetManager(**params)` (`studio/toolkits.py:418`) accept the field too.

### `packages/ai-parrot/src/parrot/interfaces/tools.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'datasources = params.pop("datasources", \[\])' interfaces/tools.py)
# AFTER — insert below `        datasources = params.pop("datasources", [])` (verified: tools.py:334)
        contexts = params.pop("contexts", None) or {}
```
```python
# occurrences: 1 (verified: grep -c '        await dataset_manager.replay_datasources(datasources)' interfaces/tools.py)
# BEFORE — insert above `        await dataset_manager.replay_datasources(datasources)` (verified: tools.py:345)
        dataset_manager.contexts = dict(contexts)  # FEAT-949: activated per user session, not replayed here
```
Update the method docstring: "Build (or reuse) the bot's DatasetManager, replay its datasources and attach
its dataset contexts."
**Why**: popping before `_filter_ctor_params` keeps the existing "dropped unknown constructor params"
warning quiet and covers the reused-instance branch, which never calls the constructor.

### `packages/ai-parrot/src/parrot/tools/config_schema.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '            prop_schema = properties.get(key)' config_schema.py)
# REPLACE lines 206-208 (`prop_schema = properties.get(key)` / `if prop_schema is None:` / `continue`):
            prop_schema = properties.get(key)
            if prop_schema is None:
                # A dict-valued field (``dict[str, X]``) declares its value schema as additionalProperties.
                extra = node.get("additionalProperties")
                if not isinstance(extra, dict):
                    continue
                prop_schema = extra
```
**Why**: one branch at the existing walker; every consumer (`tooling_store.py:106/157`,
`toolkit_overrides.py:201`, `studio/storage/models.py:209`) gains it without changes.

### `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_contexts.py` (CREATE)
```python
"""FEAT-949 — dataset context registry (config, DatasetManager, registration, secret split)."""
from __future__ import annotations

import logging
from unittest.mock import AsyncMock

import pytest
from pydantic import ValidationError

from parrot.interfaces.tools import ToolInterface
from parrot.tools.config_schema import secret_paths
from parrot.tools.dataset_manager import DatasetManager
from parrot.tools.dataset_manager.config import DatasetManagerConfig
from parrot.tools.manager import ToolManager
from parrot.tools.spec import ToolkitSpec

CONTEXTS = {
    "verizon": [{"kind": "query_slug", "name": "vz_sales", "slug": "vz_sales_daily"}],
    "pokemon": [{"kind": "query_slug", "name": "vz_sales", "slug": "pk_sales_daily"}],
}


class _Bot(ToolInterface):
    """ToolInterface host backed by a real ToolManager (pattern: tests/interfaces/test_apply_tooling_specs.py)."""

    def __init__(self) -> None:
        self.logger = logging.getLogger("test_dataset_contexts")
        self.tool_manager = ToolManager()


def test_config_accepts_contexts() -> None:
    # FILL IN: DatasetManagerConfig(contexts=CONTEXTS) validates; also a table descriptor; same name across contexts OK
    ...


@pytest.mark.parametrize("name", ["Verizon", "1abc", "a.b", "", "x" * 65])
def test_config_rejects_bad_context_name(name: str) -> None:
    # FILL IN: pytest.raises(ValidationError) — bounded by AC 1
    ...


def test_config_rejects_duplicate_names_in_context() -> None:
    # FILL IN: two "a" descriptors in one context raise; one "a" in two contexts and in datasources does not
    ...


def test_secret_paths_finds_context_secrets() -> None:
    schema = DatasetManager.config_schema("dataset_manager")["schema"]
    # FILL IN: params with a sql descriptor (dsn) in datasources and a table descriptor (dsn, credentials)
    #   under contexts.vz; assert the three dotted paths are returned — bounded by AC 11
    ...


@pytest.mark.asyncio
async def test_register_dataset_manager_assigns_contexts(monkeypatch: pytest.MonkeyPatch) -> None:
    # FILL IN: reused path — bot._dataset_manager = DatasetManager(generate_guide=False) with replay_datasources
    #   patched to AsyncMock(return_value=[]); await bot._register_dataset_manager(ToolkitSpec(slug=
    #   "dataset_manager"), {"datasources": [], "contexts": CONTEXTS}); assert .contexts == CONTEXTS and replay
    #   awaited once with [] (contexts never replayed). New-instance path — fresh _Bot, no _dataset_manager:
    #   patch DatasetManager.replay_datasources on the class, assert the built instance carries the contexts.
    ...
```

### FILL IN checklist
- [ ] `config.py::DatasetManagerConfig._validate_contexts` — name pattern + per-context duplicates; AC 1
- [ ] `test_dataset_contexts.py` — the five test bodies; AC 1, AC 11

---

## Acceptance Criteria

- [ ] AC 1 (spec §5): `DatasetManagerConfig(contexts=...)` validates; an invalid context name or a duplicate
      dataset name inside one context raises `ValidationError`; the agent's `DatasetManager.contexts` holds
      the mapping after `_register_dataset_manager`, and contexts are never replayed at build time.
- [ ] AC 11 (spec §5): `secret_paths` returns `contexts.<name>.<i>.<secret field>` paths.
- [ ] Existing config / replay / schema tests still pass.
- [ ] `ruff check` clean on the touched files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_contexts.py -q`
- `pytest packages/ai-parrot/tests/tools/dataset_manager/test_dataset_manager_config.py -q`
- `pytest packages/ai-parrot/tests/tools/test_config_schema.py -q`

---

## Test Specification

See the CREATE block above: `test_config_accepts_contexts`, `test_config_rejects_bad_context_name`,
`test_config_rejects_duplicate_names_in_context`, `test_secret_paths_finds_context_secrets`,
`test_register_dataset_manager_assigns_contexts` (spec §4 Unit Tests, Module M1).

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug agenttalk-dataset-context-profiles --feature-id FEAT-949`).
2. Read the spec; confirm every Codebase Contract entry before writing code.
3. Mark the task `in-progress` in `sdd/tasks/index/agenttalk-dataset-context-profiles.json`; commit only that file.
4. Implement from the blueprint; complete every `FILL IN`; never change a signature or path it fixes.
5. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5946 agenttalk-dataset-context-profiles verified`
   (from a worktree: `scripts/sdd/close_task.sh`); fill in the Completion Note.

---

## Completion Note


- Task: TASK-5946
- Feature: agenttalk-dataset-context-profiles
- Implementation SHA: c9b068f376bdb3df7d3b95941cba16cddfbe7ed0
- Closed at (UTC): 2026-12-03T18:17:16+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 277.3s · Tokens: n/a |
