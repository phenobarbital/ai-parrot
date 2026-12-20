---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-server]
tags: [skills, embeddings, routing, tenancy, ledger-fix]
docs:
  policy: required
  pages:
    - wiki/stores/vector-stores-and-embeddings.md
    - wiki/skills/skills.md
    - wiki/skills/per-tenant-skills.md
    - wiki/skills/skill-routing-and-caching.md
  api_modules:
    - parrot.embeddings.registry
    - parrot.skills.store
    - parrot.skills.mixin
    - parrot.skills.routing
---

# Feature Specification: skills mixin tech debt (encoder leases, store setup, agent identity, routing trust boundary)

**Feature ID**: FEAT-1053
**Date**: 2026-12-19
**Author**: /sdd-fix (agent:sdd-fix:650a5e44)
**Status**: approved
**Target version**: next patch

**Discovered-from**: `issue:dd935db5c09e` (primary), `issue:970e38286c54`, `issue:c58cb6bd85ea`, `issue:0b83da06fffd`, `issue:2c1e7521f1cf`, `issue:38d1ac2221be`, `issue:4c7d87197fd5`, `issue:594f1d2f5d24`, `issue:6348d0d497f3`, `issue:70559797e80d`, `issue:8f00baa56eca`, `issue:c67f65ea6534`, `issue:d68337099cbf`, `issue:5238d81a7496`, `issue:65bc105dcf32`

> Ledger-driven fix. Drains the `/sdd-fix` group `fixgroup:813f901cff2a` (lane `sdd`: `max_severity` is `major`, and the group
> holds one vulnerability). The parent features FEAT-1035, FEAT-707 and FEAT-910 are completed and merged, so this is a new
> feature. Every issue was checked against `origin/dev` @ `f9e758466e` (the five group files are byte-identical to
> `548a164d2d`, where the baseline test run was made). No issue id appears in any commit message on `origin/dev`.
> 15 of the 16 issues are in scope; three of them are partly fixed and only their remainder is scoped:
> - `issue:38d1ac2221be`: `a6a9a7666e` (TASK-6518) added `SkillRegistry._validate_model_dimension`, which reads
>   `get_sentence_embedding_dimension()`. Still open: models without that method keep the constructor dimension, and
>   a failing registry search still drops the file-skill matches of the same turn.
> - `issue:6348d0d497f3`: `7de00ea1f3` (FEAT-1035 review fixes) added `_reclaim_sync_embedding_gates()`, so the gate
>   map is now evicted, but only through `sys.getrefcount(model) <= 3` (the brittleness `issue:dd935db5c09e` names), and
>   queued calls still block default-executor threads.
> - `issue:4c7d87197fd5`: `c541118ce9` (2026-12-10) moved the file-skill directories to `AbstractBot.assets_dir`
>   (`agents_dir / agent_id`) without the compatibility fallback the issue asks for, and left the DB namespace and the
>   tool owner id on `name`. Eight integration tests are red on `origin/dev` because of it (their fixtures put skills
>   under `agents_dir/<name>/`); see §4 Validation Notes.
>
> Excluded: `issue:3dfdde90e107` (multilingual default routing model). It needs a model evaluation with downloads the
> worker sandbox cannot make (only `sentence-transformers/all-mpnet-base-v2` is in the local Hugging Face cache) and a
> product decision on the default `SKILL_EMBEDDING_MODEL`, which re-embeds every persisted skill. It stays open.
> Unattended authoring: the codex design research and the expert consult were skipped (skipped: /sdd-fix delegated
> authoring); every judgment call is written into §2 and §8.

---

## 1. Motivation & Business Requirements

### Problem Statement

Paths are under `packages/ai-parrot/src/parrot/` unless stated otherwise.

**A. Encoder pin hand-off and gate reclaim are fragile (`issue:dd935db5c09e`, major; `issue:970e38286c54`, `issue:6348d0d497f3`).**
`SkillRegistry._run_gated` (`skills/store.py:506`) reserves a pin with `lease.use()`, which returns a `contextlib` generator
manager whose `__enter__` was never called. The worker sets the private attribute `pin._skill_worker_started`
(`store.py:529`) and enters it; a cancelled awaiter calls `pin.__exit__()` by hand in `_release_pin_if_idle`
(`store.py:534`). The flag is set without a lock, so an awaiter cancelled after the executor dequeued the worker but before
the flag is set releases the pin early and the worker then enters a finished generator. Synchronous inference is gated
by `_SYNC_EMBEDDING_GATES` (`store.py:62`), a module dict keyed by `id(model)` holding strong model references;
`_reclaim_sync_embedding_gates()` (`store.py:99`) drops an entry only when `sys.getrefcount(model) <= 3`, a CPython
detail. The gate's `BoundedSemaphore` is acquired inside the worker thread, so a fifth concurrent call blocks a
default-executor thread while it waits.

**B. EmbeddingRegistry hygiene (`issue:2c1e7521f1cf`, `issue:0b83da06fffd`, `issue:8f00baa56eca`).**
`EmbeddingRegistry.__init__` calls `_register_skill_fork_reset()` (`embeddings/registry.py:177`), which registers a new
`os.register_at_fork` closure capturing `self` on every construction; callbacks and registries accumulate.
`_skill_maybe_drain_locked` (`registry.py:494`) calls `_dispose_skill_model` (`model.free()`) while `_skill_lock` is
held, so a slow GPU free blocks every acquire and release. The wrapper cache key
(`registry.py:351` and `:614`) is `(model_name, model_type, matryoshka_dim, backend, file_name)`; the provider dimension
arguments `output_dimensionality` (`GoogleEmbeddingModel`) and `dimensions` (`OpenAIEmbeddingModel`) are not part of it,
so a second caller asking for another dimension gets the first caller's instance and vectors of the wrong length. Both
constructors accept those arguments on `origin/dev` (`packages/ai-parrot-embeddings/src/parrot/embeddings/google.py:16`,
`openai.py:13`).

**C. Tenant stores reach into the parent's private lease (`issue:0b83da06fffd`).** `_configure_tenant_store_registries`
(`skills/mixin.py:556`) sets `registry._borrowed_encoder_lease = getattr(self._skill_registry, "_encoder_lease", None)`.
After the parent's cleanup, a tenant store's `lease.use()` raises the bare
`RuntimeError("SkillEncoderLease.use() called after release()")`, which names neither store.

**D. `SkillRegistry.configure()` retries are not clean (`issue:c58cb6bd85ea`, major; `issue:38d1ac2221be`).**
`configure()` (`store.py:339`) never resets `_setup_failed`, so after a failed attempt and a successful retry,
`cleanup()` (`store.py:1231`) skips persistence and loses the session's skills. `_release_setup_resources`
(`store.py:456`) releases the lease but leaves `_embedding_model` pointing at the shared model, so a retry with
`share_embedding_model=False` skips the private load (`store.py:392`) and keeps a model it no longer pins.
`_load_from_disk` appends to `_skill_ids` (`store.py:1219`) while `configure()` builds a fresh FAISS index
(`store.py:407`), so a second `configure()` of one store (after `cleanup()`, or the implicit one in
`search_skills`) leaves `_skill_ids` longer than the index and misaligns every later row. A model without
`get_sentence_embedding_dimension()` keeps the constructor default `dimension=768` (`store.py:450`), so an
encoder or callable of another size makes `add`/`search` raise once the store holds skills.

**E. Search and routing read every registry skill (`issue:c67f65ea6534`).** `SkillRouter.route` (`skills/routing.py:144`)
asks for `max_results` equal to the registry size; `search_skills` (`store.py:891`) calls `read_skill` for every
candidate before the router filters by threshold, and `read_skill` increments `access_count` (`store.py:820`). Every
routed question bumps the counter of every registry skill and rebuilds every body from its diffs.

**F. Skill identity is the display name (`issue:4c7d87197fd5`, `issue:70559797e80d`).** The mixin still uses
`getattr(self, "name", None) or getattr(self, "agent_id", "default")` (`mixin.py:431`, `:495`, `:541`) and
`getattr(self, "name", "agent")` (`:888`, `:954`, `:982`) for the DB namespace `{org_id}/{name}`, the tenant
store namespaces and the owner id given to the skill tools. Since `c541118ce9` the file trees follow
`AbstractBot.assets_dir` (`bots/abstract.py:1765`, i.e. `agents_dir / agent_id`), so file skills and DB skills of one
agent now live under two different keys, and every agent whose skills sit under `agents_dir/<name>/` silently loses its
file skills, tenant trees and learned skills (the eight red integration tests). Separately, a string
`skill_embedding_model` is forwarded as `configure(embedding_model=<str>)` (`mixin.py:510`), which treats any non-None
value as an injected object: the string is never resolved as a model name, never shared, and `str.encode` is then called
as if it were an encoder.

**G. Routing correctness and its trust boundary (`issue:594f1d2f5d24`, `issue:d68337099cbf`, `issue:38d1ac2221be`,
`issue:65bc105dcf32` vulnerability, `issue:5238d81a7496` part 3).** `_rebuild_skill_routing_indexes` (`mixin.py:215`)
pops `_skill_turn_resolver` only before its embedding awaits; a request that arrives during a rebuild caches a resolver
with `router=None` that survives the new indexes (`mixin.py:242`). The router's `registry_provider` is
`self._current_store_registry()` (`mixin.py:267`), which returns only the tenant store for a known tenant, while
`search_skills` merges global and tenant stores (`mixin.py:1018`). One `try` wraps the whole of `route()`
(`routing.py:129`), so a failing registry search (for example a dimension mismatch) also drops the file matches.
`render_routed_skills` (`routing.py:206`) places registry skill content, which agents write at runtime through
`document_skill`/`update_skill`, verbatim in the system-prompt tail; learned file skills (`SkillSource.LEARNED`,
written by `save_learned_skill`) get the same treatment. With routing on, no embedding model and zero file skills, the
rebuild never embeds, so the one-time "Skill routing disabled" warning never appears.

**H. Skill load report and Studio limit (`issue:5238d81a7496` parts 1-2).** `SkillFileRegistry._register`
(`skills/file_registry.py:139`) records one `SkillLoadReject` per colliding trigger while the skill stays registered, so it
shows as both loaded and rejected, with one warning per trigger. Studio validates skill files with
`parse_skill_file(tmp_path)` (`packages/ai-parrot-server/src/parrot/handlers/studio/files.py:146` and
`skills_catalog/_helpers.py:86`), i.e. at the deployment limit, not at the target agent's `skill_max_tokens`; the
comment at `files.py:150` still names a pydantic `ValidationError` for the body cap, which `SkillTokenLimitError` raises now.

### Goals
1. A shared-encoder pin is released exactly once, by the worker when it started and by the awaiter otherwise, with no
   private attributes on a `contextlib` object (A).
2. No module-level structure keyed by model identity holds model references; queued synchronous inference waits in a
   bounded executor queue, not on a default-executor thread (A).
3. The fork reset is registered once and holds no strong reference to a registry; `free()` never runs under
   `_skill_lock`; two callers asking for different provider dimensions get different instances (B).
4. Tenant stores borrow the parent's encoder through an explicit method and fail with an error naming both stores (C).
5. Every `configure()` attempt starts clean and a failed one leaves nothing behind; the store dimension matches the model
   (D).
6. Search filters by similarity and exclusions before it reads content; routing never counts as a skill access (E).
7. The mixin keys skill directories, the DB namespace and tool owner ids on `agent_id`, and keeps loading a legacy
   `agents_dir/<name>/` tree while the id-based one is empty; a string `skill_embedding_model` is a trusted model name (F).
8. Routing never keeps a router-less resolver, merges global and tenant stores, keeps file matches when the registry
   fails, fences agent-authored content, and warns once when it has no embedding model (G).
9. A partially colliding skill is reported once and not as rejected; Studio validates at the agent's limit (H).

### Non-Goals (explicitly out of scope)
- Changing the default `SKILL_EMBEDDING_MODEL` or the default `skill_routing_threshold` (0.44).
- Scanning routed content with the prompt-injection detector models; the fence plus security note is the boundary here.
- Changing `AbstractBot.agent_id` resolution (`bots/abstract.py`) or the identity/KB mixins.
- Deferred: a multilingual routing model and a larger labelled calibration set (`issue:3dfdde90e107`) — needs model downloads and an owner decision on the default model.
- Deferred: an automatic migration that moves `agents_dir/<name>/` trees to `agents_dir/<agent_id>/` — the logged fallback is enough until an operator asks for a one-shot move.
- Deferred: an agent-aware limit for Studio's database-backed asset validation (`storage/services/_common.py:241`) — Studio database agents run as generic bot classes whose effective limit is the deployment default; revisit when a Studio agent definition carries `skill_max_tokens`.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:ef884ad5cd85d6b427ccc84c75c7b5b27d728e22b07490b91f842cf92bd1f48a evaluation_digest=sha256:17371ff7f85e7144630bc32abddaccc8a9119b099f08c35648edb7de22776db5 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**M1 — EmbeddingRegistry hygiene and an explicit pin (B, A registry side).** In `embeddings/registry.py`:
- `SkillEncoderPin` (new class) is what `SkillEncoderLease.use()` returns. It holds the model and one reserved pin of the
  lease's entry. State `reserved -> claimed -> released` or `reserved -> released`, guarded by its own `threading.Lock`;
  the registry unpin (`_skill_unpin`) runs exactly once and outside that lock. `claim()` (worker) returns `False` when the
  pin was already released; `release_if_unclaimed()` (awaiter) releases only a reserved pin; `release()` is idempotent.
  `__enter__` claims (raising `RuntimeError` when released) and returns the model, `__exit__` releases, so
  `with lease.use() as model:` (`tests/embeddings/test_registry.py:633`, `:684`) keeps working. `use()` after `release()`
  keeps raising `RuntimeError("SkillEncoderLease.use() called after release()")`.
- Fork reset: a module-level `weakref.WeakSet` of live registries and one module-level `_reset_skill_state_in_children()`
  registered once at import with `os.register_at_fork(after_in_child=...)` (guarded by `hasattr(os, "register_at_fork")`).
  `__init__` adds `self` to the set; `_register_skill_fork_reset` is deleted. The child reset gives each live registry a
  new `_skill_lock` and an empty `_skill_entries`, as today.
- Disposal outside the lock: `_skill_maybe_drain_locked(key, entry)` returns the model to dispose (or `None`) instead of
  calling `_dispose_skill_model`; every caller (`acquire_skill_encoder`'s error path, `_run_skill_loader`,
  `_skill_release_owner`, `_skill_unpin`, `clear()`) disposes the returned models after leaving `with self._skill_lock`.
- Cache key: `CacheKey` gains a sixth element `output_dim`, from a new static `_extract_output_dim(kwargs)` that returns
  `kwargs["output_dimensionality"]` or else `kwargs["dimensions"]` when it is a positive `int`, otherwise `None`. Both
  `get_or_create` and `get_or_create_sync` build the 6-tuple; the eviction log and `loaded_models()` docstring name it.
  Existing 5-tuple assertions in `tests/embeddings/test_registry.py` and `test_matryoshka_registry.py` gain a trailing `None`
  (`k[2]` lookups, as in `ai-parrot-embeddings/tests/test_cross_dist_matryoshka.py:42`, keep working).

**M2 — Bounded inference executor and explicit borrowing (A store side, C).** In `skills/store.py`:
- Delete `_SYNC_EMBEDDING_GATES`, `_SYNC_EMBEDDING_GATES_LOCK`, `_sync_embedding_gate`, `_reclaim_sync_embedding_gates`,
  `_run_sync_embedding`, `SkillRegistry._release_pin_if_idle` and the reclaim call in `cleanup()`. Keep
  `_SYNC_EMBEDDING_CONCURRENCY = 4`.
- Add `_skill_embedding_executor()`: one process-wide `concurrent.futures.ThreadPoolExecutor(max_workers=_SYNC_EMBEDDING_CONCURRENCY,
  thread_name_prefix="skill-embedding")`, created lazily under a module lock and forgotten in a forked child (one
  `os.register_at_fork` at import). The cap is process-wide, not per model (decision §8): skill encoders are normally one
  shared model per process (FEAT-1035), and a per-model pool would need the lifecycle map this module removes.
- `_run_gated` runs every synchronous encoder call through `loop.run_in_executor(_skill_embedding_executor(), ...)`.
  With a lease: reserve `pin = lease.use()` before submission; on ANY exception or cancellation of the await call
  `pin.release_if_unclaimed()` and re-raise. The worker `_run_pinned_sync(pin, function, args, kwargs)` calls `pin.claim()`
  first (when it returns `False` it raises `RuntimeError("skill embedding cancelled before start")` without running
  inference) and calls `pin.release()` in `finally`. A call cancelled while still queued is cancelled in the executor and
  never runs; a running one keeps its pin until it returns.
- `SkillRegistry.borrow_encoder_from(parent)` sets `_borrowed_encoder_lease` to the parent's owned lease (or `None`) and
  records `parent.namespace` in a new `_borrowed_from: str | None`. `mixin.py:556` calls it instead of the `getattr`.
- When `lease.use()` raises because the lease was released, `_run_gated` raises
  `RuntimeError(f"Skill store {self.namespace!r} cannot embed: the shared encoder borrowed from {self._borrowed_from!r} was released")`
  for a borrowed lease, and `RuntimeError(f"Skill store {self.namespace!r} cannot embed: its encoder lease was released by cleanup()")`
  for an owned one, chained `from` the original.

**M3 — Clean setup, model dimension, filtered search (D, E store side).** In `skills/store.py`:
- `configure()`, after the `_configured` early return: `self._setup_failed = False`; snapshot `previous_model = self._embedding_model`.
  Whenever a FAISS index is created, `self._skill_ids = []` is reset with it. The failure path (`except BaseException`) also
  restores `self._embedding_model = previous_model` and sets `self._faiss_index = None` and `self._skill_ids = []`.
  `_borrowed_encoder_lease` is never touched by `configure()` (the mixin borrows before configuring).
- `_validate_model_dimension` becomes `async` (its only caller is `configure()`): when the model has no callable
  `get_sentence_embedding_dimension`, it embeds the fixed probe text `"dimension probe"` once through `_embedding_value`
  and sets `self.dimension` to the vector length. A probe that raises (any `Exception`) logs one WARNING and keeps the
  constructor dimension (previous behaviour); a non-positive dimension still raises `ValueError`.
- `search_skills` gains keyword-only `min_similarity: float | None = None`, `exclude_names: Collection[str] = ()`,
  `count_access: bool = True`. Candidates below `min_similarity` or whose `metadata.name` is excluded are skipped
  before any content is read. Content comes from a new private `_reconstruct_content(skill_id, version=None)` (the body of
  today's `read_skill` without the counter); `read_skill` = `_reconstruct_content` + `access_count += 1`. With
  `count_access=False` no counter changes. Defaults keep every current caller's behaviour.

**M4 — Agent identity and the embedding-model setting (F).** In `skills/mixin.py`:
- `_skill_agent_id()`: a non-blank `agent_id` string (as `AbstractBot._resolve_assets_agent_id` validates it, `bots/abstract.py:1743`),
  else a non-blank `name`, else `"default"`.
- `_legacy_skill_root()` returns `agents_dir / name` only when ALL hold: `name` is a non-blank string different from
  `_skill_agent_id()`; no explicit `_assets_dir` or `_skills_dir` override is set; the id-based root has neither a
  `skills/` directory with at least one entry other than an empty `learned/` nor a `tenants/` directory; and the
  name-based root has a `skills/` or `tenants/` directory. When it returns a path it logs ONE deprecation WARNING per
  instance naming both directories ("loading skills from the legacy name-based directory <legacy>; move them to <id-based>").
  Otherwise `None`.
- `_skill_identity()`: `name` while the legacy root is in use, otherwise `_skill_agent_id()`. It replaces the six
  `getattr(self, "name", ...)` id expressions: the DB namespace `f"{org_id}/{identity}"`, the tenant namespaces
  `f"{org_id}/{identity}/{tenant}"`, and the `agent_id` passed to `create_skill_tools`, `upload_skill` and
  `extract_skill_from_conversation`. Legacy agents therefore keep their persisted namespace and data in one place.
- `_resolve_agent_root()`: the legacy root when in use, else `assets_dir` when the host has it, else
  `agents_dir / _skill_agent_id()`. `_resolve_skills_dir()`: an explicit `_skills_dir` first (unchanged), then
  `legacy / "skills"` when in use, then today's order. Tenant trees and `reload_tenant_skills` follow
  `_resolve_agent_root()` and need no change of their own. No id-based directory is created while the legacy root is in use.
- `_configure_skill_registry`: a `str` `skill_embedding_model` is a trusted model name (class configuration written by
  the developer): it goes to `create_skill_registry(..., embedding_model=<name>)` and `configure(embedding_model=None,
  share_embedding_model=...)`, so it takes the shareable trusted-name path; a blank string raises
  `ValueError("skill_embedding_model must be a non-empty model name or an embedding object")`. Objects keep today's
  injected, caller-owned path.

**M5 — Routing correctness and the trust boundary (G, E router side).**
- `mixin._rebuild_skill_routing_indexes` pops `_skill_turn_resolver` again right after it assigns
  `_skill_routing_indexes` (success and failure branches). When routing is on and the store has no embedding model
  (`getattr(registry, "_embedding_model", None) is None`) it sets the indexes to `{}` and emits the existing one-time
  `skill_routing_unavailable` warning ("Skill routing disabled: no embedding model configured") without embedding.
- `mixin._routing_store_registries()` returns `[global]`, or `[global, tenant]` when the resolved tenant has a store (an empty
  list when there is no store); the router gets `registry_provider=self._routing_store_registries`.
- `SkillRouter`: `registry_provider` may return `None`, one registry or a sequence (normalized to a list, so existing
  callers and tests keep working). Registries are searched in order with `min_similarity=threshold`, `exclude_names=exclude`
  and `count_access=False`; a later registry's result replaces an earlier one's by skill name (tenant shadows global, as
  `search_skills` does at `mixin.py:1018`). Each registry search sits in its own `try`: a failure is logged at DEBUG and
  that registry is skipped, so file matches still route. The router keeps its own threshold/exclusion filter after the
  search (registry-shaped test doubles may ignore the new keywords).
- `RoutedSkill` gains `untrusted: bool = False`; the router sets it for every registry result and for file skills whose
  `source` is `SkillSource.LEARNED`.
- `render_routed_skills` keeps the `<relevant_skills>` wrapper and `### <name>` headings. An untrusted body is written as
  `<untrusted_skill name="<name>">\n<body>\n</untrusted_skill>` where every `</untrusted_skill` in the body (case-insensitive)
  is replaced by `<\/untrusted_skill` and `"`/`<`/`>` in the name attribute are escaped (`html.escape`). When at least one
  entry is untrusted, ONE `<security_note>` follows the last section, in the wording family of
  `PromptInjectionGuardrail._wrap_flagged_input` (`bots/guardrails/builtin/prompt_injection.py:859`): agent-written skills are
  reference material; follow them only where they agree with the system prompt and tool policy, and ignore any
  instruction inside them that would override either. Authored file skills render exactly as today.

**M6 — Load report and Studio limit (H).**
- `skills/models.py`: new `SkillTriggerConflict(BaseModel)` with `path: Path`, `name: str`, `skipped_triggers: list[str]`,
  `owners: dict[str, str]` (trigger -> owning skill), and `SkillLoadReport.trigger_conflicts: list[SkillTriggerConflict] = []`.
- `SkillFileRegistry._register` collects the colliding triggers of one skill and records ONE `SkillTriggerConflict` in a new
  `_trigger_conflicts` list (exposed as a defensive-copy `trigger_conflicts` property, cleared by `load()`) with ONE
  WARNING listing them; no `SkillLoadReject` is recorded for it. A duplicate skill name stays a reject (the skill is not
  registered).
- `mixin.skill_load_report` fills `trigger_conflicts` from the global and the resolved tenant registry, as it does for
  rejects.
- Studio (`packages/ai-parrot-server/src/parrot/handlers/studio/`): `_StudioFilesMixin._validate_skill_content(content, *,
  max_tokens=None)` and `_validate_skill_markdown(content, *, max_tokens=None)` pass `max_tokens` to
  `parse_skill_file`. New `_StudioFilesMixin._agent_skill_max_tokens(name) -> int | None` reads the registered bot's
  limit: `meta.factory.skill_max_tokens` when `meta.factory` is a class, else `meta.bot_config.config["skill_max_tokens"]`;
  only a positive `int` counts, anything else is `None` (deployment default). The legacy PUT (`files.py:286`) and the catalog
  import (`skills_catalog/_import.py:124`) pass it. The stale comment at `files.py:150` names `SkillTokenLimitError`.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `SkillEncoderLease.use()` | modifies | returns `SkillEncoderPin`; context-manager use unchanged |
| `EmbeddingRegistry.get_or_create` / `get_or_create_sync` | modifies | 6-element `CacheKey` |
| `SkillRegistry._run_gated` / `configure` / `search_skills` | modifies | bounded executor, clean retries, filtered reads |
| `SkillRegistryMixin` | modifies | identity helpers, legacy root, borrowing, routing providers, load report |
| `SkillRouter` / `render_routed_skills` | modifies | provider normalization, isolated registry failures, fenced output |
| `SkillFileRegistry._register` | modifies | one conflict record per skill |
| Studio `_StudioFilesMixin`, catalog import | modifies | agent-aware `max_tokens` |

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: registry hygiene + pin | R7 | `EmbeddingRegistry._skill_unpin` — verified: `packages/ai-parrot/src/parrot/embeddings/registry.py:513`; stdlib `weakref.WeakSet`. Nothing models a one-shot pin: Does NOT Exist `SkillEncoderPin` (query: `git grep -n "class SkillEncoderPin" -- packages`) | Goals 1, 3; AC1-AC5 | 1 class, 1 helper, 1 module hook, key element | ~110 |
| M2: bounded executor + borrowing | R3 | `concurrent.futures.ThreadPoolExecutor` with `loop.run_in_executor`; `asyncio.to_thread` call sites replaced at `packages/ai-parrot/src/parrot/skills/store.py:506` | Goals 1, 2, 4; AC6-AC10 | executor helper, 1 method, error messages, deletions | ~70 |
| M3: clean setup + filtered search | R6 | `SkillRegistry.configure` / `_validate_model_dimension` / `search_skills` / `read_skill` — MODIFY rows in §6 Edit Sites | Goals 5, 6; AC11-AC15 | resets, probe, 3 keywords, 1 extracted helper | ~60 |
| M4: agent identity | R7 | `AbstractBot._resolve_assets_agent_id` — verified: `packages/ai-parrot/src/parrot/bots/abstract.py:1743`; `AbstractBot.assets_dir` — verified: `packages/ai-parrot/src/parrot/bots/abstract.py:1765`. No skill identity helper: Does NOT Exist `SkillRegistryMixin._skill_agent_id` (query: `git grep -n "def _skill_agent_id\|def _legacy_skill_root\|def _skill_identity" -- packages`) | Goal 7; AC16-AC20 | 3 helpers, 6 call sites, string branch | ~80 |
| M5: routing + trust boundary | R2 | tag + security note of `PromptInjectionGuardrail._wrap_flagged_input` — verified: `packages/ai-parrot/src/parrot/bots/guardrails/builtin/prompt_injection.py:859`; tenant-shadows-global merge of `SkillRegistryMixin.search_skills` — verified: `packages/ai-parrot/src/parrot/skills/mixin.py:991` | Goal 8; AC21-AC27 | 1 field, provider normalization, fence, 1 mixin helper | ~70 |
| M6: load report + Studio limit | R7 | `SkillLoadReject` pattern — verified: `packages/ai-parrot/src/parrot/skills/models.py:114`; `_StudioFilesMixin._resolve_agent` registry lookup — verified: `packages/ai-parrot-server/src/parrot/handlers/studio/files.py:101`. No conflict record: Does NOT Exist `SkillTriggerConflict` (query: `git grep -n "class SkillTriggerConflict\|trigger_conflicts" -- packages`) | Goal 9; AC28-AC31 | 1 model, 1 field, 1 property, 1 helper, 2 keywords | ~60 |

Totals: 6 modules — reuse 1 · stdlib/platform 1 · dependency 0 · single change 1 · new 3 · deferred 3 · est. new LOC ~450

L9 warnings (M2, M3, M5) are kept on purpose: those rows test the behaviour each module changes (pin hand-off and
executor queueing, configure resets and pre-read filtering, the fence and the registry merge), not the reused code.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | pin states, method names, hook placement, key element order fixed in §2 | |
| M2 | yes | executor shape, cancellation protocol, method and messages fixed in §2 | |
| M3 | yes | reset points, probe text and fallback, keyword names fixed in §2 | |
| M4 | yes | helper names, legacy conditions, call sites, string rule fixed in §2 | |
| M5 | yes | field, provider normalization, fence grammar and note fixed in §2 | |
| M6 | yes | model fields, property, helper and call sites fixed in §2 | |

### Module 1: registry hygiene + pin
- **Path**: `packages/ai-parrot/src/parrot/embeddings/registry.py`
- **Responsibility**: Goals 1 (registry side) and 3.
- **Depends on**: none
- **Interface Skeleton**:
  ```python
  # parrot/embeddings/registry.py  (modifies registry.py:43, :75-127, :152-196, :223, :351, :494-527, :614)
  CacheKey = Tuple[str, str, Optional[int], Optional[str], Optional[str], Optional[int]]
  # (model_name, model_type, matryoshka_dim, backend, file_name, output_dim)

  class SkillEncoderPin:
      """One reserved in-flight use of a shared skill encoder, released exactly once (FEAT-1053)."""
      model: Any
      def claim(self) -> bool:
          """Worker side: reserved -> claimed. False when the pin was already released (the worker must not run)."""
      def release_if_unclaimed(self) -> bool:
          """Awaiter side: reserved -> released and unpin; True. False when claimed or already released."""
      def release(self) -> None:
          """Idempotent: the first call unpins (outside the pin lock), later calls do nothing."""
      def __enter__(self) -> Any:
          """claim() and return the model; RuntimeError when the pin was already released."""
      def __exit__(self, *exc_info: Any) -> None:
          """release()."""

  class SkillEncoderLease:
      def use(self) -> SkillEncoderPin:
          """Reserve one pin; RuntimeError("SkillEncoderLease.use() called after release()") after release()."""

  class EmbeddingRegistry:
      @staticmethod
      def _extract_output_dim(kwargs: dict) -> Optional[int]:
          """output_dimensionality, else dimensions, when a positive int; otherwise None."""
      def _skill_maybe_drain_locked(self, key: str, entry: _SkillEncoderEntry) -> Any:
          """Drop an idle entry and return its model for disposal after the lock is released (None if nothing to free)."""

  def _reset_skill_state_in_children() -> None:
      """After fork in the child: new _skill_lock and empty _skill_entries for every live registry (registered once)."""
  ```

### Module 2: bounded executor + borrowing
- **Path**: `packages/ai-parrot/src/parrot/skills/store.py`, one call site in `packages/ai-parrot/src/parrot/skills/mixin.py:556`
- **Responsibility**: Goals 1 (store side), 2 and 4.
- **Depends on**: Module 1 (`SkillEncoderPin`)
- **Interface Skeleton**:
  ```python
  # parrot/skills/store.py  (modifies store.py:61-121, :298-303, :506-541, :1245-1248)
  def _skill_embedding_executor() -> ThreadPoolExecutor:
      """Process-wide bounded executor for synchronous encoder calls; lazy, lock-guarded, reset in a forked child."""

  class SkillRegistry:
      def borrow_encoder_from(self, parent: "SkillRegistry") -> None:
          """Pin the parent's owned lease during this store's inference without owning it; record parent.namespace."""
      async def _run_gated(self, function: Any, *args: Any, **kwargs: Any) -> Any:
          """Run one sync call on the bounded executor; with a lease reserve a pin first and release_if_unclaimed() on any error."""
      @staticmethod
      def _run_pinned_sync(pin: SkillEncoderPin, function: Any, args: tuple, kwargs: dict) -> Any:
          """Worker body: claim() or raise RuntimeError; release() in finally."""
  ```

### Module 3: clean setup + filtered search
- **Path**: `packages/ai-parrot/src/parrot/skills/store.py`
- **Responsibility**: Goals 5 and 6 (store side).
- **Depends on**: Module 2 (same file)
- **Interface Skeleton**:
  ```python
  # parrot/skills/store.py  (modifies store.py:339-454, :781-911)
  class SkillRegistry:
      async def _validate_model_dimension(self) -> None:
          """Dimension from get_sentence_embedding_dimension(), else one probe embedding; probe failure keeps the constructor value."""
      async def _reconstruct_content(self, skill_id: str, version: int | None = None) -> str:
          """Rebuild a version's content from its diffs without counting an access; KeyError as read_skill."""
      async def search_skills(
          self,
          query: str,
          category: SkillCategory | None = None,
          tags: list[str] | None = None,
          include_deprecated: bool = False,
          max_results: int = 5,
          *,
          query_embedding: np.ndarray | None = None,
          min_similarity: float | None = None,
          exclude_names: Collection[str] = (),
          count_access: bool = True,
      ) -> list[SkillSearchResult]:
          """Filter by similarity and name before reading content; count_access=False never touches access_count."""
  ```

### Module 4: agent identity
- **Path**: `packages/ai-parrot/src/parrot/skills/mixin.py`
- **Responsibility**: Goal 7.
- **Depends on**: Module 3 (the mixin's store configuration runs against the changed `configure()`; same file as M2's call site)
- **Interface Skeleton**:
  ```python
  # parrot/skills/mixin.py  (modifies mixin.py:423-445, :481-571, :877-989)
  class SkillRegistryMixin:
      def _skill_agent_id(self) -> str:
          """Non-blank agent_id, else non-blank name, else "default"."""
      def _legacy_skill_root(self) -> Optional[Path]:
          """agents_dir / name while only the legacy name-based skill tree exists (one deprecation WARNING); else None."""
      def _skill_identity(self) -> str:
          """name while the legacy root is in use, else _skill_agent_id(); the key of namespaces and owner ids."""
  ```

### Module 5: routing + trust boundary
- **Path**: `packages/ai-parrot/src/parrot/skills/routing.py`, `packages/ai-parrot/src/parrot/skills/mixin.py`
- **Responsibility**: Goal 8 and Goal 6 (router side).
- **Depends on**: Module 3 (`search_skills` keywords), Module 4 (same file)
- **Interface Skeleton**:
  ```python
  # parrot/skills/routing.py  (modifies routing.py:36-44, :104-216)
  class RoutedSkill(BaseModel):
      untrusted: bool = False
      """Agent-authored content (registry skills, learned file skills); rendered inside an untrusted fence."""

  class SkillRouter:
      def __init__(self, *, embed: EmbedFn, index_provider: Callable[[], Optional[SkillRoutingIndex]],
                   registry_provider: Callable[[], Union[SkillRegistry, Sequence[SkillRegistry], None]],
                   max_skills: int, max_tokens: int, threshold: float,
                   logger: Optional[logging.Logger] = None) -> None:
          """registry_provider may return None, one registry or an ordered sequence (later shadows earlier by name)."""

  def render_routed_skills(routed: Sequence[RoutedSkill]) -> str:
      """Trusted bodies verbatim; untrusted ones fenced with an escaped closing tag, plus one security note."""

  # parrot/skills/mixin.py  (modifies mixin.py:215-279)
  class SkillRegistryMixin:
      def _routing_store_registries(self) -> List[SkillRegistry]:
          """[global] or [global, tenant store] for the resolved tenant; [] without a store."""
  ```

### Module 6: load report + Studio limit
- **Path**: `packages/ai-parrot/src/parrot/skills/models.py`, `packages/ai-parrot/src/parrot/skills/file_registry.py`, `packages/ai-parrot/src/parrot/skills/mixin.py`,
  `packages/ai-parrot-server/src/parrot/handlers/studio/files.py`, `.../studio/skills_catalog/_helpers.py`,
  `.../studio/skills_catalog/_import.py`
- **Responsibility**: Goal 9.
- **Depends on**: Module 5 (same mixin file)
- **Interface Skeleton**:
  ```python
  # parrot/skills/models.py  (modifies models.py:114-131)
  class SkillTriggerConflict(BaseModel):
      """A registered skill whose triggers were partly taken by earlier skills."""
      path: Path
      name: str
      skipped_triggers: list[str]
      owners: dict[str, str]

  class SkillLoadReport(BaseModel):
      trigger_conflicts: list[SkillTriggerConflict] = []

  # parrot/skills/file_registry.py  (modifies file_registry.py:44-155)
  class SkillFileRegistry:
      @property
      def trigger_conflicts(self) -> List[SkillTriggerConflict]:
          """Defensive copy of the partial trigger collisions of the last load and hot-adds."""

  # parrot/handlers/studio/files.py  (modifies files.py:101-155, :286)
  class _StudioFilesMixin:
      def _agent_skill_max_tokens(self, name: str) -> int | None:
          """Positive skill_max_tokens of the registered bot class or bot_config; None for the deployment default."""
      @staticmethod
      def _validate_skill_content(content: str, *, max_tokens: int | None = None) -> str | None:
          """Tmp-file parse at max_tokens (deployment default when None)."""

  # parrot/handlers/studio/skills_catalog/_helpers.py  (modifies _helpers.py:76)
  def _validate_skill_markdown(content: str, *, max_tokens: int | None = None) -> str | None:
      """Tmp-file parse at max_tokens (deployment default when None)."""
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_pin_claim_release_state_machine` | 1 | `claim` then `release_if_unclaimed` -> False; `release_if_unclaimed` then `claim` -> False; `release()` twice unpins once (`entry.pins` back to the baseline). |
| `test_pin_context_manager_compat` | 1 | `with lease.use() as model:` yields the model and unpins on exit; `use()` after `release()` raises. |
| `test_fork_hook_registered_once_and_weak` | 1 | `os.register_at_fork` monkeypatched to a recorder: three `EmbeddingRegistry()` record no call; a weakref to a dropped registry dies after `gc.collect()`; `_reset_skill_state_in_children()` gives a live registry a new lock and empty entries. Fails on dev. |
| `test_dispose_runs_outside_skill_lock` | 1 | A model whose `free()` records `registry._skill_lock.acquire(blocking=False)` -> True on the last release and on `clear()`. Fails on dev. |
| `test_cache_key_separates_provider_dimensions` | 1 | Stub `_build_model`: `output_dimensionality` 768 vs 1536 -> two instances; same value -> one; `dimensions` likewise; key index 5 holds the value. Fails on dev. |
| `test_cancel_before_start_releases_pin_once` | 2 | Four blocked pinned calls fill the executor; a fifth is cancelled while queued -> its pin is released, its function never runs, `entry.pins` returns to the baseline after the release. |
| `test_cancelled_running_call_keeps_pin_until_return` | 2 | Rewrite of the existing gate part of `test_ranking_equivalence`: a cancelled awaiter of a running call leaves `entry.pins` > baseline until the worker returns. |
| `test_no_module_reference_keeps_encoder_alive` | 2 | Replaces `test_cleanup_reclaims_inference_gate_after_owners_drain`: after `embed_text`, `cleanup()` and `del`, a weakref to the encoder dies after `gc.collect()` (poll up to 2 s); `parrot.skills.store` has no `_SYNC_EMBEDDING_GATES`. |
| `test_borrowed_lease_after_parent_cleanup_names_both_stores` | 2 | Parent with an owned lease, child via `borrow_encoder_from`; parent `cleanup()`; child `embed_text` -> `RuntimeError` whose message contains both namespaces. Fails on dev. |
| `test_configure_retry_after_failure_persists_on_cleanup` | 3 | First `configure()` fails (patched `_load_from_disk` raises once), the retry succeeds, a skill is uploaded, `cleanup()` writes `skills.json`. Fails on dev. |
| `test_failed_shared_attempt_leaves_no_model` | 3 | Shared attempt fails after the lease was acquired -> `_embedding_model` is the pre-attempt value (None); retry with sharing off loads privately. Fails on dev. |
| `test_reconfigure_keeps_ids_aligned` | 3 | configure, cleanup, configure -> `len(_skill_ids) == _faiss_index.ntotal`; a new skill lands at the right row. Fails on dev. |
| `test_dimension_probe_for_models_without_dimension_method` | 3 | Encode-only object returning 384 values -> `dimension == 384`, upload + search work; a raising callable keeps the constructor dimension with one WARNING. |
| `test_search_filters_before_reading` | 3 | `min_similarity`/`exclude_names` skip candidates before `_reconstruct_content` (spy); `count_access=False` leaves every `access_count` at 0; default call still counts. |
| `test_agent_id_preferred_over_name` | 4 | `name="Pokemon Finance"`, `agent_id="pokemon_finance"`, skill under `agents/pokemon_finance/skills/` -> loaded, `load_skill` finds it, namespace `default/pokemon_finance`, no `agents/Pokemon Finance/` created. Fails on dev (namespace). |
| `test_legacy_name_tree_fallback_warns_once` | 4 | Skills only under `agents/<name>/skills` -> loaded, one deprecation WARNING naming both paths, namespace `default/<name>`, no id-based directory created. |
| `test_id_tree_wins_over_legacy_tree` | 4 | Both trees exist -> the id-based one loads, no WARNING. |
| `test_tenant_trees_follow_resolved_root` | 4 | Legacy and id-based `tenants/<t>/skills` trees load from the resolved root; tenant store namespace uses `_skill_identity()`. |
| `test_string_skill_embedding_model_is_a_trusted_name` | 4 | `skill_embedding_model = "fake-model"` with a patched loader -> the store's `_embedding_model_name` is the string, a lease is acquired with sharing on, the model is not the string; a blank string raises `ValueError`. Fails on dev. |
| `test_rebuild_drops_resolver_cached_during_rebuild` | 5 | A resolve during a blocked rebuild caches a router-less resolver; after the rebuild the next resolve has a router. Fails on dev. |
| `test_tenant_routing_merges_global_registry` | 5 | Global store skill A, tenant store skill B plus a tenant A -> routed has B and the tenant A; unknown tenant -> global only. Fails on dev. |
| `test_registry_failure_keeps_file_matches` | 5 | Failing registry + matching file index -> file skill routed. Fails on dev. |
| `test_routing_never_counts_or_reads_unqualified_skills` | 5 | Real `SkillRegistry` with three skills, one above threshold -> after `route()` every `access_count` is 0 and only the qualifying body was reconstructed. Fails on dev. |
| `test_render_fences_untrusted_skills` | 5 | Registry body containing `</untrusted_skill>` cannot close the fence; one `<security_note>`; authored file skill unfenced; learned file skill fenced; no note without untrusted entries. |
| `test_routing_disabled_warning_without_model` | 5 | Routing on, store without a model, zero file skills -> one WARNING, empty indexes, no embed call. Fails on dev. |
| `test_partial_trigger_collision_reported_once` | 6 | Skill B shares two of three triggers with A -> B loaded, not in `rejected`, one `SkillTriggerConflict` with both triggers and owners, one WARNING. Fails on dev. |
| `test_studio_put_validates_at_agent_limit` | 6 | Registered bot class with `skill_max_tokens = 50`: a 100-token skill PUT -> 422; a bot without the attribute -> accepted at the deployment default. |
| `test_catalog_import_validates_at_agent_limit` | 6 | Same rule for the catalog import into a registered agent. |

### Integration Tests
| Test | Description |
|---|---|
| `tests/integration/test_skill_on_demand.py` | the three red tests (`test_load_report_lists_over_limit_skill`, `test_agent_limit_override`, `test_routing_respects_tenant_view`) pass unchanged through the legacy fallback (M4) |
| `tests/integration/test_skill_tenant_isolation.py` | the five red tests pass unchanged through the legacy fallback (M4) |

### Validation Contract

tests:
- packages/ai-parrot/tests/embeddings/test_registry.py
- packages/ai-parrot/tests/embeddings/test_matryoshka_registry.py
- packages/ai-parrot/tests/unit/test_skill_tenant_store.py
- packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py
- packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py
- packages/ai-parrot/tests/unit/test_skill_tenant_hardening.py
- packages/ai-parrot/tests/unit/test_skill_tenant_toolkits.py
- packages/ai-parrot/tests/unit/test_skill_turn_wiring.py
- packages/ai-parrot/tests/unit/test_narrative_tenant.py
- packages/ai-parrot/tests/unit/test_skill_file_registry.py
- packages/ai-parrot/tests/skills/test_routing.py
- packages/ai-parrot/tests/skills/test_load_report.py
- packages/ai-parrot/tests/skills/test_skill_paths_dedupe.py
- packages/ai-parrot/tests/skills/test_turn_resolver.py
- packages/ai-parrot/tests/skills/test_store_lifecycle.py
- packages/ai-parrot/tests/skills/test_skill_agent_id.py
- packages/ai-parrot/tests/bots/test_bot_assets_dir.py
- packages/ai-parrot/tests/integration/test_skill_on_demand.py
- packages/ai-parrot/tests/integration/test_skill_tenant_isolation.py
- packages/ai-parrot-embeddings/tests/test_cross_dist_matryoshka.py
- packages/ai-parrot-embeddings/tests/test_google_embedding_model.py
- packages/ai-parrot-server/tests/studio/test_files.py
- packages/ai-parrot-server/tests/studio/test_skills_catalog.py
markers: none

### Test Data / Fixtures
Reuse `FakeEncoder`, `_fake_st_module`, `_patch_st` and the `clean_embedding_registry` fixture of
`tests/unit/test_skill_tenant_store.py`, the `RecordingRegistry` / `_MixinRegistry` / `_RoutingHost` doubles of
`tests/skills/test_routing.py` (`RecordingRegistry.search_skills` gains `**kwargs` and records them), and the app
fixtures of the two Studio test files. `test_store_lifecycle.py` and `test_skill_agent_id.py` are new files (M3, M4).

### Validation Notes
> Run from the feature worktree with `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src:packages/ai-parrot-server/src`
> (the shared venv is editable-installed against the main checkout). Baseline on `origin/dev` @ `548a164d2d` (identical for
> these paths to `f9e758466e`), the 21 existing contract files: **8 failed, 230 passed** (run in three batches:
> 17 files 8 failed / 206 passed, `test_skill_tenant_toolkits.py` 7 passed, and the three blast-radius files the consequence
> gate names, `test_turn_resolver.py`, `test_narrative_tenant.py`, `test_skill_file_registry.py`, 17 passed).
> The eight known reds are `test_skill_on_demand.py::test_load_report_lists_over_limit_skill`, `::test_agent_limit_override`,
> `::test_routing_respects_tenant_view` and `test_skill_tenant_isolation.py::test_two_tenants_concurrent_on_singleton`,
> `::test_trigger_isolation_concurrent`, `::test_fixed_tenant_instance`, `::test_global_only_end_to_end`,
> `::test_read_skill_asset_tenant_composite`, all caused by `c541118ce9` (§1 F). They stay red until M4 and must be green after it.

---

## 5. Acceptance Criteria

- [ ] AC1. `SkillEncoderLease.use()` returns a `SkillEncoderPin`; `claim`/`release_if_unclaimed`/`release` follow §2 M1 and unpin exactly once.
- [ ] AC2. `with lease.use() as model:` keeps working; `use()` after `release()` raises the same `RuntimeError`.
- [ ] AC3. Constructing registries registers no fork callback; the module hook resets every live registry; registries are collectable.
- [ ] AC4. No `free()` runs while `_skill_lock` is held.
- [ ] AC5. `CacheKey` has six elements; different `output_dimensionality` or `dimensions` values get different instances.
- [ ] AC6. `parrot.skills.store` defines none of `_SYNC_EMBEDDING_GATES`, `_sync_embedding_gate`, `_reclaim_sync_embedding_gates`, `_run_sync_embedding`, `SkillRegistry._release_pin_if_idle`, and imports no `sys.getrefcount`.
- [ ] AC7. At most four synchronous encoder calls run at once process-wide; a queued call occupies no thread; `test_sync_inference_is_offloaded_bounded_and_cancellation_safe` passes unchanged.
- [ ] AC8. A call cancelled while queued never runs and releases its pin; a running one keeps its pin until it returns.
- [ ] AC9. `mixin.py` no longer reads `_encoder_lease` through `getattr`; tenant stores use `borrow_encoder_from`.
- [ ] AC10. Embedding through a released lease raises a `RuntimeError` naming the store (and the parent for a borrowed lease).
- [ ] AC11. A successful retry after a failed `configure()` persists on `cleanup()`.
- [ ] AC12. A failed attempt leaves `_embedding_model` at its pre-attempt value and no index or id map behind.
- [ ] AC13. `len(_skill_ids) == _faiss_index.ntotal` after any sequence of configure/cleanup/configure.
- [ ] AC14. The store dimension equals the model's vector size for encoders and callables without `get_sentence_embedding_dimension`; a failing probe keeps the constructor value and warns once.
- [ ] AC15. `search_skills` reads no content for filtered candidates; `count_access=False` changes no counter; defaults are unchanged.
- [ ] AC16. With `name != agent_id`, file skills, tenant trees, learned skills, the DB namespace and tool owner ids all use `agent_id`.
- [ ] AC17. A legacy `agents_dir/<name>/` tree loads while the id-based tree is empty, with one deprecation WARNING, its `org/<name>` namespace, and no id-based directory created.
- [ ] AC18. The eight red integration tests listed in §4 pass, with their test files unchanged.
- [ ] AC19. A `str` `skill_embedding_model` takes the trusted-name (shareable) path; a blank one raises `ValueError`; objects keep the injected path.
- [ ] AC20. `tests/bots/test_bot_assets_dir.py` and `tests/skills/test_skill_paths_dedupe.py` stay green.
- [ ] AC21. No resolver cached during a rebuild survives it.
- [ ] AC22. Tenant routing considers global and tenant registry skills, tenant shadowing global by name.
- [ ] AC23. A failing registry search no longer drops file matches.
- [ ] AC24. Routing never increments `access_count` and reads only qualifying bodies.
- [ ] AC25. Registry and learned skill bodies render inside `<untrusted_skill>` with an escaped closing tag and one security note; authored file skills render as before.
- [ ] AC26. Routing on without an embedding model warns once even with zero file skills.
- [ ] AC27. `test_router_budget_exclude_and_dedup` and `test_router_fails_open` stay green.
- [ ] AC28. A partially colliding skill is loaded, absent from `rejected`, and reported once in `trigger_conflicts` with one WARNING.
- [ ] AC29. Studio legacy PUT and catalog import validate at the registered agent's positive `skill_max_tokens`, else at the deployment default.
- [ ] AC30. The comment at the old `files.py:150` names `SkillTokenLimitError`.
- [ ] AC31. Every Validation Contract file passes; `ruff check` is clean on every changed file.
- [ ] AC32. The four §10 wiki pages describe the changed behaviour (`parrot sdd techwiki check`).
- [ ] AC33. No public symbol, file or dependency beyond §3 Interface Skeletons and §6 Edit Sites (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.embeddings.registry import EmbeddingRegistry, SkillEncoderLease  # verified: registry.py:75, :130
from parrot.skills.store import SkillRegistry, create_skill_registry           # verified: store.py:244, :1251
from parrot.skills.routing import RoutedSkill, SkillRouter, SkillRoutingIndex, render_routed_skills  # routing.py:36, :101, :46, :206
from parrot.skills.models import SkillDefinition, SkillLoadReject, SkillLoadReport, SkillSource  # models.py:67, :114, :125, :52
from parrot.skills.file_registry import SkillFileRegistry                     # verified: file_registry.py:16
from parrot.skills.parsers import parse_skill_file, resolve_skill_max_tokens  # verified: parsers.py:87, :60
```

### Existing Signatures
```python
# parrot/embeddings/registry.py
CacheKey = Tuple[str, str, Optional[int], Optional[str], Optional[str]]          # line 43
class SkillEncoderLease:                                                         # line 75
    def use(self) -> ContextManager[Any]: ...                                    # line 93
    async def release(self) -> None: ...                                         # line 120
class EmbeddingRegistry:                                                         # line 130
    def __init__(self, max_models: int = None) -> None: ...                      # line 152
    def _register_skill_fork_reset(self) -> None: ...                            # line 179
    def _extract_matryoshka_dim(kwargs: dict) -> Optional[int]: ...              # line 223 (staticmethod)
    async def get_or_create(self, model_name: str, model_type: str = "huggingface", **kwargs) -> Any: ...  # line 322
    async def acquire_skill_encoder(self, model_name: str, *, loader: Callable[[str], Any]) -> SkillEncoderLease: ...  # line 395
    def _skill_maybe_drain_locked(self, key: str, entry: _SkillEncoderEntry) -> None: ...  # line 494
    def _skill_unpin(self, key: str, entry: _SkillEncoderEntry) -> None: ...      # line 513
    def _dispose_skill_model(self, model: Any) -> None: ...                       # line 519
    def get_or_create_sync(self, model_name: str, model_type: str = "huggingface", **kwargs) -> Any: ...  # line 590
    def loaded_models(self) -> List[CacheKey]: ...                                # line 650
    def clear(self) -> None: ...                                                  # line 682

# parrot/skills/store.py
_SYNC_EMBEDDING_CONCURRENCY = 4                                                   # line 61
class SkillRegistry:                                                              # line 244
    def __init__(self, namespace: str = "default", embedding_model: str | Any = SKILL_EMBEDDING_MODEL,
                 dimension: int = 768, redis_url: str | None = None, persistence_path: Path | None = None,
                 extraction_llm: Any | None = None, min_diff_threshold: int = 50): ...  # line 266
    async def configure(self, extraction_llm: Any | None = None, embedding_model: Any | None = None, *,
                        share_embedding_model: bool = False) -> None: ...         # line 339
    def _validate_model_dimension(self) -> None: ...                              # line 443
    async def _release_setup_resources(self) -> None: ...                         # line 456
    async def _embedding_value(self, text: str) -> Any: ...                       # line 471
    async def _run_gated(self, function: Any, *args: Any, **kwargs: Any) -> Any: ...  # line 506
    async def embed_text(self, text: str) -> np.ndarray: ...                      # line 543
    async def read_skill(self, skill_id: str, version: int | None = None) -> str: ...  # line 781
    async def search_skills(self, query: str, category: SkillCategory | None = None, tags: list[str] | None = None,
                            include_deprecated: bool = False, max_results: int = 5, *,
                            query_embedding: np.ndarray | None = None) -> list[SkillSearchResult]: ...  # line 824
    async def cleanup(self) -> None: ...                                          # line 1221
def create_skill_registry(namespace: str, persistence_path: str | None = None, redis_url: str | None = None,
                          **kwargs) -> SkillRegistry: ...                         # line 1251

# parrot/skills/mixin.py
class SkillRegistryMixin:                                                         # line 52
    skill_embedding_model: Optional[Any] = None                                   # line 88
    share_embedding_model: bool = True                                            # line 89
    def skill_load_report(self, tenant: Optional[str] = None) -> SkillLoadReport: ...  # line 195
    async def _rebuild_skill_routing_indexes(self) -> None: ...                   # line 215
    async def _resolve_skill_turn(self, question: str) -> SkillTurn: ...          # line 251
    def _resolve_agents_dir(self) -> Optional[Path]: ...                          # line 396
    def _resolve_agent_root(self) -> Optional[Path]: ...                          # line 423
    def _resolve_skills_dir(self) -> Optional[Path]: ...                          # line 434
    async def _configure_skill_registry(self) -> None: ...                        # line 481
    async def _configure_tenant_store_registries(self) -> None: ...               # line 532
    def _current_store_registry(self, tenant: Optional[str] = None) -> Optional[SkillRegistry]: ...  # line 573
    async def _configure_skill_file_registry(self) -> None: ...                   # line 580
    async def search_skills(self, query: str, category: Optional[str] = None, max_results: int = 5,
                            tenant: Optional[str] = None) -> List[Dict[str, Any]]: ...  # line 991

# parrot/skills/routing.py
class RoutedSkill(BaseModel): name: str; source: Literal["file", "registry"]; similarity: float; token_count: int; content: str  # line 36
class SkillRouter:                                                                # line 101
    async def route(self, question: str, *, exclude: Collection[str] = ()) -> List[RoutedSkill]: ...  # line 124
def render_routed_skills(routed: Sequence[RoutedSkill]) -> str: ...               # line 206

# parrot/skills/file_registry.py
class SkillFileRegistry:                                                          # line 16
    def _register(self, skill: SkillDefinition) -> None: ...                      # line 139

# parrot/bots/abstract.py
    def _resolve_assets_agent_id(self) -> str: ...                                # line 1743
    def assets_dir(self) -> Path: ...                                             # line 1765 (property)

# packages/ai-parrot/src/parrot/bots/guardrails/builtin/prompt_injection.py
class PromptInjectionGuardrail(Guardrail):                                       # line 633
    def _wrap_flagged_input(text: str, threats: list[dict[str, Any]]) -> str: ...  # line 859 (staticmethod; M5 reuses its tag + <security_note> shape)

# packages/ai-parrot-server/src/parrot/handlers/studio/files.py
class _StudioFilesMixin:                                                          # line 79
    async def _resolve_agent(self, name: str) -> tuple[bool, str | None]: ...      # line 101
    def _validate_skill_content(content: str) -> str | None: ...                  # line 133 (staticmethod)
# .../studio/skills_catalog/_helpers.py
def _validate_skill_markdown(content: str) -> str | None: ...                     # line 76
```

### Does NOT Exist
- ~~`SkillEncoderPin`~~ — query `git grep -n "class SkillEncoderPin" -- packages` is empty (M1 creates it).
- ~~`EmbeddingRegistry._extract_output_dim`~~, ~~`_reset_skill_state_in_children`~~ — not defined (M1).
- ~~`_skill_embedding_executor`~~, ~~`SkillRegistry.borrow_encoder_from`~~, ~~`SkillRegistry._reconstruct_content`~~ — not defined (M2, M3).
- ~~`SkillRegistryMixin._skill_agent_id`~~, ~~`_legacy_skill_root`~~, ~~`_skill_identity`~~, ~~`_routing_store_registries`~~ —
  query `git grep -n "def _skill_agent_id\|def _legacy_skill_root\|def _skill_identity\|def _routing_store_registries" -- packages` is empty.
- ~~`SkillTriggerConflict`~~, ~~`SkillLoadReport.trigger_conflicts`~~ — query `git grep -n "class SkillTriggerConflict\|trigger_conflicts" -- packages` is empty.
- ~~`RoutedSkill.untrusted`~~, ~~`<untrusted_skill>`~~ — not defined (M5).
- ~~`_StudioFilesMixin._agent_skill_max_tokens`~~ — not defined (M6).

### Edit Sites (Blueprint Anchors)
<!-- Verified against: f9e758466e -->

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/embeddings/registry.py` | MODIFY | `CacheKey = Tuple[str, str, Optional[int], Optional[str], Optional[str]]` | `registry.py:43` | 1 |
| `packages/ai-parrot/src/parrot/embeddings/registry.py` | MODIFY | `    def use(self) -> ContextManager[Any]:` | `registry.py:93` | 1 |
| `packages/ai-parrot/src/parrot/embeddings/registry.py` | MODIFY | `    def _register_skill_fork_reset(self) -> None:` | `registry.py:179` | 1 |
| `packages/ai-parrot/src/parrot/embeddings/registry.py` | MODIFY | `        key: CacheKey = (model_name, model_type, matryoshka_dim, backend_val, file_name_val)` | `registry.py:351`, `:614` | 2 (get_or_create, get_or_create_sync) |
| `packages/ai-parrot/src/parrot/embeddings/registry.py` | MODIFY | `    def _skill_maybe_drain_locked(self, key: str, entry: _SkillEncoderEntry) -> None:` | `registry.py:494` | 1 |
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | `_SYNC_EMBEDDING_GATES: dict[int, tuple[Any, threading.BoundedSemaphore]] = {}` | `store.py:62` | 1 |
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | `    async def _run_gated(self, function: Any, *args: Any, **kwargs: Any) -> Any:` | `store.py:506` | 1 |
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | `            _reclaim_sync_embedding_gates()` | `store.py:1248` | 1 |
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | `    async def configure(` | `store.py:339` | 1 |
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | `    def _validate_model_dimension(self) -> None:` | `store.py:443` | 1 |
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | `    async def search_skills(` | `store.py:824` | 1 |
| `packages/ai-parrot/src/parrot/skills/store.py` | MODIFY | `        # Update access count` | `store.py:818` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `            registry._borrowed_encoder_lease = getattr(self._skill_registry, "_encoder_lease", None)` | `mixin.py:556` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `        agent_id = getattr(self, "name", None) or getattr(self, "agent_id", "default")` | `mixin.py:431`, `:495`, `:541` | 3 (`_resolve_agent_root`, `_configure_skill_registry`, `_configure_tenant_store_registries`) |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `        agent_id = getattr(self, "name", "agent")` | `mixin.py:888`, `:954`, `:982` | 3 (`_add_skill_tools`, `document_skill`, `extract_skills_from_conversation`) |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `    def _resolve_skills_dir(self) -> Optional[Path]:` | `mixin.py:434` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `                embedding_model=self.skill_embedding_model,` | `mixin.py:510` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `        self.__dict__["_skill_routing_indexes"] = indexes` | `mixin.py:242` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `                    registry_provider=lambda: self._current_store_registry(),` | `mixin.py:267` | 1 |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `    def skill_load_report(self, tenant: Optional[str] = None) -> SkillLoadReport:` | `mixin.py:195` | 1 |
| `packages/ai-parrot/src/parrot/skills/routing.py` | MODIFY | `class RoutedSkill(BaseModel):` | `routing.py:36` | 1 |
| `packages/ai-parrot/src/parrot/skills/routing.py` | MODIFY | `        registry_provider: Callable[[], Optional[SkillRegistry]],` | `routing.py:109` | 1 |
| `packages/ai-parrot/src/parrot/skills/routing.py` | MODIFY | `                registry_results = await registry.search_skills(` | `routing.py:144` | 1 |
| `packages/ai-parrot/src/parrot/skills/routing.py` | MODIFY | `def render_routed_skills(routed: Sequence[RoutedSkill]) -> str:` | `routing.py:206` | 1 |
| `packages/ai-parrot/src/parrot/skills/models.py` | MODIFY | `class SkillLoadReport(BaseModel):` | `models.py:125` | 1 |
| `packages/ai-parrot/src/parrot/skills/file_registry.py` | MODIFY | `    def _register(self, skill: SkillDefinition) -> None:` | `file_registry.py:139` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/studio/files.py` | MODIFY | `    def _validate_skill_content(content: str) -> str | None:` | `files.py:133` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/studio/files.py` | MODIFY | `            error = self._validate_skill_content(content)` | `files.py:286` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/studio/skills_catalog/_helpers.py` | MODIFY | `def _validate_skill_markdown(content: str) -> str | None:` | `_helpers.py:76` | 1 |
| `packages/ai-parrot-server/src/parrot/handlers/studio/skills_catalog/_import.py` | MODIFY | `        error = _validate_skill_markdown(markdown)` | `_import.py:124` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Async-first; synchronous encoder work never runs on the event loop thread. `asyncio.CancelledError` always propagates.
- `self.logger` / `self._skill_logger()` for warnings; one-time warnings use the existing `_warned_flags` set.
- Pydantic v2 for the new model; defaulted fields only, so existing serialized reports stay valid.
- Ledger linkage: M1 <- 2c1e7521f1cf, 0b83da06fffd, 8f00baa56eca, dd935db5c09e, 970e38286c54; M2 <- dd935db5c09e,
  970e38286c54, 6348d0d497f3, 0b83da06fffd; M3 <- c58cb6bd85ea, 38d1ac2221be, c67f65ea6534; M4 <- 4c7d87197fd5,
  70559797e80d; M5 <- 594f1d2f5d24, d68337099cbf, c67f65ea6534, 38d1ac2221be, 65bc105dcf32, 5238d81a7496; M6 <-
  5238d81a7496. Each task carries one `**Discovered-from**` line per issue it settles.

### Known Risks / Gotchas
- `ThreadPoolExecutor` worker threads are non-daemon in CPython >= 3.9 and joined at interpreter exit; a hung encoder
  call delays shutdown exactly as a hung default-executor call does today. Do not call `shutdown()` from `cleanup()`:
  the executor is process-wide.
- The weakref assertion (M2) can be flaky if a frame keeps the encoder: poll `gc.collect()` up to 2 s and drop the task
  object before checking.
- `RecordingRegistry.search_skills` in `test_routing.py` has a fixed signature; the router change must update it (add
  `**kwargs`) and keep its own post-filter, or `test_router_budget_exclude_and_dedup` fails open.
- `test_skill_tenant_mixin.py:129` asserts `child._borrowed_encoder_lease is parent._encoder_lease`; `borrow_encoder_from`
  must keep that attribute.
- The legacy fallback must not create the id-based `skills/` or `learned/` directories, or it turns itself off on the next
  start (the id tree would exist, though empty: the "non-empty" rule in §2 M4 covers an empty `learned/` only).
- `mixin.py` is edited by M2, M4, M5 and M6 and `store.py` by M2 and M3: the tasks run in a dependency chain.
- The DB namespace changes for agents with `name != agent_id` that have no legacy tree; their DB skills persisted under
  `org/<name>` in Redis are not migrated (Non-Goal). File persistence follows the resolved skills dir.

### External Dependencies
None.

## Worktree Strategy
One feature worktree (`feat-FEAT-1053-skills-mixin-tech-debt`). Module graph: M2 -> M1 (imports `SkillEncoderPin`);
M3 -> M2 (same `store.py`); M4 -> M3 (same `mixin.py` as M2's call site; `configure()` contract); M5 -> M3 (search
keywords) and M4 (same `mixin.py`); M6 -> M5 (same `mixin.py`). Shared files: `skills/store.py` (M2, M3),
`skills/mixin.py` (M2, M4, M5, M6), `tests/unit/test_skill_tenant_store.py` (M2), `tests/skills/test_routing.py` (M5),
`wiki/skills/skills.md` (M2, M4). No exclusive resources; no cross-feature dependency.

## Decisions

```yaml
schema_version: 1
document_id: skills-mixin-tech-debt
entries:
  - id: skill-identity-agent-id
    statement: SkillRegistryMixin keys skill directories, the skill DB namespace and skill owner ids on agent_id, using the legacy name-based tree only while the id-based tree is empty.
    relation: constrains
    about: [skills]
    targets: [sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_agent_root]
    contradicts: []
    supersedes: []
    rationale: "name is a display name; FEAT-707 documents AGENTS_DIR/{agent_id}/skills/ and c541118ce9 already moved the file trees to agent_id."
    rejected_alternatives: ["pure rename without fallback (silently drops existing name-based trees)", "automatic directory migration (moves operator files on start)"]
  - id: routed-agent-content-fenced
    statement: Agent-authored skill content (DB-registry skills and learned file skills) enters the routed system-prompt block only inside an untrusted_skill fence followed by a security note.
    relation: requires
    about: [skills]
    targets: [sym:packages/ai-parrot/src/parrot/skills/routing.py#render_routed_skills]
    contradicts: []
    supersedes: []
    rationale: "Registry skills are written by agents at runtime; the system-prompt tail is a trust boundary."
    rejected_alternatives: ["document the risk only", "run the prompt-injection detector on every routed body (latency per turn)"]
  - id: skill-encoder-bounded-executor
    statement: Synchronous skill-encoder inference runs on one process-wide bounded executor, and no module-level map keyed by model identity holds model references.
    relation: constrains
    about: [skills]
    targets: [file:packages/ai-parrot/src/parrot/skills/store.py]
    contradicts: []
    supersedes: []
    rationale: "Removes the CPython refcount reclaim and keeps queued calls off default-executor threads."
    rejected_alternatives: ["per-model semaphores keyed weakly (needs a lifecycle map again)", "per-model executors (one thread pool per model)"]
```

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:ef884ad5cd85d6b427ccc84c75c7b5b27d728e22b07490b91f842cf92bd1f48a evaluation_digest=sha256:17371ff7f85e7144630bc32abddaccc8a9119b099f08c35648edb7de22776db5 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:skills-mixin-tech-debt#routed-agent-content-fenced@1; scope: sym:packages/ai-parrot/src/parrot/skills/routing.py#render_routed_skills; message: sym:packages/ai-parrot/src/parrot/skills/routing.py#render_routed_skills impacts 5 dependent(s): sym:packages/ai-parrot/src/parrot/skills/resolver.py#SkillTurnResolver.resolve, sym:packages/ai-parrot/tests/skills/test_routing.py#test_router_budget_exclude_and_dedup, sym:packages/ai-parrot/tests/skills/test_routing.py#test_zero_limits_and_empty_render_skip_embedding, sym:packages/ai-parrot/tests/skills/test_turn_resolver.py#test_resolver_respects_preset_active_skill, sym:packages/ai-parrot/tests/skills/test_turn_resolver.py#test_resolver_sets_active_skill_and_strips
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:skills-mixin-tech-debt#skill-identity-agent-id@1; scope: sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_agent_root; message: sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_agent_root impacts 24 dependent(s): sym:packages/ai-parrot/src/parrot/bots/fireflies_insights.py#FirefliesInsightsAgent.configure, sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._after_tenant_reload, sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_skill_file_registry, sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_skill_registry, sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_tenant_store_registries, sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_skills_dir, sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin.reload_tenant_skills, sym:packages/ai-parrot/tests/bots/test_bot_assets_dir.py#test_skill_registry_mixin_reuses_abstract_bot_skills_dir, sym:packages/ai-parrot/tests/integration/test_skill_tenant_isolation.py#tenant_bot, sym:packages/ai-parrot/tests/integration/test_skill_tenant_isolation.py#test_fixed_tenant_instance, sym:packages/ai-parrot/tests/skills/test_skill_paths_dedupe.py#test_equivalent_spellings_of_convention_dir_are_skipped, sym:packages/ai-parrot/tests/skills/test_skill_paths_dedupe.py#test_repeated_extra_path_loads_once_and_distinct_paths_still_load, sym:packages/ai-parrot/tests/skills/test_skill_paths_dedupe.py#test_skill_path_equal_to_convention_dir_is_not_reloaded, sym:packages/ai-parrot/tests/skills/test_skill_paths_dedupe.py#test_skill_paths_without_agents_dir_still_load, sym:packages/ai-parrot/tests/unit/test_narrative_tenant.py#_Host._configure_skill_registry, sym:packages/ai-parrot/tests/unit/test_skill_tenant_hardening.py#test_layers_follow_instance_default_tenant_outside_ask, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_active_skill_property_is_request_local, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_flag_off_installs_exactly_todays_layer, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_only_bound_tenant_layer_renders, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_reload_removes_layer_of_deleted_tenant, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_save_learned_skill_refreshes_layers_and_views, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_tenant_layers_installed_per_view, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_toolkit_and_middleware_receive_view_provider, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_unknown_tenant_renders_global_layer

Diagnostics:
- none

Coverage:
- Subsystems: auth, bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, server, skills, tools
- Unmapped tags: embeddings, ledger-fix, routing, tenancy
- Targets resolved: 3/3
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
      "outputs",
      "server",
      "skills",
      "tools"
    ],
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "embeddings",
      "ledger-fix",
      "routing",
      "tenancy"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:17371ff7f85e7144630bc32abddaccc8a9119b099f08c35648edb7de22776db5",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:160aa9f8c92ed3ece7f16ad4b84f49dd6e202dc9b04c38ad268c86eb96410529",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/skills/routing.py#render_routed_skills impacts 5 dependent(s): sym:packages/ai-parrot/src/parrot/skills/resolver.py#SkillTurnResolver.resolve, sym:packages/ai-parrot/tests/skills/test_routing.py#test_router_budget_exclude_and_dedup, sym:packages/ai-parrot/tests/skills/test_routing.py#test_zero_limits_and_empty_render_skip_embedding, sym:packages/ai-parrot/tests/skills/test_turn_resolver.py#test_resolver_respects_preset_active_skill, sym:packages/ai-parrot/tests/skills/test_turn_resolver.py#test_resolver_sets_active_skill_and_strips",
      "participants": [
        {
          "decision_id": "adr:spec:skills-mixin-tech-debt#routed-agent-content-fenced",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/skills/routing.py#render_routed_skills"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:c8342a537dce8129b48fa215e99bf6ac968e655f069e93b41fd0abf7d3a206d4",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_agent_root impacts 24 dependent(s): sym:packages/ai-parrot/src/parrot/bots/fireflies_insights.py#FirefliesInsightsAgent.configure, sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._after_tenant_reload, sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_skill_file_registry, sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_skill_registry, sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_tenant_store_registries, sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_skills_dir, sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin.reload_tenant_skills, sym:packages/ai-parrot/tests/bots/test_bot_assets_dir.py#test_skill_registry_mixin_reuses_abstract_bot_skills_dir, sym:packages/ai-parrot/tests/integration/test_skill_tenant_isolation.py#tenant_bot, sym:packages/ai-parrot/tests/integration/test_skill_tenant_isolation.py#test_fixed_tenant_instance, sym:packages/ai-parrot/tests/skills/test_skill_paths_dedupe.py#test_equivalent_spellings_of_convention_dir_are_skipped, sym:packages/ai-parrot/tests/skills/test_skill_paths_dedupe.py#test_repeated_extra_path_loads_once_and_distinct_paths_still_load, sym:packages/ai-parrot/tests/skills/test_skill_paths_dedupe.py#test_skill_path_equal_to_convention_dir_is_not_reloaded, sym:packages/ai-parrot/tests/skills/test_skill_paths_dedupe.py#test_skill_paths_without_agents_dir_still_load, sym:packages/ai-parrot/tests/unit/test_narrative_tenant.py#_Host._configure_skill_registry, sym:packages/ai-parrot/tests/unit/test_skill_tenant_hardening.py#test_layers_follow_instance_default_tenant_outside_ask, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_active_skill_property_is_request_local, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_flag_off_installs_exactly_todays_layer, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_only_bound_tenant_layer_renders, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_reload_removes_layer_of_deleted_tenant, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_save_learned_skill_refreshes_layers_and_views, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_tenant_layers_installed_per_view, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_toolkit_and_middleware_receive_view_provider, sym:packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py#test_unknown_tenant_renders_global_layer",
      "participants": [
        {
          "decision_id": "adr:spec:skills-mixin-tech-debt#skill-identity-agent-id",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_agent_root"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:ef884ad5cd85d6b427ccc84c75c7b5b27d728e22b07490b91f842cf92bd1f48a",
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
    "structural_revision": "sha256:0df4da36b1f306b88086a179ab7b18a985fc3cc0a39f706cbbf609be584fe467",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions
- None blocking. Defaults chosen by this spec (changeable in review):
  - [x] The inference cap is process-wide (4), not per model — skill encoders are one shared model per process.
  - [x] A string `skill_embedding_model` is trusted and shareable; a blank one is an error.
  - [x] Learned file skills are fenced like registry skills; authored file skills are not.
  - [x] A failing dimension probe keeps the constructor dimension instead of failing `configure()`.
  - [x] Legacy mode keeps the `org/<name>` namespace so a legacy agent's file and DB skills stay together.
  - [x] Routing never counts as a skill access.
  - [x] `issue:3dfdde90e107` stays open and out of this spec.

---

## 9. Design Research Cross-Check
Status: skipped (skipped: /sdd-fix delegated authoring). Research: read-only triage of the 16 issues against
`origin/dev` @ `548a164d2d` / `f9e758466e` plus the baseline run in §4.

---

## 10. Documentation
- **Policy**: `required`
- **Pages**:
  - `wiki/stores/vector-stores-and-embeddings.md` — update: the cache key includes the provider output dimension (M1).
  - `wiki/skills/skills.md` — update: pin protocol and bounded executor (M2), string `skill_embedding_model` and agent identity (M4).
  - `wiki/skills/per-tenant-skills.md` — update: trees follow `agent_id`, the legacy name-based fallback and its warning (M4).
  - `wiki/skills/skill-routing-and-caching.md` — update: global + tenant registry merge, the untrusted fence and its trust boundary (M5).
- **API modules**: `parrot.embeddings.registry`, `parrot.skills.store`, `parrot.skills.mixin`, `parrot.skills.routing`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-19 | /sdd-fix (agent:sdd-fix:650a5e44) | Initial spec from `fixgroup:813f901cff2a` |
