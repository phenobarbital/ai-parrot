---
title: "Skills system: discovery, toolkits and mixin"
summary: "How AI Parrot discovers file based skills (single file and composite SKILL.md), exposes them through two toolkits, and wires them into a bot with SkillRegistryMixin."
---

# Skills system: discovery, toolkits and mixin

## Purpose

Skills are lightweight, on-demand behavioral instructions an agent can load at
runtime. The system is two-tier: a static `<available_skills>` index is injected
into the system prompt, and the full skill body (plus any bundled assets) is
retrieved only when the model asks for it, or when the user types a
deterministic `/trigger` command.

There are two independent skill stores:

- **File based skills** — Markdown files with YAML frontmatter, held in a
  `SkillFileRegistry`. This is what `/trigger` commands, `load_skill` and
  `read_skill_asset` operate on.
- **DB backed skill registry** — a versioned, searchable `SkillRegistry`
  (namespace `{org_id}/{agent_id}`) that agents can write to with
  `document_skill` / `update_skill`.

`SkillRegistryMixin` ties both into an `AbstractBot`. Tenant specific skill
trees are an opt in layer on top of the file registry; they are documented in
[Per tenant skills](per-tenant-skills.md) and only summarized here.

Source root: `packages/ai-parrot/src/parrot/skills/`.

## Public API

Everything below is re-exported from [`parrot.skills`](ref:parrot.skills).

- [`parrot.skills.parsers`](ref:parrot.skills.parsers) —
  `parse_skill_file(file_path, *, max_tokens=None)` parses one `.md` file;
  `parse_skill_directory(skill_dir, *, max_tokens=None)` parses a composite
  skill and sets `assets_dir`; `discover_skills_in_dir(..., max_tokens=None,
  rejects=None)` scans one directory (non-recursively), records rejected
  entries when asked, and is the shared discovery routine.
- [`parrot.skills.loader`](ref:parrot.skills.loader) — `SkillsDirectoryLoader(paths, logger=None)` with
  `await discover()` and `await load_into(registry) -> int`.
- [`parrot.skills.file_registry`](ref:parrot.skills.file_registry) — `SkillFileRegistry(skills_dir, learned_dir=None)`
  with `await load()`, `get(trigger)`, `get_by_name(name)`, `add(skill)`,
  `list_skills()` and `has_trigger(trigger)`.
- [`parrot.skills.tools`](ref:parrot.skills.tools) — `SkillFileToolkit`, `SkillRegistryToolkit` and the
  `create_skill_tools(...)` factory.
- [`parrot.skills.mixin`](ref:parrot.skills.mixin) — `SkillRegistryMixin` and `SkillRegistryHooks`.
- [`parrot.skills.store`](ref:parrot.skills.store) — the DB backed `SkillRegistry`;
  `await configure(extraction_llm=None, embedding_model=None, *, share_embedding_model=False)`
  and `await cleanup()`.
- [`parrot.embeddings.registry`](ref:parrot.embeddings.registry) — `EmbeddingRegistry`, whose
  `await acquire_skill_encoder(model_name, *, loader)` returns a `SkillEncoderLease`
  used by the store to share local encoder weights.
- `parrot.skills.middleware` exposes `create_skill_trigger_middleware`, and
  `parrot.skills.prompt` exposes `render_skills_prompt_layer`; both are
  re-exported from [`parrot.skills`](ref:parrot.skills), along with the per tenant helpers
  (`SkillView`, `validate_tenant_id`, `current_skill_tenant`, ...).

### Skill layouts

`discover_skills_in_dir` recognises two layouts per directory:

| Layout | Path | Parsed by |
|---|---|---|
| Single file | `{dir}/{name}.md` | `parse_skill_file` |
| Composite | `{dir}/{name}/SKILL.md` plus adjacent files | `parse_skill_directory` |

A composite skill's `SkillDefinition.assets_dir` is the skill directory;
single file skills have `assets_dir = None`. Entries that are neither a `.md`
file nor a directory containing `SKILL.md` are silently skipped, and a
malformed skill is logged as a warning and skipped, so one bad file never
aborts discovery.

Frontmatter read by `parse_skill_file`: `name` and `description` are required
and `triggers` must be present (it may be an empty list, or a single string).
Optional keys: `source`, `version`, `category`, `priority` (default 90),
`global_only`, `suggestions`. The parser counts the body with `cl100k_base`
(frontmatter excluded) and rejects it when it exceeds the effective cap. The
default is `1500` tokens. Cap precedence is the agent's `skill_max_tokens`
when set, then deployment `SKILL_MAX_TOKENS`, then the `1500` fallback. The
same resolved cap is used for the global, learned, and tenant skill trees; it
is not a per-skill or per-tenant setting.

The cap is enforced by `parse_skill_file`, not by a Pydantic model validator.
Discovery continues after a bad file: it logs a warning and exposes a
structured `SkillLoadReject` (`token_limit` or `invalid`) through
`agent.skill_load_report()`. Inspect that report's effective `max_tokens`,
`loaded`, and `rejected` fields when a deployed skill is missing.

A leading known `/trigger` is detected for every request, including agents
without a legacy prompt pipeline. It strips the command only from the text sent
to the model; the canonical request remains unchanged for events and memory.
The activated body is request-local and lasts exactly one message. A message
that is only a trigger reaches the model as `Apply the '<name>' skill.` and is
not routed. Internal router calls do not see or consume the activated skill. See
[Skill routing and trigger caching](skill-routing-and-caching.md) for routing
and cache configuration.

### The two toolkits

`SkillFileToolkit(file_registry, learned_dir=None, max_asset_bytes=64 * 1024, *, view_provider=None)`
exposes, with tool names equal to method names:

- `list_skill_commands` — live listing of skills with descriptions and triggers.
- `load_skill(name)` — returns the skill body; metadata carries `assets` and
  `is_composite`.
- `read_skill_asset(skill_name, asset)` — sandboxed reader for a bundled
  asset; path traversal is rejected, `SKILL.md` is reserved for `load_skill`,
  and output is truncated at `max_asset_bytes`.
- `save_learned_skill(name, description, content, triggers, category)` —
  writes `{learned_dir}/{safe_name}.md` and hot adds it. Hidden when
  `learned_dir` is `None`.

`SkillRegistryToolkit(registry, agent_id, include_write_tools=True, *, registry_provider=None)`
exposes `search_skills`, `read_skill`, `list_skills` and, only when
`include_write_tools` is true, `document_skill` and `update_skill`.

### Factory

```python
def create_skill_tools(
    registry: SkillRegistry,
    agent_id: str,
    include_write_tools: bool = True,
    file_registry: Optional["SkillFileRegistry"] = None,
    learned_dir: Optional[Path] = None,
    *,
    view_provider: Optional[Callable[[], Any]] = None,
    registry_provider: Optional[Callable[[], Optional[SkillRegistry]]] = None,
) -> List[AbstractTool]
```

It always includes the `SkillRegistryToolkit` tools, and adds the
`SkillFileToolkit` tools only when `file_registry` is given.

## Configuration & Parameters

### Where the registry looks

`SkillFileRegistry` is eager: `load()` scans `skills_dir` (excluding the
`learned` subdirectory) and `learned_dir` (default `skills_dir / "learned"`).
It indexes skills by name and by trigger. Collisions are resolved by dropping:

- a name present in both authored and learned trees: both are skipped and an
  error is logged;
- a duplicate name: the later one is skipped;
- a trigger already registered: that trigger is skipped for the later skill.

### `SkillRegistryMixin` attributes

| Attribute | Default | Meaning |
|---|---|---|
| `enable_skill_registry` | `True` | Master switch for `_configure_skill_registry()`. |
| `skill_registry_expose_tools` | `True` | Register the DB registry tools via `create_skill_tools`. |
| `skill_max_tokens` | `None` | Per-agent parser cap; falls back to `SKILL_MAX_TOKENS`, then 1500. |
| `skill_trigger_cacheable` | `False` | Make an active `/trigger` body cache-eligible when prompt caching is on. |
| `skill_registry_inject_context` | `False` | Opt in to question-routed skill context. |
| `skill_routing_threshold` | `0.44` | Minimum cosine similarity for routed skills. |
| `skill_embedding_model` | `None` | Embedding model object forwarded to `SkillRegistry.configure()`. An injected object is caller-owned: it is used as is, never enters the shared cache and is never freed by the store. |
| `share_embedding_model` | `True` | Reuse a compatible local encoder in this process. Set to `False` for a private encoder. Must be a `bool`. |
| `skill_registry_auto_extract` | `False` | Auto extract skills from conversations (expensive). |
| `skill_registry_max_context_skills` | `3` | Context injection limit. |
| `skill_registry_max_context_tokens` | `1500` | Context injection token budget. |
| `skill_paths` | `[]` | Extra directories scanned by `SkillsDirectoryLoader`. |
| `inject_skills_into_prompt` | `True` | Install the `<available_skills>` prompt layer. |
| `skill_prompt_max_entries` | `None` | Cap on layer entries; `None` means all. |
| `tenant_based` | `False` | Opt in to per tenant skill trees. |
| `tenant_id` | `None` | Instance level default tenant (lowest precedence). |

`tenant_based` and `tenant_id` can also be passed as constructor keyword
arguments. The agents directory comes from `self._agents_dir` if set, else
`parrot.conf.AGENTS_DIR`.

### What `configure()` wires up

1. `_configure_skill_registry()` builds a DB `SkillRegistry` through
   `create_skill_registry` (namespace `{org_id}/{agent_id}`, persistence under
   `AGENTS_DIR/{agent_id}/skills`) and registers its tools.
2. `_configure_skill_file_registry()` creates
   `AGENTS_DIR/{agent_id}/skills/` and `skills/learned/` if missing, loads a
   `SkillFileRegistry`, and appends the `/trigger` middleware to
   `_prompt_pipeline` when one exists.
3. If `skill_paths` is non empty, a `SkillsDirectoryLoader` hot adds those
   skills into the same registry (a temporary directory backs the registry when
   no agents directory resolves).
4. The `<available_skills>` layer is installed into `_prompt_builder`.
5. A `SkillFileToolkit` is registered whenever a file registry exists, even an
   empty one, because `save_learned_skill` can add skills mid session.

### Encoder sharing and ownership

Sharing reuses only the loaded encoder weights (and their inference limit)
inside one process. Each agent still owns its own FAISS index, persistence
directory, permissions and skills; there is no shared tenant index and no
cross process model cache.

The `SkillEncoderPin` protocol governs shared encoder access:

- **Worker claims, awaiter releases**: `SkillEncoderLease.use()` returns a `SkillEncoderPin`. The worker thread calls `pin.claim()` to transition from `reserved` to `claimed` state. If cancelled before claiming, `pin.release_if_unclaimed()` releases the pin. Once claimed, only `pin.release()` can release it.
- **Bounded inference executor**: A process-wide `ThreadPoolExecutor` with 4 workers (`_skill_embedding_executor()`) runs all synchronous encoder calls. This prevents default-executor thread blocking.
- **Tenant borrowing**: Tenant stores use `borrow_encoder_from(parent)` to pin the parent's encoder without owning it. The parent's namespace is recorded in `_borrowed_from`.

The `SkillEncoderPin` state machine:

```python
pin = lease.use()  # reserved state
# Worker thread:
if pin.claim():  # reserved -> claimed
    try:
        result = inference_function()
    finally:
        pin.release()  # claimed -> released
# Awaiter on cancellation:
pin.release_if_unclaimed()  # reserved -> released
```

Encoder ownership scenarios:

| Situation | Who owns the encoder |
|---|---|
| Mixin agent, defaults (`share_embedding_model = True`, `skill_embedding_model = None`) | The store acquires a lease on the shared encoder for the default trusted name `sentence-transformers/all-mpnet-base-v2` (default backend, device and precision) and releases it in `_cleanup_skill_registry()`. |
| Mixin agent with `share_embedding_model = False` | A private encoder, loaded off the event loop. |
| Standalone `SkillRegistry.configure()` | Private by default (`share_embedding_model=False`); pass `share_embedding_model=True` to opt in. |
| Injected object (`skill_embedding_model=...` or a non string `embedding_model=` constructor argument) | Caller owned: never shared, never freed by the store. |
| Tenant stores (`tenant_based = True`) | They borrow the global store's encoder using `borrow_encoder_from()` and pin it while they run inference; they take no extra owner and never release the parent's lease. |

```python
from parrot.skills import SkillRegistry

# Standalone, explicit opt in with the trusted default name.
registry = SkillRegistry(namespace="my_org/my_agent")
await registry.configure(share_embedding_model=True)

# Private encoder.
class PrivateAgent(SkillRegistryMixin, Agent):
    share_embedding_model = False

# Tenant borrowing
parent_registry = SkillRegistry(namespace="my_org/my_agent")
tenant_registry = SkillRegistry(namespace="my_org/my_agent/tenant1")
tenant_registry.borrow_encoder_from(parent_registry)
```

The lease is released on `cleanup()` exactly once, even if cleanup is called
twice. Queued or running inference keeps the weights alive until it finishes;
the model is freed only after the last owner and the last in-flight use exit.

### Skill identity and configuration

Skill identity follows `agent_id`:

- `skill_embedding_model` as a string is a trusted, shareable model name (e.g., `"sentence-transformers/all-mpnet-base-v2"`).
- The mixin uses `_skill_agent_id()` to resolve identity: `agent_id` if set, otherwise `name`, otherwise `"default"`.
- Legacy fallback: when `name != agent_id` and only `agents_dir/<name>/skills` exists (with no id-based tree), skills load from the legacy path with a deprecation warning.

```python
class MyAgent(SkillRegistryMixin, Agent):
    agent_id = "my_agent"  # Skills under agents_dir/my_agent/skills/
    skill_embedding_model = "sentence-transformers/all-mpnet-base-v2"  # Trusted name
```

### Per tenant skills

With `tenant_based = True`, each `AGENTS_DIR/{agent_id}/tenants/{tenant}/skills/`
tree gets its own `SkillFileRegistry` and a `SkillView` that shadows the global
tree by name and trigger. The mixin passes `current_skill_view` as
`view_provider` (and `_current_store_registry` as `registry_provider`) so the
toolkits resolve the tenant per request. Tenant resolution order in
`_resolve_tenant` is: explicit argument, `RequestContext.kwargs["tenant"]`, the
bound ContextVar, then the instance `tenant_id`. Full behavior, layout and
reload semantics are in [Per tenant skills](per-tenant-skills.md).

## Usage Examples

A bot with an agents directory skill tree:

```python
from pathlib import Path

from parrot.bots.agent import Agent
from parrot.skills import SkillRegistryMixin


class SupportAgent(SkillRegistryMixin, Agent):
    enable_skill_registry = True
    skill_paths = [Path(".agent/skills/")]
    inject_skills_into_prompt = True
```

A composite skill on disk (`triggers` may be empty; the model then reaches it
through `load_skill`):

```text
skills/
├── resumen.md                 # single file skill
└── report_builder/            # composite skill
    ├── SKILL.md
    └── template.md            # read via read_skill_asset
```

```markdown
---
name: report_builder
description: Build a weekly report from a bundled template.
triggers:
  - /report
category: workflow
---

Load the bundled template with read_skill_asset, then fill it in.
```

Using the discovery pieces directly, without a bot:

```python
import asyncio
from pathlib import Path

from parrot.skills import SkillFileRegistry, SkillsDirectoryLoader, SkillFileToolkit


async def main() -> None:
    registry = SkillFileRegistry(skills_dir=Path("skills"))
    await registry.load()

    loader = SkillsDirectoryLoader(paths=[Path(".agent/skills/")])
    count = await loader.load_into(registry)
    print(f"hot added {count} skills")

    toolkit = SkillFileToolkit(
        file_registry=registry,
        learned_dir=registry.learned_dir,
    )
    for tool in toolkit.get_tools():
        print(tool.name)


asyncio.run(main())
```

Building the full tool list with the factory:

```python
from pathlib import Path

from parrot.skills import SkillFileRegistry, create_skill_registry, create_skill_tools

registry = create_skill_registry(namespace="my_org/my_agent")
# await registry.configure() before use
file_registry = SkillFileRegistry(skills_dir=Path("skills"))

tools = create_skill_tools(
    registry=registry,
    agent_id="my_agent",
    include_write_tools=False,
    file_registry=file_registry,
    learned_dir=None,  # hides save_learned_skill
)
```

### Verify encoder sharing

Two agents alive at the same time, each with its own directory and its own
skills:

```python
class AgentA(SkillRegistryMixin, Agent):
    name = "agent_a"

class AgentB(SkillRegistryMixin, Agent):
    name = "agent_b"

a, b = AgentA(), AgentB()
a._agents_dir, b._agents_dir = Path("/tmp/a"), Path("/tmp/b")  # separate trees
await a._configure_skill_registry()
await b._configure_skill_registry()

assert a._skill_registry._embedding_model is b._skill_registry._embedding_model  # one load
await a._skill_registry.upload_skill(name="only-a", content="alpha", agent_id="a")
hits = await b._skill_registry.search_skills("alpha")
assert all(h.skill.metadata.name != "only-a" for h in hits)  # retrieval stays isolated

await a._cleanup_skill_registry()          # b keeps working
await b._skill_registry.search_skills("alpha")
await b._cleanup_skill_registry()
```

Reproducible offline measurement (a counting stub replaces the real model, so
no download is needed):

```bash
pytest packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py -k test_two_agents_one_encoder -s
```

Expected: three sessions per mode. With sharing, `constructions=1` after every
session; with `share_embedding_model = False`, `constructions` grows 1, 2, 3.
Each line also prints the session setup latency and process RSS. Those timings
and RSS values are diagnostics only; they are not acceptance criteria and make
no promise about production memory savings.

## Gotchas

- **Raw encoder cap.** Shared raw encoders are counted separately from the
  wrapper cache and capped by the same `EMBEDDING_REGISTRY_MAX_MODELS` value
  (default 10). When every slot is taken, or the key is being retired by
  `EmbeddingRegistry.clear()`, acquisition signals `skill_encoder_busy`; the
  store logs a warning and loads a private encoder instead. A new agent never
  fails because of it.
- **Retirement.** After `clear()` the existing owners and in-flight uses keep
  the model; it is freed after the last one exits.
- **Dimension mismatch.** The store reads the real encoder dimension. Persisted
  embeddings of a different size raise `ValueError` during `configure()`; the
  failed store unwinds its lease and leaves the saved files untouched.

- **`triggers` must exist.** A skill whose frontmatter lacks the `triggers` key
  fails to parse and is skipped with a warning; use `triggers: []` for a skill
  reachable only through `load_skill`.
- **Name collisions drop both skills.** If an authored and a learned skill
  share a name, `SkillFileRegistry.load()` logs an error and registers neither.
- **`SkillFileToolkit.save_learned_skill` rejects collisions** on name or
  trigger instead of overwriting.
- **The `learned` directory is reserved.** It is excluded from authored
  discovery so it is not parsed as a composite skill. In tenant trees it is
  ignored with a warning, since learned skills are global.
- **Discovery is non recursive.** Only direct children of each directory are
  considered; nested folders without `SKILL.md` are ignored.
- **`read_skill_asset` only works on composite skills,** and never returns
  `SKILL.md`; large assets are truncated at 64 KiB by default.
- **Tenant arguments are ignored when `tenant_based` is `False`.** The mixin
  logs once at debug level and uses the global view.
- **Unknown tenants fall back to the global view** with a single warning per
  tenant.
- The tool names (`load_skill`, `read_skill_asset`, ...) are referenced by the
  `<available_skills>` prompt layer; no `tool_prefix` is applied, so do not
  rename the methods in subclasses.

## Related

- [Per tenant skills](per-tenant-skills.md) — tenant trees, shadowing rules, reloads and request scoping.
- [`parrot.skills`](ref:parrot.skills) — generated API reference for the package.
