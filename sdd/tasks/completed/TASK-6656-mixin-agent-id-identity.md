# TASK-6656: SkillRegistryMixin keys skills on agent_id with a legacy name-tree fallback; a string skill_embedding_model is a trusted name

**Feature**: FEAT-1053 — skills mixin tech debt (encoder leases, store setup, agent identity, routing trust boundary)
**Spec**: `sdd/specs/skills-mixin-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6655
**Assigned-to**: unassigned

**Discovered-from**: `issue:4c7d87197fd5`
**Discovered-from**: `issue:70559797e80d`

---

## Context

Implements spec §2 **M4** (§1 F). The mixin still derives its identity from the display name:
`getattr(self, "name", None) or getattr(self, "agent_id", "default")` (`mixin.py:431`, `:495`, `:541`) and
`getattr(self, "name", "agent")` (`:888`, `:954`, `:982`) for the DB namespace `{org_id}/{name}`, the tenant store
namespaces and the owner id of the skill tools. Since `c541118ce9` the file trees follow `AbstractBot.assets_dir`
(`agents_dir / agent_id`), so file and DB skills of one agent live under two keys, and every agent whose skills sit under
`agents_dir/<name>/` silently loses its file skills — the eight integration tests listed in spec §4 Validation Notes are red
on `dev` because of it (`issue:4c7d87197fd5`; PR #2212 deduplicated `skill_paths` but did not fix this). Separately a string
`skill_embedding_model` is forwarded as an injected object, never resolved or shared (`issue:70559797e80d`).

---

## Scope

**Ladder**: R7 · reuses `AbstractBot._resolve_assets_agent_id` (`bots/abstract.py:1743`) and `AbstractBot.assets_dir`
(`bots/abstract.py:1765`) · est. 80 LOC

- Add `_skill_agent_id()`, `_legacy_skill_root()` and `_skill_identity()` (spec §3 M4 skeleton, rules in spec §2 M4).
- `_resolve_agent_root()`: the legacy root when in use, else `assets_dir` when the host has it, else
  `agents_dir / _skill_agent_id()`. `_resolve_skills_dir()`: explicit `_skills_dir` first (unchanged), then
  `legacy / "skills"` when in use, then today's order.
- Replace the six `getattr(self, "name", ...)` id expressions with `self._skill_identity()` (DB namespace
  `f"{org_id}/{identity}"`, tenant namespaces `f"{org_id}/{identity}/{tenant}"`, and the `agent_id` passed in
  `_add_skill_tools`, `document_skill` and `extract_skills_from_conversation`).
- In `_configure_skill_registry`: a `str` `skill_embedding_model` goes to `create_skill_registry(..., embedding_model=<name>)`
  and `configure(embedding_model=None, share_embedding_model=...)`; a blank string raises
  `ValueError("skill_embedding_model must be a non-empty model name or an embedding object")`; objects keep today's path.
- Create `tests/skills/test_skill_agent_id.py` with the five Module 4 tests.

**NOT in scope**: changing `AbstractBot.agent_id` resolution (spec Non-Goal); migrating `agents_dir/<name>/` trees or Redis
namespaces (Non-Goal); routing (TASK-6657); load report (TASK-6658); the eight integration tests' files — they must pass
UNCHANGED; wiki pages (TASK-6659).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | identity helpers, legacy root, six id sites, string model name |
| `packages/ai-parrot/tests/skills/test_skill_agent_id.py` | CREATE | five Module 4 tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.skills.mixin import SkillRegistryMixin        # verified: mixin.py:52
from parrot.skills.store import create_skill_registry     # verified: store.py:1251 (already imported by mixin.py)
from pathlib import Path                                  # already imported by mixin.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/skills/mixin.py
class SkillRegistryMixin:                                                         # line 52
    skill_embedding_model: Optional[Any] = None                                   # line 88
    share_embedding_model: bool = True                                            # line 89
    def _skill_logger(self) -> logging.Logger: ...                                # line 147
    def _resolve_agents_dir(self) -> Optional[Path]: ...                          # line 396
    def _resolve_agent_root(self) -> Optional[Path]: ...                          # line 423 (name-first getattr at :431)
    def _resolve_skills_dir(self) -> Optional[Path]: ...                          # line 434 (explicit _skills_dir :436, skills_dir :441)
    async def _configure_skill_registry(self) -> None: ...                        # line 481 (namespace :495-497, configure :509-512)
    async def _configure_tenant_store_registries(self) -> None: ...               # line 532 (id :541, namespace :549)
    async def _add_skill_tools(self) -> None: ...                                 # line 877 (id :888)
    async def document_skill(self, ...): ...                                      # line 936 (id :954)
    async def extract_skills_from_conversation(self, ...): ...                    # line 969 (id :982)
# packages/ai-parrot/src/parrot/bots/abstract.py
    def _resolve_assets_agent_id(self) -> str: ...                                # line 1743 (non-blank str agent_id, else default)
    def assets_dir(self) -> Path: ...                                             # line 1765 (property; _assets_dir override :1771)
    def skills_dir(self) -> Path: ...                                             # line 1781 (property; _skills_dir override :1783)
# packages/ai-parrot/src/parrot/skills/store.py
def create_skill_registry(namespace: str, persistence_path: str | None = None, redis_url: str | None = None,
                          **kwargs) -> SkillRegistry: ...                         # line 1251 (kwargs reach SkillRegistry(embedding_model=...))
```

### Does NOT Exist
- ~~`SkillRegistryMixin._skill_agent_id`~~, ~~`_legacy_skill_root`~~, ~~`_skill_identity`~~ — query
  `git grep -n "def _skill_agent_id\|def _legacy_skill_root\|def _skill_identity" -- packages` is empty (this task).
- ~~`AbstractBot.legacy_assets_dir`~~ / ~~`AbstractBot.agent_name_dir`~~ — no such fallback exists on the bot.
- ~~`parrot.skills.migrate`~~ — there is no migration helper; the fallback only reads.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/skills/mixin.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/skills/test_skill_agent_id.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_agent_root",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._resolve_skills_dir",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_skill_registry",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._configure_tenant_store_registries",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin._add_skill_tools",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin.document_skill",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin.extract_skills_from_conversation"
  ]
}
```

## Implementation Notes

### Key Constraints
- `_legacy_skill_root()` returns `agents_dir / name` only when ALL hold: `name` is a non-blank string different from
  `_skill_agent_id()`; no explicit `_assets_dir` or `_skills_dir` override is set; the id-based root has neither a `skills/`
  directory with at least one entry other than an empty `learned/` nor a `tenants/` directory; and the name-based root has
  a `skills/` or `tenants/` directory. Then ONE deprecation WARNING per instance ("loading skills from the legacy
  name-based directory <legacy>; move them to <id-based>"), remembered in the existing `_warned_flags` set.
- The fallback must NOT create any id-based directory, or it turns itself off on the next start (spec §7).
- Legacy agents keep their `org/<name>` namespace so their file and DB skills stay together (decision §8).
- The eight integration tests named in spec §4 Validation Notes must turn green with their files unchanged (AC18).

---

## Implementation Blueprint

### Steps (in order)
1. Add the three helpers next to `_resolve_agent_root` — *why*: one place decides identity.
2. Rewrite `_resolve_agent_root` / `_resolve_skills_dir` on them — *why*: AC16/AC17.
3. Replace the six id expressions — *why*: AC16, namespaces and owner ids follow the same identity.
4. Add the string branch in `_configure_skill_registry` — *why*: AC19.
5. Write `test_skill_agent_id.py`, then run the two integration files — *why*: AC18.

### `packages/ai-parrot/src/parrot/skills/mixin.py` (MODIFY)
```python
# occurrences: 3 (verified: grep -c '        agent_id = getattr(self, "name", None) or getattr(self, "agent_id", "default")' mixin.py)
# FILL IN: disambiguate — the three sites are _resolve_agent_root (mixin.py:431), _configure_skill_registry (:495) and
# _configure_tenant_store_registries (:541). In the last two replace the line with:
        agent_id = self._skill_identity()
# _resolve_agent_root is rewritten below.

# REPLACE _resolve_agent_root (verified: mixin.py:423-432) and add the helpers above it
    def _skill_agent_id(self) -> str:
        """Non-blank agent_id, else non-blank name, else "default"."""
        for value in (getattr(self, "agent_id", None), getattr(self, "name", None)):
            if isinstance(value, str) and value.strip():
                return value
        return "default"

    def _legacy_skill_root(self) -> Optional[Path]:
        """agents_dir / name while only the legacy name-based skill tree exists (one deprecation WARNING); else None."""
        # FILL IN: the four conditions of Key Constraints; compute the id-based root WITHOUT creating it; warn once via
        # self.__dict__.setdefault("_warned_flags", set()) under the key "skill_legacy_root" — bounded by AC17

    def _skill_identity(self) -> str:
        """name while the legacy root is in use, else _skill_agent_id(); the key of namespaces and owner ids."""
        return str(getattr(self, "name")) if self._legacy_skill_root() is not None else self._skill_agent_id()

    def _resolve_agent_root(self) -> Optional[Path]:
        """Resolve the per-agent root: the legacy name tree when in use, else assets_dir, else agents_dir / agent id."""
        agents_dir = self._resolve_agents_dir()
        if agents_dir is None:
            return None
        legacy = self._legacy_skill_root()
        if legacy is not None:
            return legacy
        assets = getattr(self, "assets_dir", None)
        if assets is not None:
            return Path(assets)
        return agents_dir / self._skill_agent_id()
```
**Why this shape**: spec §3 M4 fixes the helper names; `_skill_identity` keeps a legacy agent's persisted namespace.

```python
# occurrences: 1 (verified: grep -c '    def _resolve_skills_dir(self) -> Optional\[Path\]:' mixin.py)
# INSIDE _resolve_skills_dir, AFTER "if self._resolve_agents_dir() is None: return None" (verified: mixin.py:439-440)
        legacy = self._legacy_skill_root()
        if legacy is not None:
            return legacy / "skills"
```

```python
# occurrences: 3 (verified: grep -c '        agent_id = getattr(self, "name", "agent")' mixin.py)
# FILL IN: disambiguate — _add_skill_tools (mixin.py:888), document_skill (:954), extract_skills_from_conversation (:982);
# replace each with:
        agent_id = self._skill_identity()
```

```python
# occurrences: 1 (verified: grep -c '                embedding_model=self.skill_embedding_model,' mixin.py)
# In _configure_skill_registry: BEFORE create_skill_registry (mixin.py:502) decide the model path, then pass it
        model_setting = self.skill_embedding_model
        registry_kwargs: Dict[str, Any] = {}
        injected = model_setting
        if isinstance(model_setting, str):
            if not model_setting.strip():
                raise ValueError("skill_embedding_model must be a non-empty model name or an embedding object")
            registry_kwargs["embedding_model"] = model_setting
            injected = None
        # FILL IN: pass **registry_kwargs to create_skill_registry(...) and embedding_model=injected to configure(...)
        # (replacing "embedding_model=self.skill_embedding_model," at mixin.py:510) — bounded by AC19
```
**Why**: a string is trusted class configuration, so it takes the shareable trusted-name path of `configure()` (decision §8).

### `packages/ai-parrot/tests/skills/test_skill_agent_id.py` (CREATE)
```python
"""Skill identity follows agent_id, with a legacy name-tree fallback (FEAT-1053 M4)."""
from __future__ import annotations

import logging

import pytest

from parrot.skills.mixin import SkillRegistryMixin


@pytest.mark.asyncio
async def test_agent_id_preferred_over_name(tmp_path) -> None:
    """name="Pokemon Finance", agent_id="pokemon_finance": skills under agents/pokemon_finance/skills load."""
    # FILL IN: load_skill finds it, namespace default/pokemon_finance, no agents/"Pokemon Finance"/ created


@pytest.mark.asyncio
async def test_legacy_name_tree_fallback_warns_once(tmp_path, caplog) -> None:
    """Skills only under agents/<name>/skills load with one deprecation WARNING and namespace default/<name>."""
    # FILL IN: assert no id-based directory was created


@pytest.mark.asyncio
async def test_id_tree_wins_over_legacy_tree(tmp_path, caplog) -> None:
    """With both trees present the id-based one loads and nothing is logged."""
    # FILL IN


@pytest.mark.asyncio
async def test_tenant_trees_follow_resolved_root(tmp_path) -> None:
    """Legacy and id-based tenants/<t>/skills trees load from the resolved root; namespaces use _skill_identity()."""
    # FILL IN


@pytest.mark.asyncio
async def test_string_skill_embedding_model_is_a_trusted_name(tmp_path, monkeypatch) -> None:
    """A str skill_embedding_model becomes the store's model name and takes the shared path; a blank one raises."""
    # FILL IN: patch the store's encoder loader; assert _embedding_model_name == "fake-model" and a lease was acquired
```
**Why this shape**: names from spec §4 Module 4. Build the host as the existing tests do (a `SkillRegistryMixin` subclass
over a bot base, `agents_dir` set to `tmp_path`); see `tests/skills/test_skill_paths_dedupe.py` and
`tests/integration/test_skill_tenant_isolation.py` for the fixtures.

### FILL IN checklist
- [ ] `_legacy_skill_root` conditions, no directory creation, one WARNING; AC17
- [ ] the six identity sites; AC16
- [ ] string model branch wiring; AC19
- [ ] the five test bodies

---

## Acceptance Criteria

- [ ] AC16: with `name != agent_id`, file skills, tenant trees, learned skills, the DB namespace and tool owner ids all use `agent_id`.
- [ ] AC17: a legacy `agents_dir/<name>/` tree loads while the id-based tree is empty, with one deprecation WARNING, its
  `org/<name>` namespace, and no id-based directory created.
- [ ] AC18: the eight red integration tests listed in spec §4 Validation Notes pass, with their test files unchanged.
- [ ] AC19: a `str` `skill_embedding_model` takes the trusted-name (shareable) path; a blank one raises `ValueError`; objects
  keep the injected path.
- [ ] AC20: `tests/bots/test_bot_assets_dir.py` and `tests/skills/test_skill_paths_dedupe.py` stay green.
- [ ] `ruff check` is clean on every changed file.

## Validation Commands

- `pytest packages/ai-parrot/tests/skills/test_skill_agent_id.py -q`
- `pytest packages/ai-parrot/tests/integration/test_skill_on_demand.py -q`
- `pytest packages/ai-parrot/tests/integration/test_skill_tenant_isolation.py -q`
- `pytest packages/ai-parrot/tests/bots/test_bot_assets_dir.py -q`
- `pytest packages/ai-parrot/tests/skills/test_skill_paths_dedupe.py -q`
- `pytest packages/ai-parrot/tests/unit/test_skill_tenant_mixin.py -q`
- `pytest packages/ai-parrot/tests/unit/test_skill_tenant_wiring.py -q`
- `pytest packages/ai-parrot/tests/unit/test_skill_tenant_hardening.py -q`
- `pytest packages/ai-parrot/tests/unit/test_narrative_tenant.py -q`

## Test Specification

See the CREATE block above (spec §4, Module 4). `test_agent_id_preferred_over_name` and
`test_string_skill_embedding_model_is_a_trusted_name` fail on `dev` today. The integration reds are
`test_skill_on_demand.py::test_load_report_lists_over_limit_skill`, `::test_agent_limit_override`,
`::test_routing_respects_tenant_view` and `test_skill_tenant_isolation.py::test_two_tenants_concurrent_on_singleton`,
`::test_trigger_isolation_concurrent`, `::test_fixed_tenant_instance`, `::test_global_only_end_to_end`,
`::test_read_skill_asset_tenant_composite`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug skills-mixin-tech-debt --feature-id FEAT-1053`), never on `dev`.
2. Read the spec (§1, §2 M4, §4, §5, §7); every `Depends-on` task must be `"done"` in `sdd/tasks/index/skills-mixin-tech-debt.json`.
3. Verify the Codebase Contract against the source before writing code; fix a stale entry first; never use anything
   listed under "Does NOT Exist".
4. Set this task `"in-progress"` (with `started_at`) in the index and commit only that file.
5. Implement from the Implementation Blueprint; complete every `# FILL IN:`; never change a signature or path it fixes.
6. Run the Validation Commands from the worktree root with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src:packages/ai-parrot-server/src` (the shared venv
   is editable-installed against the main checkout).
7. Commit only the files this task lists (never `git add .` / `-A`).
8. Close with `parrot sdd task close TASK-6656 skills-mixin-tech-debt verified` (never move the file by hand), fill in the
   Completion Note, and commit the SDD state.

---

## Completion Note


- Task: TASK-6656
- Feature: skills-mixin-tech-debt
- Implementation SHA: 1864e7f6b545ad3698303d2db46a7b112d72e2c4
- Closed at (UTC): 2026-12-19T21:01:58+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: 193 · Tokens: 1898128/4364 |
