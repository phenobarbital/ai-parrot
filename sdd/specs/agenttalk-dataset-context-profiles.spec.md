---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [dataset-manager, agenttalk, session, pandas-agent]
docs:
  policy: required
  pages:
    - wiki/tools/dataset-context-profiles.md
    - wiki/server/API_ENDPOINTS.md
  api_modules:
    - parrot.tools.dataset_manager.config
    - parrot.handlers.user_objects
---

# Feature Specification: Dataset context profiles for AgentTalk

**Feature ID**: FEAT-949
**Date**: 2026-12-03
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor

---

## 1. Motivation & Business Requirements

### Problem Statement

A frontend dashboard (for example the Verizon dashboard) is built from a set of query slugs, datasets and
table references. When the user opens the agent from inside that dashboard, the agent must answer with the
dashboard's data; when the user moves to another dashboard (Pokémon), the agent must answer with that one's.

Today a `PandasAgent` has one catalog, and each user gets one session-scoped `DatasetManager` per agent,
seeded from the agent's own catalog (`handlers/user_objects.py:283`). Datasets can be added or removed one
at a time (`POST`/`DELETE /api/v1/agents/datasets/{agent_id}`), but nothing switches the catalog as a whole,
so moving from one dashboard to another leaves the previous dashboard's datasets mixed in. The only way to
give the agent a dashboard's data is for the client to send dataset definitions (slugs, tables, SQL) itself.

### Goals

- **G1** — A named *dataset context* (`verizon`, `pokemon`) is declared on the server, in the agent's
  `dataset_manager` configuration, as a list of datasource descriptors.
- **G2** — The frontend activates a context by sending only its identifier:
  `PATCH /api/v1/agents/chat/{agent_id}` with `{"dataset_context": "verizon"}`. The client never sends dataset
  definitions for a context.
- **G3** — While a context is active, the agent sees only that context's datasets. The agent's base
  catalog is replaced, not merged; it remains the catalog when no context is active.
- **G4** — Query slugs sent by the frontend in the same `PATCH` (`query_slugs`) are added to the active
  context's catalog without replacing anything.
- **G5** — Each context keeps its own session `DatasetManager`: extra slugs added under `verizon` are not
  visible under `pokemon` and are still there when the user returns to `verizon`.
- **G6** — Two browser tabs on different dashboards do not overwrite each other: a `POST` may name its
  context explicitly; when it does not, the last activated context applies.
- **G7** — The dataset endpoints (`/api/v1/agents/datasets/{agent_id}`) operate on the same catalog the
  agent uses for that context.

### Non-Goals (explicitly out of scope)

- Client-supplied `sql` / `table` / other datasource definitions inside a context activation. Only
  query slugs are accepted from the client, and only as additions.
- A database table or a standalone YAML file as profile registry — rejected in favour of the agent's
  existing `dataset_manager` configuration.
- Separating conversation history per context on the server. The client already owns `session_id`
  (`handlers/agent.py:1012`); it sends a different `session_id` per dashboard. Documented in §10.
- Agents that are not `PandasAgent`.
- Deferred: an endpoint that lists an agent's available context names — build it when a frontend needs to
  discover contexts instead of knowing its own dashboard id.
- Deferred: rebuilding a context catalog that is already in the session after the profile was edited in
  the agent configuration — build it when operators report stale catalogs; today a new session picks up
  the edited profile.
- Deferred: a per-profile `include_base` flag — rejected for now (G3 decided "replace"); build it if a
  profile needs the agent's common tables.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:d745190ea4b0ab8837659d385c35a017e5e4a973c55932bb23b9524b057939bf evaluation_digest=sha256:fbcd239d0346d63bf24d98d8ddaa0631817578149cda48ec71e29f77e001eef1 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Registry.** `DatasetManagerConfig` gains `contexts: dict[str, list[DatasourceSpec]]` next to
`datasources`. It is persisted and validated wherever the agent's `dataset_manager` toolkit spec already
is (FEAT-593, editable from Agent Studio). At bot build time `_register_dataset_manager` hands the mapping
to the agent's own `DatasetManager`, which keeps it in a plain `contexts` attribute. Nothing is
materialized at build time.

**Activation.** `PATCH /api/v1/agents/chat/{agent_id}` gets a dataset-context branch, selected when the
body carries `dataset_context` and/or `query_slugs`:

| Body | Effect |
|---|---|
| `{"dataset_context": "verizon"}` | Get or build the session `DatasetManager` of `verizon`; mark `verizon` active |
| `{"dataset_context": "verizon", "query_slugs": [...]}` | Same, then add the slugs to that `DatasetManager` |
| `{"query_slugs": [...]}` | Add the slugs to the currently active context's `DatasetManager` (the default one when none is active) |
| `{"dataset_context": null}` | Clear the active context; the default catalog applies again |

A context `DatasetManager` is built once per session: a fresh `DatasetManager` that inherits the agent
`DatasetManager`'s constructor flags and registers the profile **lazily**: `query_slug` descriptors
through `DatasetManager.add_query()` (no fetch — the agent loads a dataset on demand during a turn, as it
does for slugs added by `POST /api/v1/agents/datasets/{agent_id}`), every other kind through the existing
`DatasetManager.replay_datasources()`. `replay_datasources()` is not used for query slugs because it goes
through `add_dataset(query_slug=...)`, which executes the query immediately (verified 2026-12-03); per
user session that would run every dashboard query inside the activation request. The agent's base
entries are **not** copied into it (G3). It is
stored in the user session under its own key, so every context has its own instance (G5).

**Session keys** (all built by `UserObjectsHandler`):

| Key | Holds |
|---|---|
| `{agent}_dataset_manager` | default catalog — unchanged |
| `{agent}_dataset_manager:{context}` | that context's `DatasetManager` |
| `{agent}_dataset_context` | name of the last activated context, or absent |

**Chat turn.** `POST` pops an optional `dataset_context` from the body (so it never reaches the agent method
through `**data`), resolves the effective context — explicit, otherwise the session's active one — and
asks `UserObjectsHandler.configure_dataset_manager(..., context=...)` for the matching `DatasetManager`.
Everything after that point (PBAC filtering, `session_dataset_manager_scope`, REPL sync) is unchanged.

**Extra query slugs** are registered with the existing `DatasetManager.add_query()`. A name already in the
catalog is skipped, so re-sending the same `PATCH` every time the dashboard opens is idempotent.

**Errors.** Unknown context: `404`. Invalid context name or slug: `400`. Agent is not a `PandasAgent`:
`400` on `PATCH`; on `POST` the `dataset_context` key is dropped silently. A session pointer naming a context the
agent no longer declares is cleared and the default catalog is used.

**PATCH response** (dataset-context branch):

```json
{
  "agent": "sales_agent",
  "dataset_context": "verizon",
  "datasets": ["vz_sales", "vz_stores"],
  "added_query_slugs": ["vz_extra_kpi"],
  "skipped_query_slugs": [],
  "message": "Dataset context saved to session."
}
```

### Component Diagram

```
agent config (dataset_manager.params.contexts)
        │  bot build: _register_dataset_manager
        ▼
agent DatasetManager.contexts ───────────────┐
                                             │ profile lookup
PATCH /agents/chat/{id} {dataset_context, query_slugs}
        │                                    ▼
        └─→ AgentTalk._setup_dataset_context ─→ UserObjectsHandler.configure_dataset_manager(context)
                                                   │  build once: add_query (query_slug) / replay_datasources (rest)
                                                   ▼
                                    session["{agent}_dataset_manager:{context}"]
                                    session["{agent}_dataset_context"] = context
                                                   ▲
POST /agents/chat/{id} {query, dataset_context?} ─┤  → session_dataset_manager_scope(dm)
GET|PATCH|PUT|POST|DELETE /agents/datasets/{id}?dataset_context= ─┘
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `DatasetManagerConfig` | extends | new `contexts` field + validator |
| `DatasetManager.__init__` | extends | new `contexts` keyword, stored as attribute |
| `ToolsInterface._register_dataset_manager` | modifies | pops `contexts` from the spec params, assigns it to the bot's `DatasetManager` |
| `DatasetManager.add_query` / `DatasetManager.replay_datasources` | uses | build a context catalog from the profile: query slugs lazily, other kinds as FEAT-593 replays them |
| `DatasetManager.add_query` | uses | registers client-supplied extra slugs |
| `UserObjectsHandler.configure_dataset_manager` | extends | new `context` keyword |
| `AgentTalk.patch` / `AgentTalk.post` | modifies | new branch / context resolution |
| `DatasetManagerHandler._get_dataset_manager` | modifies | honours `?dataset_context=` and the active context |
| `AgentTalk._filter_datasets_for_user` (PBAC) | unchanged | runs on whichever `DatasetManager` the turn binds |

### Data Models

```python
# parrot/tools/dataset_manager/config.py
class DatasetManagerConfig(BaseModel):
    ...
    datasources: list[DatasourceSpec] = Field(default_factory=list)
    contexts: dict[str, list[DatasourceSpec]] = Field(default_factory=dict)

# parrot/models/datasets.py
class ExtraQuerySlug(BaseModel):
    slug: str
    name: Optional[str] = None          # dataset name; defaults to the slug
    description: Optional[str] = None

class DatasetContextRequest(BaseModel):
    dataset_context: Optional[str] = None
    query_slugs: list[ExtraQuerySlug] = Field(default_factory=list, max_length=20)
```

### New Public Interfaces

See the Interface Skeletons in §3. The HTTP surface is the two request keys `dataset_context` and `query_slugs`
on `PATCH /api/v1/agents/chat/{agent_id}`, the optional `dataset_context` key on `POST` of the same route, and the
optional `dataset_context` query parameter on `/api/v1/agents/datasets/{agent_id}`.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: profile registry in the agent config | R6 | `DatasetManagerConfig.datasources` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py:140`; `_register_dataset_manager` — verified: `packages/ai-parrot/src/parrot/interfaces/tools.py:334`; `DatasetManager.__init__` — verified: `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py:741`; `secret_paths` — verified: `packages/ai-parrot/src/parrot/tools/config_schema.py:169` | G1, AC 11 | one field + one validator, one ctor keyword, two lines at the registration site, one branch in `secret_paths` | ~40 |
| M2: request models | R7 | `pydantic.BaseModel`, sibling `DatasetPatchRequest` — verified: `packages/ai-parrot/src/parrot/models/datasets.py:26`. Nothing models a context activation: Does NOT Exist `DatasetContextRequest` (query: `grep -rn "DatasetContextRequest\|dataset_context" packages/*/src`) | G2, G4, AC 4 | 2 models, 2 validators | ~45 |
| M3: per-context session DatasetManager | R7 | `UserObjectsHandler.configure_dataset_manager` — verified: `packages/ai-parrot-server/src/parrot/handlers/user_objects.py:283`; `DatasetManager.replay_datasources` — verified: `tool.py:2373`; `DatasetManager.add_query` — verified: `tool.py:1686`. No per-context key or pointer exists: Does NOT Exist `UserObjectsHandler.get_dataset_session_key` (query: `grep -rn "dataset_context\|get_dataset_session_key" packages/*/src`) | G3, G4, G5, G6 | 1 exception, 4 small methods, one branch in `configure_dataset_manager`, one private registration helper | ~110 |
| M4: AgentTalk PATCH branch and POST resolution | R7 | `AgentTalk.patch` — verified: `packages/ai-parrot-server/src/parrot/handlers/agent.py:2266`; session DM binding — verified: `agent.py:1936`. PATCH has no dataset branch: Does NOT Exist `AgentTalk._setup_dataset_context` (query: `grep -n "dataset_context" packages/ai-parrot-server/src/parrot/handlers/agent.py`) | G2, G4, G6 | 2 private methods, 2 call sites | ~110 |
| M5: dataset endpoints honour the context | R6 | `DatasetManagerHandler._get_dataset_manager` — verified: `packages/ai-parrot-server/src/parrot/handlers/datasets.py:164` | G7 | one branch in one method | ~25 |

Totals: 5 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 3 · deferred 3 · est. new LOC ~330

- This table is binding downstream. A task that needs a public symbol, a file
  or a dependency that is not here goes back to the spec; it is not added
  during implementation.
- "Est. LOC" is new non-test lines, rough. An implementation well above it
  (around twice) is a review finding to explain, not a failure.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: profile registry | yes | field name, validator rule, ctor keyword, the two registration lines and the `secret_paths` branch are fixed below | — |
| M2: request models | yes | field names, patterns, limits fixed below | — |
| M3: per-context session DM | yes | key formats, method signatures, exception fixed below | — |
| M4: AgentTalk branch | no | — | touches the 3.5k-line handler's request flow; ordering against the tool branch and PBAC needs judgement |
| M5: dataset endpoints | yes | single branch, behaviour fixed below | — |

### Module 1: Profile registry in the agent config

- **Path**: `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py`,
  `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py`,
  `packages/ai-parrot/src/parrot/interfaces/tools.py`,
  `packages/ai-parrot/src/parrot/tools/config_schema.py`
- **Responsibility**: Declare, validate and carry the context → datasources mapping to the agent's
  `DatasetManager`, and make the secret split see secrets inside it.
- **Depends on**: existing `DatasourceSpec`.
- **Interface Skeleton**:
  ```python
  # parrot/tools/dataset_manager/config.py  (modifies :131)
  CONTEXT_NAME_PATTERN = r"^[a-z][a-z0-9_-]{0,63}$"  # starts with a letter: vault paths read an all-digit segment as a list index

  class DatasetManagerConfig(BaseModel):  # verified: config.py:131
      contexts: dict[str, list[DatasourceSpec]] = Field(default_factory=dict)

      @model_validator(mode="after")
      def _validate_contexts(self) -> "DatasetManagerConfig":
          """Reject a context name that does not match CONTEXT_NAME_PATTERN and duplicate
          datasource names inside one context. Names may repeat across contexts and may
          repeat a base `datasources` name."""

  # parrot/tools/dataset_manager/tool.py  (modifies DatasetManager.__init__, :741)
  class DatasetManager(AbstractToolkit):
      def __init__(self, ..., expose_admin_tools: bool = False,
                   contexts: Optional[Dict[str, List[Any]]] = None, **kwargs):  # verified: tool.py:750
          """`contexts` maps a context name to its datasource descriptors (models or dicts).
          Stored as `self.contexts` (empty dict when omitted); never replayed by the constructor."""

  # parrot/interfaces/tools.py  (modifies _register_dataset_manager, :331)
  async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:
      """Also pops `contexts` from `params` and assigns it to the bot's DatasetManager
      (`dataset_manager.contexts`), for a reused and for a newly built instance alike."""

  # parrot/tools/config_schema.py  (modifies secret_paths.walk_object, :200-210)
  def secret_paths(schema: dict[str, Any], params: dict[str, Any]) -> list[str]:  # verified: config_schema.py:169
      """Unchanged contract. walk_object now falls back to the node's `additionalProperties`
      schema for a key that is not a declared property, so `x-secret` values inside a
      dict-valued field are found: `contexts.<name>.<index>.dsn`. Without it the Studio
      tooling store (`tooling_store.py:157`) persists such a value in clear instead of the vault."""
  ```

### Module 2: Request models

- **Path**: `packages/ai-parrot/src/parrot/models/datasets.py`
- **Responsibility**: Validate the client payload of the dataset-context branch (trust boundary).
- **Depends on**: M1 (`CONTEXT_NAME_PATTERN`).
- **Interface Skeleton**:
  ```python
  # parrot/models/datasets.py  (modifies; siblings verified: models/datasets.py:26, :38)
  class ExtraQuerySlug(BaseModel):
      """One client-supplied query slug to add to the active catalog."""
      model_config = ConfigDict(extra="forbid")
      slug: str = Field(..., pattern=r"^[\w.:-]{1,128}$")
      name: Optional[str] = Field(default=None, pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
      description: Optional[str] = Field(default=None, max_length=500)

      @property
      def dataset_name(self) -> str:
          """`name` when given, otherwise the slug with every non-identifier character replaced by `_`."""

  class DatasetContextRequest(BaseModel):
      """Body of the dataset-context branch of PATCH /api/v1/agents/chat/{agent_id}.
      Built only from the `dataset_context` and `query_slugs` keys of the request body."""
      model_config = ConfigDict(extra="forbid")
      dataset_context: Optional[str] = Field(default=None, pattern=CONTEXT_NAME_PATTERN)
      query_slugs: list[ExtraQuerySlug] = Field(default_factory=list, max_length=20)

      @field_validator("query_slugs", mode="before")
      @classmethod
      def _coerce_bare_slugs(cls, value: Any) -> Any:
          """Accept a bare string item as `{"slug": <string>}`."""

      @property
      def clears_context(self) -> bool:
          """True when `dataset_context` was sent explicitly as null."""
  ```

### Module 3: Per-context session DatasetManager

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/user_objects.py`
- **Responsibility**: Session keys, the active-context pointer, building a context catalog, adding extra
  slugs.
- **Depends on**: M1 (`DatasetManager.contexts`), M2 (`ExtraQuerySlug`).
- **Interface Skeleton**:
  ```python
  # parrot/handlers/user_objects.py  (modifies; class verified: user_objects.py:26)
  class UnknownDatasetContextError(LookupError):
      """The agent declares no dataset context with the requested name."""

  class UserObjectsHandler:
      def get_dataset_session_key(self, agent_name: str, context: Optional[str] = None) -> str:
          """`get_session_key(agent_name, "dataset_manager")`, suffixed with `:{context}` when given."""

      def get_active_dataset_context(self, request_session: Any, agent_name: str) -> Optional[str]:
          """The session's last activated context for this agent, or None."""

      def set_active_dataset_context(
          self, request_session: Any, agent_name: str, context: Optional[str]
      ) -> None:
          """Store the pointer under `{agent_name}_dataset_context`; None removes it."""

      async def configure_dataset_manager(
          self, request_session: Any, agent: "PandasAgent", agent_name: str = None,
          context: Optional[str] = None,
      ) -> DatasetManager:  # verified: user_objects.py:283
          """With `context=None`: unchanged behaviour.
          With a context: return the session DatasetManager stored under that context's key, or build
          one — same constructor flags as today, NO copy of the agent's entries, then register the
          profile: each descriptor validated with TypeAdapter(DatasourceSpec) (a model passes as is);
          `query_slug` → `user_dm.add_query(name, slug, description=, metadata=, is_active=,
          permanent_filter=)`; any other kind → `await user_dm.replay_datasources([descriptor])`.
          A descriptor that fails is logged by name and type (never its values) and skipped —
          the same tolerance as replay_datasources. Store the DatasetManager and return it.
          Raises UnknownDatasetContextError when the agent's own DatasetManager declares no such
          context. The profile is read from the agent's own DatasetManager, never from a bound
          session one."""

      def add_query_slugs(
          self, dataset_manager: DatasetManager, query_slugs: Sequence["ExtraQuerySlug"]
      ) -> tuple[list[str], list[str]]:
          """Register each slug with `dataset_manager.add_query(name, slug, description=...)`.
          A dataset name already in the catalog is skipped, never overwritten.
          Returns (added dataset names, skipped dataset names)."""
  ```

### Module 4: AgentTalk PATCH branch and POST resolution

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/agent.py`
- **Responsibility**: Expose activation over HTTP and bind the right catalog on each chat turn.
- **Depends on**: M2, M3.
- **Interface Skeleton**:
  ```python
  # parrot/handlers/agent.py  (modifies AgentTalk; patch verified: agent.py:2266, post binding: agent.py:1936)
  class AgentTalk(SafeUploadMixin, BaseView):
      async def _setup_dataset_context(
          self, agent: AbstractBot, data: Dict[str, Any], request_session: Any
      ) -> Union[web.Response, Dict[str, Any]]:
          """Dataset-context branch of PATCH. Validates `dataset_context`/`query_slugs` with
          DatasetContextRequest (400 on ValidationError), requires a PandasAgent (400),
          then: clears the pointer when `dataset_context` is explicitly null; otherwise resolves the target
          context (the requested one, else the active one), gets its DatasetManager through
          `configure_dataset_manager` (404 on UnknownDatasetContextError), sets the pointer when a
          context was requested, and adds the extra slugs. Returns the summary dict of §2, or an
          error response. Never logs slug descriptions or datasource credentials."""

      async def _resolve_dataset_context(
          self, agent: AbstractBot, data: Dict[str, Any], request_session: Any
      ) -> Optional[str]:
          """Pop `dataset_context` from a POST body and return the effective context for this turn:
          the popped value when it matches CONTEXT_NAME_PATTERN (ValueError otherwise), else the
          session's active context. Always pops, for every agent type. Returns None for a
          non-PandasAgent. A pointer naming a context the agent no longer declares is cleared
          and None is returned."""
  ```
  Call sites:
  - `patch()`: run `_setup_dataset_context` when `"dataset_context" in data or "query_slugs" in data`, before the
    tool branch. When the body has no tool keys, return its summary with status 200; when it has, merge
    the summary into the tool branch's response.
  - `patch()` PBAC: parse the body **before** the access check (today the check at `agent.py:2302` runs
    first) and pick the action from it — `agent:chat` when the body carries dataset keys and no tool key
    (`tools`, `mcp_servers`, `tool_config`); `agent:configure` in every other case, including an empty
    body (the `refresh_data` branch) and a body with both dataset and tool keys. The check still runs
    before the agent is resolved and before anything is written to the session.
  - `post()`: call `_resolve_dataset_context` right after the client-supplied `tenant` is dropped
    (`agent.py:1768`); a `ValueError` returns 400. Pass the result as `context=` to
    `configure_dataset_manager` (`agent.py:1936`); `UnknownDatasetContextError` returns 404.

### Module 5: Dataset endpoints honour the context

- **Path**: `packages/ai-parrot-server/src/parrot/handlers/datasets.py`
- **Responsibility**: Make the dataset REST endpoints act on the context catalog.
- **Depends on**: M3.
- **Interface Skeleton**:
  ```python
  # parrot/handlers/datasets.py  (modifies DatasetManagerHandler._get_dataset_manager, :164)
  async def _get_dataset_manager(self, agent_id: str) -> DatasetManager:
      """Effective context = the `dataset_context` query parameter (validated against
      CONTEXT_NAME_PATTERN), else the session's active context for the agent.
      Without one: unchanged. With one: resolve the agent from BotManager (KeyError when absent,
      as today) and return `user_objects_handler.configure_dataset_manager(session, agent,
      agent.name, context=...)`.
      Raises ValueError for an invalid context name and UnknownDatasetContextError for an
      undeclared one."""
  ```
  Error mapping: each HTTP method of `DatasetManagerHandler` that calls `_get_dataset_manager` already
  has a `try/except KeyError` returning 404; add `UnknownDatasetContextError` → 404 and, for the context
  name, `ValueError` → 400 next to it. A stale session pointer (active context no longer declared) is
  cleared and the default catalog is returned, never an error.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_config_accepts_contexts` | M1 | `DatasetManagerConfig` validates a `contexts` mapping of query-slug and table descriptors |
| `test_config_rejects_bad_context_name` | M1 | a name outside `CONTEXT_NAME_PATTERN` raises `ValidationError` |
| `test_config_rejects_duplicate_names_in_context` | M1 | duplicate datasource names inside one context are rejected; the same name in two contexts is accepted |
| `test_secret_paths_finds_context_secrets` | M1 | `secret_paths(DatasetManager.config_schema(...).schema, params)` returns `contexts.<name>.<i>.dsn` / `.credentials` next to `datasources.<i>.dsn` |
| `test_register_dataset_manager_assigns_contexts` | M1 | `_register_dataset_manager` sets `contexts` on a reused and on a newly built `DatasetManager` and does not replay them |
| `test_context_request_coerces_bare_slug` | M2 | `"query_slugs": ["a_slug"]` becomes one `ExtraQuerySlug` |
| `test_context_request_rejects_invalid` | M2 | bad context name, bad slug, more than 20 slugs, unknown key |
| `test_context_request_clears_context` | M2 | `{"dataset_context": null}` sets `clears_context`; an absent key does not |
| `test_extra_slug_dataset_name` | M2 | slug with `.`/`-`/`:` yields a valid identifier name |
| `test_context_dm_built_from_profile_only` | M3 | the context `DatasetManager` holds the profile's datasets and none of the agent's base entries |
| `test_context_dm_reused_from_session` | M3 | a second call returns the same instance and does not replay |
| `test_contexts_isolated_per_key` | M3 | `verizon` and `pokemon` get different instances under different keys; default key untouched |
| `test_unknown_context_raises` | M3 | `UnknownDatasetContextError` |
| `test_add_query_slugs_skips_existing` | M3 | existing name skipped and reported, new one added |
| `test_active_context_pointer_roundtrip` | M3 | set, get, clear |

### Integration Tests

| Test | Description |
|---|---|
| `test_patch_activates_context` | `PATCH {"dataset_context": "verizon"}` returns 200 with the profile's dataset names and stores the DM and the pointer in the session |
| `test_patch_context_with_extra_slugs` | extra slugs are added to the context catalog; a repeated PATCH reports them as skipped |
| `test_patch_switch_context_keeps_each_catalog` | activate `verizon` + extra slug, activate `pokemon`, re-activate `verizon`: the extra slug is still there and absent from `pokemon` |
| `test_patch_clear_context` | `{"dataset_context": null}` removes the pointer |
| `test_patch_unknown_context_404` / `test_patch_non_pandas_agent_400` / `test_patch_invalid_payload_400` | error mapping |
| `test_patch_tools_only_unchanged` | a body with only tool keys never reaches the dataset branch |
| `test_patch_pbac_action_by_body` | dataset keys only → the access check is called with `agent:chat`; tool keys, both, or an empty body → `agent:configure`; a denied check writes nothing to the session |
| `test_post_uses_active_context` | the turn binds the active context's `DatasetManager` |
| `test_post_explicit_context_wins` | body `dataset_context` overrides the pointer and is not forwarded to the agent method |
| `test_post_stale_pointer_falls_back` | pointer to an undeclared context is cleared; default catalog bound |
| `test_datasets_handler_honours_context` | `GET /agents/datasets/{id}?dataset_context=verizon` lists the context catalog; without the parameter and with an active pointer, the same |

### Validation Contract

tests:
- packages/ai-parrot/tests/tools/dataset_manager/test_dataset_contexts.py
- packages/ai-parrot/tests/tools/dataset_manager/test_dataset_manager_config.py
- packages/ai-parrot/tests/tools/test_config_schema.py
- packages/ai-parrot/tests/tools/dataset_manager/test_replay_datasources.py
- packages/ai-parrot/tests/handlers/test_user_objects_handler.py
- packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py
- packages/ai-parrot-server/tests/handlers/test_datasets_clone.py
- packages/ai-parrot-server/tests/test_agenttalk_dataset_router.py
markers: none

> `test_dataset_contexts.py` (M1, M2) and `test_dataset_context_profiles.py` (M3–M5) are created by this
> feature. The other five exist and pass on the base commit (57 passed, 2026-12-03).

### Test Data / Fixtures

```python
@pytest.fixture
def contexts() -> dict[str, list[dict]]:
    return {
        "verizon": [{"kind": "query_slug", "name": "vz_sales", "slug": "vz_sales_daily"}],
        "pokemon": [{"kind": "query_slug", "name": "pk_sales", "slug": "pk_sales_daily"}],
    }
```

Query-slug descriptors register through `add_query`, which does not fetch, so no test touches a
database. A test that uses another kind patches `DatasetManager.replay_datasources` with an
`AsyncMock`, as `test_replay_datasources.py` does.

---

## 5. Acceptance Criteria

- [ ] AC 1 — An agent whose `dataset_manager` config declares `contexts` exposes them on its own
      `DatasetManager.contexts`; an invalid context name or a duplicate dataset name inside a context is
      rejected by `DatasetManagerConfig`.
- [ ] AC 2 — `PATCH /api/v1/agents/chat/{agent_id}` with `{"dataset_context": "<name>"}` returns 200 and the
      context's dataset names; the next `POST` without `dataset_context` answers from that catalog only.
- [ ] AC 3 — With a context active, none of the agent's base datasets is in the bound catalog; with no
      context, behaviour is byte-for-byte the current one.
- [ ] AC 4 — `query_slugs` sent in the `PATCH` are added and nothing is removed or overwritten; payloads
      with an invalid slug, more than 20 slugs or an unknown key return 400.
- [ ] AC 5 — Extra slugs added under one context are absent from another and present again when the
      first is re-activated in the same session.
- [ ] AC 6 — A `POST` carrying `dataset_context` uses that context regardless of the pointer, and the key is not
      forwarded to the agent method.
- [ ] AC 7 — Unknown context returns 404; a non-`PandasAgent` returns 400 on `PATCH`.
- [ ] AC 8 — `/api/v1/agents/datasets/{agent_id}` lists and mutates the context catalog when a context is
      named or active.
- [ ] AC 9 — A `PATCH` with only tool/MCP keys, or with no recognised keys, behaves exactly as before.
- [ ] AC 10 — A `PATCH` carrying only `dataset_context` / `query_slugs` is authorized with the
      `agent:chat` action; any body with a tool/MCP key, and the `refresh_data` branch, still require
      `agent:configure`.
- [ ] AC 11 — A secret field (`dsn`, `credentials`, `api_key`, `access_token`) inside a context
      descriptor is found by `secret_paths` and therefore vaulted and masked exactly like one in
      `datasources`.
- [ ] All tests in the Validation Contract pass.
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

Paths below are relative to `packages/ai-parrot/src/` (core) or `packages/ai-parrot-server/src/` (server).

### Verified Imports

```python
from parrot.tools.dataset_manager.config import DatasetManagerConfig, DatasourceSpec  # core config.py:115, :131
from parrot.tools.dataset_manager import DatasetEntry, DatasetManager  # used as `..tools.dataset_manager` in server handlers/datasets.py:32
from parrot.models.datasets import DatasetPatchRequest, DatasetQueryRequest  # core models/datasets.py:26, :38
from parrot.handlers.user_objects import UserObjectsHandler  # server handlers/user_objects.py:26
from parrot.bots.data import PandasAgent  # core bots/data.py; imported lazily inside AgentTalk.post (agent.py:1933)
from navigator_session import get_session  # server handlers/datasets.py:21
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator  # core config.py:8
```

### Existing Class Signatures

```python
# core: parrot/tools/dataset_manager/config.py
class _DatasourceBase(BaseModel):            # :14  (extra="forbid"; name, description, metadata, is_active)
class QuerySlugDatasource(_DatasourceBase):  # :22  kind: Literal["query_slug"]; slug: str; permanent_filter
DatasourceSpec = Annotated[Union[...], Field(discriminator="kind")]  # :115
class DatasetManagerConfig(BaseModel):       # :131 (extra="forbid")
    datasources: list[DatasourceSpec] = Field(default_factory=list)  # :140
    def _validate_unique_names(self) -> "DatasetManagerConfig":      # :143 (model_validator mode="after")

# core: parrot/tools/dataset_manager/tool.py
class DatasetManager(AbstractToolkit):
    config_model = DatasetManagerConfig      # :690
    def __init__(self, df_prefix: str = "df", generate_guide: bool = True,
                 include_summary_stats: bool = False, auto_detect_types: bool = True,
                 policy_guard=None, dataplane_guard=None, usage_rules: Optional[str] = None,
                 expose_admin_tools: bool = False, **kwargs):  # :741-752
    self._datasets: Dict[str, DatasetEntry] = {}               # :761
    def add_query(self, name: str, query_slug: str, description: Optional[str] = None,
                  metadata: Optional[Dict[str, Any]] = None, is_active: bool = True, ...) -> str:  # :1686
    async def replay_datasources(self, datasources: Sequence[Any]) -> list[str]:  # :2373
        # accepts models or dicts; a failing entry is logged and skipped; returns registered names
    def list_dataframes(self) -> Dict[str, Dict[str, Any]]:    # :2649

# core: parrot/interfaces/tools.py
async def _register_dataset_manager(self, spec: ToolkitSpec, params: dict[str, Any]) -> list[str]:  # :331
    datasources = params.pop("datasources", [])                # :334
    existing = getattr(self, "_dataset_manager", None)         # :335 — reused when it is a DatasetManager
    await dataset_manager.replay_datasources(datasources)      # :345

# core: parrot/bots/data.py
class PandasAgent:
    @property
    def _dataset_manager(self) -> Optional[DatasetManager]:    # :674 — the bound session DM inside a scope, else the agent's own
    def session_dataset_manager_scope(self, dm: DatasetManager) -> Iterator[DatasetManager]:  # :692
    # the agent's own DatasetManager is stored at self.__dict__["_agent_dataset_manager"]  (:684, :689)

# server: parrot/handlers/user_objects.py
class UserObjectsHandler:                                      # :26
    def get_session_key(self, agent_name: str, manager_type: str) -> str:  # :54 → "{agent_name}_{manager_type}"
    async def configure_dataset_manager(self, request_session: Any, agent: "PandasAgent",
                                        agent_name: str = None) -> DatasetManager:  # :283
        # :312-320 returns an existing session DM; :323-328 builds DatasetManager(df_prefix, generate_guide,
        # auto_detect_types) from the agent DM; :335-369 copies the agent's entries; :372-374 stores it

# server: parrot/handlers/agent.py
class AgentTalk(SafeUploadMixin, BaseView):                    # :139
    def user_objects_handler(self) -> UserObjectsHandler:      # :162 (property)
    async def _filter_datasets_for_user(self, dataset_manager: Any) -> None:  # :367
    async def _get_user_session(self, data: dict) -> tuple[...]:  # :979 — pops user_id, session_id
    async def _setup_agent_tools(self, agent, data, request_session) -> Union[web.Response, None]:  # :1084
    async def post(self):                                      # :1586
        # :1768 drops client-supplied "tenant"; :1933-1938 PandasAgent check + configure_dataset_manager;
        # :2033/:2047/:2068 forward the remaining body as **data to the agent method
    async def patch(self):                                     # :2266
        # :2302-2307 PBAC agent:configure; :2313-2316 body parse; :2327 has_tool_config; :2350 refresh_data branch

# server: parrot/handlers/datasets.py
async def _resolve_dataset_manager(request, agent_id: str, session_key: str, logger) -> DatasetManager:  # :93
    # agent lookup: bot_manager._bots.get(agent_id) (:127); raises KeyError(agent_id) when absent
class DatasetManagerHandler(BaseView):                         # :143
    async def _get_dataset_manager(self, agent_id: str) -> DatasetManager:  # :164
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `DatasetManagerConfig.contexts` | Agent Studio schema | `DatasetManager.config_model` | core `tool.py:690` |
| `DatasetManagerConfig.contexts` | Studio secret split | `secret_paths` → `tooling_store.py:157` | core `config_schema.py:169` |
| `DatasetManager.contexts` | `_register_dataset_manager` | attribute assignment | core `interfaces/tools.py:331` |
| `configure_dataset_manager(context=)` | `DatasetManager.add_query` (query_slug) | method call | core `tool.py:1686` |
| `configure_dataset_manager(context=)` | `DatasetManager.replay_datasources` (other kinds) | awaited call | core `tool.py:2373` |
| `add_query_slugs` | `DatasetManager.add_query` | method call | core `tool.py:1686` |
| `AgentTalk._setup_dataset_context` | `AgentTalk.patch` | new branch before `has_tool_config` | server `agent.py:2327` |
| `AgentTalk._resolve_dataset_context` | `AgentTalk.post` | call after the `tenant` drop | server `agent.py:1768` |
| context `DatasetManager` | `PandasAgent.session_dataset_manager_scope` | unchanged binding | server `agent.py:1944` |

### Does NOT Exist (Anti-Hallucination)

- ~~`DatasetContextRequest`, `ExtraQuerySlug`~~ — not in `parrot/models/datasets.py`; created by M2
- ~~`DatasetManagerConfig.contexts`, `DatasetManager.contexts`~~ — created by M1
- ~~`UserObjectsHandler.get_dataset_session_key` / `get_active_dataset_context` / `set_active_dataset_context` / `add_query_slugs`~~ — created by M3
- ~~`AgentTalk._setup_dataset_context` / `_resolve_dataset_context`~~ — created by M4
- ~~a `dataset_context` key read anywhere in `handlers/agent.py`~~ — `grep -n '"dataset_context"' handlers/agent.py` is empty; an unpopped `dataset_context` would flow into the agent method through `**data`
- ~~`DatasetManager.replace_datasets()` / `clear()` / `set_context()`~~ — no bulk-replace API; a context gets a fresh instance instead
- ~~`parrot/models/datasets.py` in ai-parrot-server~~ — the module lives in the **core** distribution
- ~~`PandasAgent.dataset_contexts`~~ — the mapping lives on the agent's `DatasetManager`, not on the agent
- ~~a context/profile table in the database~~ — none; the registry is the agent config

### Edit Sites (Blueprint Anchors)

Verified against: `8cd44daa4a`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/tools/config_schema.py` | MODIFY | `            prop_schema = properties.get(key)` (inside `secret_paths.walk_object`) | `config_schema.py:206` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/config.py` | MODIFY | `datasources: list[DatasourceSpec] = Field(default_factory=list)` | `config.py:140` | 1 |
| `packages/ai-parrot/src/parrot/tools/dataset_manager/tool.py` | MODIFY | `expose_admin_tools: bool = False,` | `tool.py:750` | 1 |
| `packages/ai-parrot/src/parrot/interfaces/tools.py` | MODIFY | `datasources = params.pop("datasources", [])` | `tools.py:334` | 1 |
| `packages/ai-parrot/src/parrot/models/datasets.py` | MODIFY | `class DatasetQueryRequest(BaseModel):` | `datasets.py:38` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/user_objects.py` | MODIFY | `async def configure_dataset_manager(` | `user_objects.py:283` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `action="agent:configure",` | `agent.py:2304` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `has_tool_config = any(key in data for key in ("tools", "mcp_servers", "tool_config"))` | `agent.py:2327` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `if data.pop("tenant", None) is not None:` | `agent.py:1768` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/agent.py` | MODIFY | `user_dataset_manager = await self.user_objects_handler.configure_dataset_manager(` | `agent.py:1936` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/datasets.py` | MODIFY | `async def _get_dataset_manager(self, agent_id: str) -> DatasetManager:` | `datasets.py:164` | 1 |
| `packages/ai-parrot/tests/tools/dataset_manager/test_dataset_contexts.py` | CREATE | — | — | — |
| `packages/ai-parrot-server/tests/handlers/test_dataset_context_profiles.py` | CREATE | — | — | — |
| `wiki/tools/dataset-context-profiles.md` | CREATE | — | — | — |
| `wiki/server/API_ENDPOINTS.md` | MODIFY | `## Agents (NextStop)` (the page has no AgentTalk section; add one before this heading) | `API_ENDPOINTS.md:78` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Mirror the tool branch of `AgentTalk.patch` (`_setup_agent_tools`): a private helper returns either an
  error `web.Response` or the result, and `patch()` builds the summary.
- Session objects are stored as live Python objects in the user session, exactly as the default
  `DatasetManager` and the session `ToolManager` are today.
- Read the profile from the agent's **own** `DatasetManager` (`agent.__dict__["_agent_dataset_manager"]`,
  or `agent._dataset_manager` when no session scope is bound). `configure_dataset_manager` is called
  before the turn binds a scope, so the property is safe there.
- Pydantic v2 models with `extra="forbid"` for client payloads; `self.logger`, never `print`.

### Known Risks / Gotchas

- **`dataset_context` reaching the agent method.** `post()` forwards the remaining body as `**data`
  (`agent.py:2033`). `_resolve_dataset_context` must pop `dataset_context` for every agent type, before any
  early return.
- **Eager vs lazy.** `replay_datasources` fetches `query_slug` and `sql` descriptors immediately
  (`add_dataset`); contexts therefore register query slugs with `add_query` instead. A `sql`
  descriptor in a context still runs its query on activation; prefer `query_slug` or `table` in
  dashboard profiles.
- **Registration is tolerant.** A failing descriptor is logged and skipped, so activation can
  succeed with a partial catalog. The `PATCH` response lists the registered dataset names so the
  frontend can detect a missing one; activation with zero registered datasets still returns 200.
- **`table` descriptors open a connection** during `replay_datasources` (schema prefetch). The cost is
  paid once per session and context, on the `PATCH` — or on the first `POST` when the context was never
  activated in this session.
- **PBAC action depends on the body.** `patch()` must parse the body before the access check and must
  not fall back to `agent:chat` on a parse failure: an unparseable or empty body keeps
  `agent:configure`, as today.
- **PBAC filtering mutates the session catalog.** `_filter_datasets_for_user` removes denied datasets
  in place on every turn; this applies to context catalogs as it does to the default one.
- **Session key vs agent name.** `AgentTalk` keys by `agent.name`; `DatasetManagerHandler` keys the
  default catalog by the URL `agent_id`. M5 keys context catalogs by `agent.name` so both handlers meet
  on the same instance; the default-catalog key is left as is.
- **Secrets inside contexts.** `secret_paths` walked only declared `properties`, so before M1 a `dsn` in
  `contexts.<name>[i]` was invisible to the Studio secret split and stored in clear (verified
  2026-12-03 with a scratch run). M1 fixes the walker; it does not touch `_named_secret_paths`.
- **Stale profile.** A context catalog already in the session is not rebuilt when the agent config
  changes (see Non-Goals).
- **Extra slugs are not checked for existence** at `PATCH` time; `add_query` registers lazily and a wrong
  slug fails when the agent fetches it. Same behaviour as `POST /api/v1/agents/datasets/{agent_id}`.
- **Concurrent first activation** of one context by two requests builds the catalog twice; the last
  write wins. Both instances are equivalent (no extra slugs can exist yet).

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: agenttalk-dataset-context-profiles
entries:
  - id: dataset-contexts-are-declared-in-agent-config
    statement: A dataset context is declared in the agent's dataset_manager configuration and a client selects it by name; a client never supplies the datasource definitions of a context.
    relation: requires
    about: [tools]
    targets: ["file:packages/ai-parrot/src/parrot/tools/dataset_manager/config.py"]
    contradicts: []
    supersedes: []
    rationale: The client must not decide which tables or SQL an agent can read; reusing the FEAT-593 datasource list keeps one registry, editable from Agent Studio.
    rejected_alternatives: ["client sends dataset definitions in the PATCH", "profiles table in the database", "standalone YAML file per agent"]
  - id: active-dataset-context-replaces-base-catalog
    statement: While a dataset context is active the agent's catalog is that context's session DatasetManager only; the agent's base datasets are not merged into it.
    relation: constrains
    about: [server]
    targets: ["file:packages/ai-parrot-server/src/parrot/handlers/user_objects.py"]
    contradicts: []
    supersedes: []
    rationale: A dashboard agent must not answer with figures from another source; one DatasetManager per context also keeps client-added slugs scoped to their context.
    rejected_alternatives: ["merge base and context datasets", "per-profile include_base flag", "one shared session DatasetManager rebuilt on every switch"]
```

## Worktree Strategy

- **Isolation**: one feature worktree for this spec; `sdd-coder` gives each task its own sub-worktree.
- **Module dependency graph**:
  - M2 → M1: imports `CONTEXT_NAME_PATTERN` from `dataset_manager/config.py`.
  - M3 → M1: reads `DatasetManager.contexts`. M3 → M2: `add_query_slugs` takes `ExtraQuerySlug`.
  - M4 → M2, M3: validates with `DatasetContextRequest`, calls the M3 methods.
  - M5 → M3: calls `configure_dataset_manager(context=)` and the pointer getter.
  - M4 and M5 have no edge between them and run concurrently.
- **Shared files**: none across modules (each module owns its source files). The two new test files are
  shared: `test_dataset_contexts.py` by M1 and M2, `test_dataset_context_profiles.py` by M3, M4 and M5 —
  tasks appending to the same test file are serialized.
- **Exclusive resources**: none (no lockfile, migration or native build).
- **Cross-feature dependencies**: none.

---

## Consequences

<!-- decision-audit: input_digest=sha256:d745190ea4b0ab8837659d385c35a017e5e4a973c55932bb23b9524b057939bf evaluation_digest=sha256:fbcd239d0346d63bf24d98d8ddaa0631817578149cda48ec71e29f77e001eef1 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, server, skills, tools
- Unmapped tags: agenttalk, dataset-manager, pandas-agent, session
- Targets resolved: 2/2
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
      "auth",
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 2,
    "targets_total": 2,
    "unmapped_tags": [
      "agenttalk",
      "dataset-manager",
      "pandas-agent",
      "session"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:fbcd239d0346d63bf24d98d8ddaa0631817578149cda48ec71e29f77e001eef1",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:d745190ea4b0ab8837659d385c35a017e5e4a973c55932bb23b9524b057939bf",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:0108dec5f5426c6aa19faf21da5f148b927c8a99307a513f1aa64f6ff9adeb74",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Who defines a context's datasets — *Resolved by the user (2026-12-03)*: the server; the frontend
      sends only the identifier.
- [x] Query slugs sent by the frontend — *Resolved by the user (2026-12-03)*: added to the catalog,
      never a replacement.
- [x] Where the registry lives — *Resolved by the user (2026-12-03)*: the agent's `dataset_manager`
      configuration (`contexts`, next to `datasources`).
- [x] Base datasets when a context is active — *Resolved by the user (2026-12-03)*: replaced.
- [x] Lifetime of extra slugs — *Resolved by the user (2026-12-03)*: they live with their context
      (one session `DatasetManager` per context).
- [x] PBAC action for the dataset-context branch — *Resolved from the repository's policy set
      (2026-12-03)*: `agent:chat`. `policies/agents.yaml` documents `agent:configure` as "change agent
      tools or MCP server configuration" and grants it only to senior engineers, DevOps and superusers,
      and `policies/defaults.yaml` denies by default, so a dashboard user holding only `agent:chat`
      would get 403 on activation. Selecting a server-declared context and adding a query slug grant
      nothing beyond what `POST /api/v1/agents/datasets/{agent_id}` already allows an authenticated
      user. Tool/MCP configuration keeps `agent:configure`. The policies deployed in production are
      not in this repository and were not inspected.
- [x] Request key name — *Resolved by the user (2026-12-03)*: `dataset_context` on `PATCH`, on `POST`
      and as the query parameter of the dataset endpoints (not `context`).

---

## 9. Design Research Cross-Check

> Status: skipped (no accepted exploration document and no intake run — the spec was written from an
> in-conversation design discussion)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/tools/dataset-context-profiles.md` — create: declaring `contexts` in the agent's
    `dataset_manager` config, the activation flow, session keys, the request/response contract, and the
    frontend contract (one `session_id` per dashboard so conversation history does not mix contexts).
  - `wiki/server/API_ENDPOINTS.md` — update: the `dataset_context` / `query_slugs` keys of
    `PATCH /api/v1/agents/chat/{agent_id}`, the `dataset_context` key of `POST`, and the `dataset_context` query
    parameter of `/api/v1/agents/datasets/{agent_id}`.
- **API modules**:
  - `parrot.tools.dataset_manager.config`
  - `parrot.handlers.user_objects`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-03 | Jesus Lara | Initial draft |
| 0.2 | 2026-12-03 | Jesus Lara | Request key renamed to `dataset_context`; dataset-context branch authorized with `agent:chat`; open questions resolved; approved |
| 0.3 | 2026-12-03 | Jesus Lara | /sdd-task gap: M1 also extends `secret_paths` to dict-valued fields (AC 11); context names start with a letter |
| 0.4 | 2026-12-03 | Jesus Lara | /sdd-task gap: `replay_datasources` fetches query slugs eagerly; context query slugs register lazily via `add_query` |
| 0.5 | 2026-12-04 | Jesus Lara | Review fixes requested by the user, extending the edit sites: dataset tool calls are redirected to the bound session catalog (`tools/toolkit.py`, `dataset_manager/tool.py`, `bots/data.py`), for the default catalog too; the in-process REPL clone drops base frames (`tools/pythonpandas.py`); dataset PBAC covers lazy and protected entries (supersedes "PBAC unchanged"); user-added query slugs are recorded as session data and restored; the HITL resume binds the session catalog |
| 0.6 | 2026-12-04 | Jesus Lara | Major security findings fixed on request: the session REPL is a request-local redirect instead of a registry swap; composite datasets are rebound to the session catalog; one fail-closed dataset PBAC filter (`handlers/dataset_policy.py`) covers chat turns, the PATCH summary and the dataset endpoints (`503` when it cannot be evaluated; denied entries are set aside, not deleted); dataset endpoints also enforce agent access; the suspended execution records its dataset context |
| 0.7 | 2026-12-04 | Jesus Lara | issue:76c448c780dd fixed on request: `tool_manager` / `enable_tools` of bots and LLM clients are context-bound attributes (`tools/context_bound.py`) and AgentTalk binds them per request; the `clients/base.py` change was approved by the user |
| 0.8 | 2026-12-04 | Jesus Lara | issue:517dcf1af2aa fixed on request: the Telegram wrapper's singleton-agent mode binds the user's `ToolManager` context-locally instead of assigning it to the shared agent |
