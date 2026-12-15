---
type: feature
base_branch: dev
projects: [ai-parrot]
tags: [dataset-manager, agents, yaml-config, tooling]
docs:
  policy: required
  pages: [wiki/tools/agent-datasets-yaml.md]
  api_modules: [parrot.tools.dataset_manager.agent_file]
---

# Feature Specification: Per-Agent `datasets.yaml`

**Feature ID**: FEAT-1033
**Date**: 2026-12-15
**Author**: Jesus Lara
**Status**: draft
**Target version**: 3.1.0

---

## 1. Motivation & Business Requirements

### Problem Statement

An agent's datasets (query slugs, SQL queries, table names) can already be declared without Python,
but only inside the agent definition: a `toolkits:` entry with `slug: dataset_manager` and
`params.datasources` in the `BotConfig` YAML (FEAT-593). Two kinds of agents cannot use that:

- **Class-based agents** (`@register_agent`) have no `BotConfig` YAML, so they register datasets in
  Python (`add_dataset`, `add_table_source`, …) inside `configure()` / `agent_tools()`.
- Agents whose definition is owned by someone else (the Studio, the DB) but whose data sources are
  maintained by a data team as a plain file next to the agent's other assets.

Every other per-agent asset already lives in `AGENTS_DIR/{agent_id}/` (`skills/`, `kb/`, …). Datasets
have no such file.

Two defects of the existing declarative path also hurt a hand-written file:

- A datasource that fails validation or registration is skipped with one `WARNING` and never reaches
  `tooling_failures`, so a typo makes a dataset silently disappear.
- `params` is not validated against `DatasetManagerConfig` when it is read; errors surface only
  during replay, one entry at a time.

### Goals

- G1. An optional `AGENTS_DIR/{agent_id}/datasets.yaml` declares the agent's datasets. Its content is
  exactly the `params` mapping of a `dataset_manager` toolkit entry (`DatasetManagerConfig`), so a
  block can be moved between the agent definition and the file without rewriting it.
- G2. It works for every bot built on `ToolInterface`: class-based agents, YAML-defined agents and
  Studio agents, with no Python code in the agent.
- G3. The file is validated as a whole before anything is registered; an invalid file registers
  nothing from the file and is reported in `tooling_failures`.
- G4. Secrets never need to be written in the file: string values accept `${VAR}` /
  `${VAR:-default}` environment references.
- G5. A datasource that was requested but not registered (from the file or from the agent
  definition) is recorded in `tooling_failures`.
- G6. An agent without the file behaves exactly as today.

### Non-Goals (explicitly out of scope)

- No change to the `DatasourceSpec` kinds or their fields.
- No hot reload: the file is read once per agent build (see §7).
- No HTTP/Studio endpoint to edit the file.
- Deferred: lazy `query_slug` / `sql` datasources (a declarative `add_query`) — both kinds stay eager,
  as in the agent definition today; worth building when boot time of an agent with many slugs
  becomes a measured problem. It changes the shared `DatasourceSpec` schema and the Studio UI types.
- Deferred: per-tenant `AGENTS_DIR/{agent_id}/tenants/{tenant}/datasets.yaml` — worth building when a
  tenant-scoped agent needs different sources per tenant; dataset contexts (FEAT-949) cover the
  per-session case meanwhile.
- Deferred: vault `secret_refs` in the file — the file is hand-written and the vault entries are
  written by the Studio; environment references cover the hand-written case.
- Deferred: declarative `add_dataframe`, composite datasets, semantic sources and computed columns —
  not part of `DatasetManagerConfig` today.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:28d20488c56aab0b8c698f5fcebf0338ccc6bc9c5392fa0e3b8c091891d4afa0 evaluation_digest=sha256:47cc318ea0eab74f7aa09d8d39d70291917d975ab42916a1d12ced58b642ed50 rules_version=1 status=pass -->

No eligible decisions govern subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools

## 2. Architectural Design

### Overview

A file loader turns `datasets.yaml` into a validated `DatasetManagerConfig`. Before
`ToolInterface.apply_tooling_specs()` reads the pending toolkit specs, it merges that config into the
bot's pending `dataset_manager` `ToolkitSpec` (creating the spec when the agent has none). From there
the existing path runs unchanged: tenant tooling policy pre-check, secret hydration,
`_register_dataset_manager()`, `DatasetManager.replay_datasources()`.

Merging into `_pending_toolkit_specs` (instead of replaying the file separately) is what makes the
file equivalent to the agent definition: the tenant policy sees it, `_tooling_revision` covers it, and
per-user toolkit overrides (`handlers/agent.py`) find it as the default spec.

File format — the top level is the `params` mapping, nothing else:

```yaml
# AGENTS_DIR/sales_agent/datasets.yaml
datasources:
  - kind: query_slug
    name: daily_sales
    description: Daily sales by store
    slug: troc_daily_sales
    permanent_filter: {program: hisense}
  - kind: sql
    name: top_stores
    driver: pg
    dsn: ${SALES_DSN}
    sql: "SELECT store_id, SUM(sales) FROM troc.sales GROUP BY 1"
  - kind: table
    name: visits
    table: troc.visits
    driver: pg
```

Rules, all decided here:

1. **Location**: `bot.assets_dir / "datasets.yaml"`. Only this name; `.yml` is not looked up.
2. **Absent file**: nothing happens (G6).
3. **Whole-file validation**: YAML parse, top level is a mapping, every `${VAR}` without a default is
   set in the environment, then `DatasetManagerConfig.model_validate`. Any failure rejects the whole
   file: nothing from it is merged, one entry `{"slug": "dataset_manager:datasets.yaml", "error": …}`
   is recorded, and the agent keeps booting with its definition's datasets.
4. **Error text never carries values**: validation errors are reported as `loc: msg` pairs
   (`ValidationError.errors(include_input=False)`), unset variables by name.
5. **Merge with the agent definition** (the definition wins):
   - `datasources`: the definition's entries, then the file's entries whose `name` the definition
     does not already use. A shadowed file entry is logged at WARNING by name.
   - `contexts`: union by context name; a name present in both keeps the definition's list.
   - Constructor flags (`df_prefix`, `generate_guide`, `include_summary_stats`, `auto_detect_types`,
     `usage_rules`) and `data_catalog`: the file contributes only the keys it sets explicitly and the
     definition does not set.
   - `secret_refs`, `vault_owner`, `user_overridable` of the definition's spec are kept unchanged.
6. **Merged result is validated** with `DatasetManagerConfig` when the file contributed something. If
   it fails (for example `contexts` + `data_catalog`), the file's contribution is discarded, the
   definition's spec stays as it was, and the failure is recorded as in rule 3.
7. **Per-datasource failures**: after `replay_datasources()`, every requested name that is not in its
   return value is recorded as `{"slug": "dataset_manager:<name>", "error": "datasource not
   registered"}` — for file and definition entries alike (G5).

### Component Diagram

```
AGENTS_DIR/{agent_id}/datasets.yaml
        │  load_agent_datasets_file()            (M1, in a worker thread)
        ▼
DatasetManagerConfig ── merge_agent_datasets() ──→ ToolkitSpec(slug="dataset_manager")   (M1)
                                                        │  stored in bot._pending_toolkit_specs (M2)
AbstractBot.configure() ─→ ToolInterface.apply_tooling_specs()
                                                        ▼
                              _register_toolkit_spec() ─→ _register_dataset_manager()
                                                        │        └─ records missing names (M3)
                                                        ▼
                                        DatasetManager.replay_datasources()   (unchanged)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `AbstractBot.assets_dir` | uses | Resolves `AGENTS_DIR/{agent_id}`; honours the `assets_dir` override and validates the agent id |
| `ToolInterface.apply_tooling_specs` | modified | One awaited call before the pending specs are read |
| `ToolInterface._register_dataset_manager` | modified | Records requested-but-unregistered datasource names |
| `DatasetManagerConfig` / `DatasourceSpec` | uses | The file schema; unchanged |
| `ToolkitSpec` | uses | The merged spec; unchanged |
| `DatasetManager.replay_datasources` | uses | Unchanged |
| `TenantToolingPolicy.precheck_toolkit` | uses | Applies to the merged spec like to any other |
| Session DatasetManagers (`handlers/datasets`) | none | They copy the agent's datasets, so file datasets are inherited |

### Data Models

No new model. The file is a `DatasetManagerConfig` (`extra="forbid"`).

### New Public Interfaces

See §3 Module 1.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: agent datasets file loader + merge | R7 | `DatasetManagerConfig` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:137`; `ToolkitSpec` — verified: `packages/ai-parrot/src/parrot/tools/spec.py:21`; `_expand_env_vars` / `_ENV_VAR_RE` — verified: `packages/ai-parrot/src/parrot/auth/manifest.py:154`, `:54`; YAML import pattern — verified: `packages/ai-parrot/src/parrot/registry/registry.py:27`. Nothing reads a per-agent datasets file: Does NOT Exist `datasets.yaml` loader (query: `grep -rn "datasets\.yaml\|load_agent_datasets\|class .*DatasetsFile" packages/*/src`) | G1, G3, G4, AC 1–7 | 1 exception, 2 functions | ~90 |
| M2: wire the file into `apply_tooling_specs` | R6 | `AbstractBot.assets_dir` — verified: `packages/ai-parrot/src/parrot/bots/abstract.py:1606`; `_record_tooling_failure` — verified: `packages/ai-parrot/src/parrot/interfaces/tools.py:269` | G2, G6, AC 1, 2, 8, 9 | 1 private method + 1 call | ~30 |
| M3: record unregistered datasources | R6 | `replay_datasources` return value — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:2909`; `_record_tooling_failure` — verified: `packages/ai-parrot/src/parrot/interfaces/tools.py:269` | G5, AC 10 | a few lines at one site | ~10 |

Totals: 3 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 1 · deferred 4 · est. new LOC 130

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | File name, signatures, exception, validation order, merge rules 5–6 and error text format are fixed in §2 and below | — |
| M2 | yes | Call site, guard condition, failure slug and thread off-loading are fixed below | — |
| M3 | yes | Site, failure slug and message are fixed below | — |

### Module 1: Agent datasets file loader + merge
- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py`
- **Responsibility**: Read and validate `datasets.yaml`; merge its config into a `dataset_manager`
  `ToolkitSpec`. Pure and synchronous: no logging of values, no bot access, no registration.
- **Depends on**: existing code only
- **Interface Skeleton** *(signatures + docstrings only — bodies belong to task blueprints, FEAT-545)*:
  ```python
  # packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py  (new)
  from parrot.auth.manifest import _ENV_VAR_RE, _expand_env_vars  # verified: parrot/auth/manifest.py:54, :154
  from parrot.tools.dataset_manager.config import DatasetManagerConfig  # verified: config.py:137
  from parrot.tools.spec import ToolkitSpec  # verified: parrot/tools/spec.py:21

  DATASETS_FILENAME = "datasets.yaml"
  DATASET_MANAGER_SLUG = "dataset_manager"


  class AgentDatasetsFileError(ValueError):
      """A ``datasets.yaml`` that cannot be used. The message never contains a value from the file."""


  def load_agent_datasets_file(assets_dir: Path) -> DatasetManagerConfig | None:
      """Read ``assets_dir / "datasets.yaml"`` and validate it as a whole.

      Order: file exists (else return None) → ``yaml.safe_load`` → top level is a mapping (an empty
      file is an empty mapping) → every ``${VAR}`` without ``:-default`` is set in ``os.environ`` →
      ``_expand_env_vars`` → ``DatasetManagerConfig.model_validate``.

      Returns:
          The validated config, or None when the file does not exist.

      Raises:
          AgentDatasetsFileError: unreadable file, YAML error, non-mapping top level, unset
              variables (listed by name), or validation errors (``loc: msg`` pairs built from
              ``ValidationError.errors(include_input=False)``).
      """


  def merge_agent_datasets(
      spec: ToolkitSpec | None, file_config: DatasetManagerConfig
  ) -> tuple[ToolkitSpec, list[str]]:
      """Merge a file config into the agent's ``dataset_manager`` spec; the spec wins (§2 rule 5).

      The file contributes ``file_config.model_dump(exclude_unset=True, mode="python")`` keys only.
      When the file contributed anything, the merged ``params`` are validated with
      ``DatasetManagerConfig``; ``spec`` itself is never mutated.

      Returns:
          ``(merged_spec, shadowed)`` — a new ``ToolkitSpec`` (slug ``dataset_manager``, the
          original's ``secret_refs`` / ``vault_owner`` / ``user_overridable`` kept) and the names of
          file datasources dropped because the spec already uses them.

      Raises:
          AgentDatasetsFileError: the merged params fail ``DatasetManagerConfig`` validation.
      """
  ```

### Module 2: Wire the file into `apply_tooling_specs`
- **Path**: `packages/ai-parrot/src/parrot/interfaces/tools.py`
- **Responsibility**: Before the pending specs are read, load the file for this bot and replace or
  append the `dataset_manager` entry of `self._pending_toolkit_specs`.
- **Depends on**: Module 1
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/interfaces/tools.py:215 (ToolInterface.apply_tooling_specs)
  class ToolInterface:  # verified: parrot/interfaces/tools.py:24
      async def _merge_agent_datasets_file(self) -> None:
          """Fold ``assets_dir/datasets.yaml`` into the pending ``dataset_manager`` spec. Never raises.

          No-op when the host has no ``assets_dir`` attribute, when resolving it raises, or when the
          file is absent. The file is read with ``asyncio.to_thread(load_agent_datasets_file, …)``.
          The pending spec is matched by ``slug.lower() == "dataset_manager"``. On success the entry
          is replaced in place (or appended), and each shadowed name is logged at WARNING. On
          ``AgentDatasetsFileError`` the pending specs are left untouched, the error is logged at
          ERROR and recorded with
          ``self._record_tooling_failure("dataset_manager:datasets.yaml", str(exc))``.
          """

      async def apply_tooling_specs(self, *, tooling_policy=None, tooling_subject=None, tooling_owner=None) -> list[str]:
          # first statement after the policy/owner resolution, before `toolkits = list(...)`:
          #     if not getattr(self, "_tooling_applied", False):
          #         await self._merge_agent_datasets_file()
          ...
  ```

### Module 3: Record unregistered datasources
- **Path**: `packages/ai-parrot/src/parrot/interfaces/tools.py`
- **Responsibility**: Make a skipped datasource visible in `tooling_failures`.
- **Depends on**: existing code only (shares its file with Module 2)
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/interfaces/tools.py:352 (ToolInterface._register_dataset_manager)
  #     await dataset_manager.replay_datasources(datasources)
  # becomes: keep the returned names; for every requested entry (dict ``["name"]`` or model
  # ``.name``) not in them, call
  #     self._record_tooling_failure(f"dataset_manager:{name}", "datasource not registered")
  # No new symbol. ``replay_datasources`` is not changed.
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_absent_file_returns_none` | Module 1 | No `datasets.yaml` → `None` |
| `test_valid_file_returns_config` | Module 1 | `query_slug` + `sql` + `table` entries parse into `DatasetManagerConfig` |
| `test_empty_file_is_empty_config` | Module 1 | Empty file → config with no datasources |
| `test_non_mapping_rejected` | Module 1 | Top-level list → `AgentDatasetsFileError` |
| `test_yaml_syntax_error_rejected` | Module 1 | Broken YAML → `AgentDatasetsFileError` |
| `test_unknown_kind_rejects_whole_file` | Module 1 | One bad entry rejects the file; message has the `loc`, not the input value |
| `test_env_reference_expanded` | Module 1 | `dsn: ${X}` takes the environment value; `${X:-d}` takes the default |
| `test_unset_env_reference_rejected_by_name` | Module 1 | Unset `${X}` → error naming `X` |
| `test_error_message_has_no_secret_value` | Module 1 | A literal `dsn` in an invalid file never appears in the message |
| `test_merge_without_spec_creates_spec` | Module 1 | `spec=None` → `ToolkitSpec(slug="dataset_manager")` with only the keys the file set |
| `test_merge_definition_wins_on_name` | Module 1 | Same name in both → definition entry kept, name returned as shadowed |
| `test_merge_contexts_union` | Module 1 | Union by context name, definition wins |
| `test_merge_flags_fill_only_unset` | Module 1 | File flag used only when the definition does not set it |
| `test_merge_keeps_secret_refs` | Module 1 | `secret_refs` / `vault_owner` / `user_overridable` unchanged; input spec not mutated |
| `test_merge_invalid_result_rejected` | Module 1 | File `data_catalog` + definition `contexts` → `AgentDatasetsFileError` |

### Integration Tests
| Test | Description |
|---|---|
| `test_class_agent_gets_datasets_from_file` | Bot with no pending spec + a file → `dataset_manager` spec applied, `replay_datasources` receives the file entries |
| `test_file_merged_with_definition_spec` | Pending spec + file → one replay with the merged list, definition entries first |
| `test_no_file_no_change` | No file → pending specs and registered tools identical to today |
| `test_invalid_file_recorded_and_ignored` | Invalid file → `tooling_failures` has `dataset_manager:datasets.yaml`, definition datasets still replayed |
| `test_assets_dir_error_is_ignored` | `assets_dir` raising → no failure recorded, boot continues |
| `test_second_apply_does_not_reread_file` | Second `apply_tooling_specs()` call does not read the file again |
| `test_unregistered_datasource_recorded` | `replay_datasources` returning a subset → one `dataset_manager:<name>` failure per missing name |

### Validation Contract

tests:
- packages/ai-parrot/tests/tools/dataset_manager/test_agent_file.py
- packages/ai-parrot/tests/interfaces/test_apply_tooling_agent_datasets.py
- packages/ai-parrot/tests/interfaces/test_apply_tooling_specs.py
- packages/ai-parrot/tests/interfaces/test_configure_applies_tooling.py
- packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py
markers: none

### Test Data / Fixtures
```python
@pytest.fixture
def assets_dir(tmp_path):
    """An agent assets directory; tests write datasets.yaml into it."""
    return tmp_path

# Integration tests reuse the `_Bot(ToolInterface)` + stub `_DatasetManager` pattern of
# packages/ai-parrot/tests/interfaces/test_apply_tooling_specs.py:29,47 and give the bot an
# `assets_dir` attribute.
```

---

## 5. Acceptance Criteria

- [ ] AC 1. A bot with no `dataset_manager` spec and a valid `assets_dir/datasets.yaml` ends
      `configure()` with a `DatasetManager` holding the file's datasources.
- [ ] AC 2. A bot without the file has the same pending specs, tools and `tooling_failures` as before
      this feature.
- [ ] AC 3. The file accepts exactly the keys of `DatasetManagerConfig`; an unknown top-level key or
      an unknown `kind` rejects the whole file.
- [ ] AC 4. A rejected file registers none of its datasources and adds one
      `dataset_manager:datasets.yaml` entry to `tooling_failures`; the agent still boots and the
      definition's datasources are still registered.
- [ ] AC 5. No error message or log line produced by this feature contains a value read from the file.
- [ ] AC 6. `${VAR}` and `${VAR:-default}` are expanded in every string value; an unset `${VAR}`
      rejects the file and names the variable.
- [ ] AC 7. With both a definition spec and a file: definition datasources come first, a file entry
      with an already-used name is dropped and logged, contexts are united with the definition
      winning, and `secret_refs` / `vault_owner` / `user_overridable` are unchanged.
- [ ] AC 8. The merged spec goes through `_register_toolkit_spec` (tenant policy pre-check included)
      and is part of `_tooling_revision`.
- [ ] AC 9. The file is read off the event loop and at most once per bot instance.
- [ ] AC 10. Every datasource requested through `_register_dataset_manager` and not returned by
      `replay_datasources` has a `dataset_manager:<name>` entry in `tooling_failures`.
- [ ] All tests of the Validation Contract pass.
- [ ] Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`)
- [ ] No breaking changes to existing public API
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies (the §3 Necessity Ladder holds)

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> This section is the single source of truth for what exists in the codebase.
> Implementation agents MUST NOT reference imports, attributes, or methods
> not listed here without first verifying they exist via `grep` or `read`.

All paths below are relative to `packages/ai-parrot/src/` unless they start with `packages/`.

### Verified Imports
```python
from parrot.tools.dataset_manager.config import DatasetManagerConfig, DatasourceSpec  # verified: parrot/tools/dataset_manager/config.py:137, :118
from parrot.tools.spec import ToolkitSpec  # verified: parrot/tools/spec.py:21
from parrot.auth.manifest import _ENV_VAR_RE, _expand_env_vars  # verified: parrot/auth/manifest.py:54, :154
from parrot.tools.dataset_manager.tool import DatasetManager  # verified: parrot/interfaces/tools.py:12 (already imported there)
from parrot.interfaces.tools import ToolInterface  # verified: parrot/interfaces/tools.py:24
# YAML, same pattern as parrot/registry/registry.py:27-32:
import yaml
try:
    from parrot import yaml_rs
    yaml = yaml_rs
except ImportError:
    pass
```

### Existing Class Signatures
```python
# parrot/tools/dataset_manager/config.py
class DatasetManagerConfig(BaseModel):  # line 137, model_config = ConfigDict(extra="forbid")
    df_prefix: str = "df"
    generate_guide: bool = True
    include_summary_stats: bool = False
    auto_detect_types: bool = True
    usage_rules: str | None = None
    datasources: list[DatasourceSpec] = Field(default_factory=list)   # unique names enforced (line 153)
    contexts: dict[str, list[DatasourceSpec]] = Field(default_factory=dict)
    data_catalog: CatalogGrant | None = None   # cannot be combined with contexts (line 163)
# Every datasource model has: kind, name, description, metadata, is_active (line 17, extra="forbid").
# Secret fields are marked json_schema_extra={"x-secret": True}: dsn, credentials, api_key, access_token.

# parrot/tools/spec.py
class ToolkitSpec(BaseModel):  # line 21, extra="forbid"
    slug: str
    params: dict[str, Any] = Field(default_factory=dict)
    user_overridable: list[str] = Field(default_factory=list)
    secret_refs: dict[str, str] = Field(default_factory=dict)
    vault_owner: str | None = None

# parrot/auth/manifest.py
_ENV_VAR_RE = re.compile(r"\$\{([^}]+)\}")  # line 54; group(1) is "VAR" or "VAR:-default"
def _expand_env_vars(mapping: Dict[str, Any]) -> Dict[str, Any]:  # line 154; recursive over dicts/lists
# NOTE: an unset ${VAR} without default expands to "" (line 187) — hence the explicit unset check in M1.

# parrot/interfaces/tools.py
class ToolInterface:  # line 24
    async def apply_tooling_specs(self, *, tooling_policy=None, tooling_subject=None, tooling_owner=None) -> list[str]:  # line 215
    def tooling_failures(self) -> list[dict[str, str]]:  # property, line 265
    def _record_tooling_failure(self, slug: str, error: str) -> None:  # line 269
    async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:  # line 334
    # attributes set lazily: self._pending_toolkit_specs (list[ToolkitSpec] | None, line 51),
    #   self._tooling_applied (bool, line 230), self._tooling_revision (str, line 227)
    # `_tooling_applied` is never reset anywhere in packages/*/src.

# parrot/bots/abstract.py
class AbstractBot:
    def assets_dir(self) -> Path:  # property, line 1606 — agents_dir / validated agent id, or the override
    # may raise for an unsafe agent id (_validate_safe_agent_id, line 310)
    # configure() calls `await self.apply_tooling_specs()` at line 2348, inside its own try/except

# parrot/tools/dataset_manager/tool.py
class DatasetManager(AbstractToolkit):  # line 794
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:  # line 2909
    # returns the names registered; a failing entry is logged at WARNING and skipped (line 3024)
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `load_agent_datasets_file` | `DatasetManagerConfig.model_validate` | call | `parrot/tools/dataset_manager/config.py:137` |
| `load_agent_datasets_file` | `_expand_env_vars` | call | `parrot/auth/manifest.py:154` |
| `ToolInterface._merge_agent_datasets_file` | `self.assets_dir` | `getattr(self, "assets_dir", None)` inside try/except | `parrot/bots/abstract.py:1606` |
| `ToolInterface._merge_agent_datasets_file` | `self._pending_toolkit_specs` | replace/append the `dataset_manager` entry | `parrot/interfaces/tools.py:51` |
| `ToolInterface._merge_agent_datasets_file` | `self._record_tooling_failure` | call | `parrot/interfaces/tools.py:269` |
| `_register_dataset_manager` (M3) | `replay_datasources` return value | compare with requested names | `parrot/tools/dataset_manager/tool.py:2909` |

### Does NOT Exist (Anti-Hallucination)
- ~~any loader of `AGENTS_DIR/{agent_id}/datasets.yaml`~~ — `grep -rn "datasets\.yaml\|load_agent_datasets\|class .*DatasetsFile" packages/*/src` returns nothing
- ~~`DatasetManager.from_yaml()` / `DatasetManager.from_config()` / `DatasetManager.from_file()`~~ — not real methods (`DataCatalog.from_config` exists and is unrelated)
- ~~`DatasetManagerConfig.from_yaml()`~~ — does not exist
- ~~`AbstractBot.datasets_file` / `AbstractBot.datasets_dir`~~ — do not exist; use `assets_dir / DATASETS_FILENAME`
- ~~a public env-expansion helper in core~~ — only the private `parrot.auth.manifest._expand_env_vars`; `expand_env_vars` in `parrot.integrations.agentd.config` belongs to the `ai-parrot-integrations` satellite and must NOT be imported from core
- ~~a `lazy` field on `QuerySlugDatasource` / `SqlDatasource`~~ — does not exist (Deferred)
- ~~`replay_datasources` returning errors~~ — it returns registered names only
- ~~`import asyncio` in `parrot/interfaces/tools.py`~~ — not imported today (line 8 is `import inspect`); M2 adds it

### Edit Sites (Blueprint Anchors)

Verified against: `6ff4affc9f`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/tools/dataset_manager/agent_file.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/interfaces/tools.py` | MODIFY | `toolkits: list[ToolkitSpec] = list(getattr(self, "_pending_toolkit_specs", None) or [])` | `tools.py:225` | 1 |
| `packages/ai-parrot/src/parrot/interfaces/tools.py` | MODIFY | `await dataset_manager.replay_datasources(datasources)` | `tools.py:352` | 1 |
| `packages/ai-parrot/src/parrot/interfaces/tools.py` | MODIFY | `import inspect` | `tools.py:8` | 1 |
| `packages/ai-parrot/tests/tools/dataset_manager/test_agent_file.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/interfaces/test_apply_tooling_agent_datasets.py` | CREATE | — | — | — |
| `wiki/tools/agent-datasets-yaml.md` | CREATE | — | — | — |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- `apply_tooling_specs` "never raises": M2 catches everything around the file and records it.
- Failures are reported through `_record_tooling_failure`, never by raising at boot.
- No blocking I/O on the event loop: the file read runs in `asyncio.to_thread`.
- Logging via `self.logger`; names and locations only, never values.

### Known Risks / Gotchas
- **Read once per build.** `_tooling_applied` is never reset, so editing `datasets.yaml` needs the
  agent to be rebuilt (process restart or `BotManager.reload_agent`). Documented in the wiki page.
- **Eager sources.** `query_slug` and `sql` entries execute during `configure()`. A file with many of
  them slows the agent's boot, exactly as the same entries in the definition do.
- **M3 changes what existing agents report.** Agents whose definition already has a failing
  datasource gain `tooling_failures` entries they did not have. Nothing gates on that list at boot.
- **Tenant policy.** A class-based agent that gains a `dataset_manager` spec from the file is now
  subject to `precheck_toolkit` for that slug; a tenant policy that denies it yields a recorded
  refusal instead of datasets.
- **`_expand_env_vars` is private** to `parrot.auth.manifest`. Importing it is deliberate (one
  expansion grammar in core); a test in `test_agent_file.py` pins the behaviour M1 relies on.
- **Literal secrets are still accepted** in the file, as they are in the agent definition. The wiki
  page tells authors to use `${VAR}`.
- **Studio agents** resolve `assets_dir` too, so a file placed in their directory is merged.

### External Dependencies

None. `pyyaml` / `parrot.yaml_rs` and `pydantic` are already used by core.

---

## Consequences

<!-- decision-audit: input_digest=sha256:28d20488c56aab0b8c698f5fcebf0338ccc6bc9c5392fa0e3b8c091891d4afa0 evaluation_digest=sha256:47cc318ea0eab74f7aa09d8d39d70291917d975ab42916a1d12ced58b642ed50 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/agent-datasets-yaml.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, skills, tools
- Unmapped tags: agents, dataset-manager, tooling, yaml-config
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "agents",
      "dataset-manager",
      "tooling",
      "yaml-config"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/agent-datasets-yaml.spec.md"
    }
  ],
  "evaluation_digest": "sha256:47cc318ea0eab74f7aa09d8d39d70291917d975ab42916a1d12ced58b642ed50",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:28d20488c56aab0b8c698f5fcebf0338ccc6bc9c5392fa0e3b8c091891d4afa0",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {},
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

Each item has a default already written into this spec; answer only to change it.

- [ ] Precedence on a name collision: this spec makes the agent definition win over the file (§2
      rule 5). Should the file win instead? — *Owner: Jesus Lara*
- [ ] An invalid file is rejected as a whole (§2 rule 3). Should valid entries of an otherwise
      invalid file still load? — *Owner: Jesus Lara*
- [ ] Lazy `query_slug` / `sql` entries are deferred. Is eager loading at boot acceptable for the
      agents that will migrate first? — *Owner: Jesus Lara*
- [ ] Should a literal value in a secret field (`dsn`, `credentials`, `api_key`, `access_token`) be
      rejected, instead of only discouraged in the docs? — *Owner: Jesus Lara*

---

## 9. Design Research Cross-Check

> Status: skipped (no accepted exploration document and no intake run — the spec was written from
> inline notes)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/tools/agent-datasets-yaml.md` — create: file location and format, the supported `kind`s
    with one example each, `${VAR}` secrets, merge rules with the agent definition, how failures
    appear in `tooling_failures`, and the read-once / eager-load limits.
- **API modules** (informational — docstring completeness expectation):
  - `parrot.tools.dataset_manager.agent_file`

---

## Worktree Strategy

- **Isolation**: one feature worktree for this spec; the `sdd-coder` engine gives each task its own
  sub-worktree inside it.
- **Module dependency graph**: M2 → M1 (M2 imports `load_agent_datasets_file`,
  `merge_agent_datasets`, `AgentDatasetsFileError` from M1's new file). M3 has no edge to M1.
- **Shared files**: `packages/ai-parrot/src/parrot/interfaces/tools.py` is modified by M2 and M3 —
  their tasks are serialized. `test_apply_tooling_agent_datasets.py` holds the tests of both.
- **Exclusive resources**: none (no lockfile, extension build or migration).
- **Cross-feature dependencies**: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-15 | Jesus Lara | Initial draft |
