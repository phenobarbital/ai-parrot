# TASK-6658: Skill load report records partial trigger collisions once; Studio validates skills at the agent limit

**Feature**: FEAT-1053 — skills mixin tech debt (encoder leases, store setup, agent identity, routing trust boundary)
**Spec**: `sdd/specs/skills-mixin-tech-debt.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6657
**Assigned-to**: unassigned

**Discovered-from**: `issue:5238d81a7496`

---

## Context

Implements spec §2 **M6** (§1 H) — parts 1 and 2 of `issue:5238d81a7496` (part 3, the missing routing warning, is
TASK-6657). `SkillFileRegistry._register` (`file_registry.py:139`) records one `SkillLoadReject` per colliding trigger
while the skill stays registered, so the skill shows as both loaded and rejected, with one warning per trigger. Studio
validates skill files with `parse_skill_file(tmp_path)` (`handlers/studio/files.py:146`, `skills_catalog/_helpers.py:86`),
i.e. at the deployment limit rather than the target agent's `skill_max_tokens`, and the comment at `files.py:150` still
names a pydantic `ValidationError` although `SkillTokenLimitError` raises now.

---

## Scope

**Ladder**: R7 · reuses the `SkillLoadReject` pattern (`models.py:114`) and the `_StudioFilesMixin._resolve_agent` registry
lookup (`files.py:101`) · est. 60 LOC

- `models.py`: add `SkillTriggerConflict(BaseModel)` (`path: Path`, `name: str`, `skipped_triggers: list[str]`,
  `owners: dict[str, str]` trigger -> owning skill) and `SkillLoadReport.trigger_conflicts: list[SkillTriggerConflict] = []`.
- `file_registry.py`: `_register` collects the colliding triggers of one skill and records ONE `SkillTriggerConflict` in a
  new `_trigger_conflicts` list with ONE WARNING listing them; no `SkillLoadReject` for it. A duplicate skill name stays a
  reject. Expose the defensive-copy property `trigger_conflicts`; `load()` clears the list (hot-adds through `add()` append).
- `mixin.py`: `skill_load_report` fills `trigger_conflicts` from the global and the resolved tenant registry, as it does for
  `rejected`.
- Studio: `_StudioFilesMixin._validate_skill_content(content, *, max_tokens=None)` and
  `_validate_skill_markdown(content, *, max_tokens=None)` pass `max_tokens` to `parse_skill_file`. New
  `_StudioFilesMixin._agent_skill_max_tokens(name) -> int | None`: `meta.factory.skill_max_tokens` when `meta.factory` is a
  class, else `meta.bot_config.config["skill_max_tokens"]`; only a positive `int` counts, anything else `None`. The legacy
  PUT (`files.py:286`) and the catalog import (`skills_catalog/_import.py:124`) pass it. Fix the comment at `files.py:149-151`.
- Tests: one new test in `test_load_report.py`, one in `test_files.py`, one in `test_skills_catalog.py`.

**NOT in scope**: Studio's database-backed asset validation (`storage/services/_common.py:241`, spec Non-Goal) — it keeps
calling the validator without `max_tokens`; routing (TASK-6657, done); wiki pages (TASK-6659).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/skills/models.py` | MODIFY | `SkillTriggerConflict`, `SkillLoadReport.trigger_conflicts` |
| `packages/ai-parrot/src/parrot/skills/file_registry.py` | MODIFY | one conflict record per skill, `trigger_conflicts` property |
| `packages/ai-parrot/src/parrot/skills/mixin.py` | MODIFY | `skill_load_report` fills `trigger_conflicts` |
| `packages/ai-parrot-server/src/parrot/handlers/studio/files.py` | MODIFY | `max_tokens` keyword, `_agent_skill_max_tokens`, PUT call site, comment |
| `packages/ai-parrot-server/src/parrot/handlers/studio/skills_catalog/_helpers.py` | MODIFY | `max_tokens` keyword |
| `packages/ai-parrot-server/src/parrot/handlers/studio/skills_catalog/_import.py` | MODIFY | pass the agent limit |
| `packages/ai-parrot/tests/skills/test_load_report.py` | MODIFY | `test_partial_trigger_collision_reported_once` |
| `packages/ai-parrot-server/tests/studio/test_files.py` | MODIFY | `test_studio_put_validates_at_agent_limit` |
| `packages/ai-parrot-server/tests/studio/test_skills_catalog.py` | MODIFY | `test_catalog_import_validates_at_agent_limit` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.skills.models import SkillDefinition, SkillLoadReject, SkillLoadReport  # verified: models.py:67, :114, :125
from parrot.skills.file_registry import SkillFileRegistry                         # verified: file_registry.py:16
from parrot.skills.parsers import parse_skill_file, resolve_skill_max_tokens       # verified: parsers.py:87, :60
import inspect                                                                     # stdlib (inspect.isclass in _agent_skill_max_tokens; add to files.py)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/skills/models.py
class SkillLoadReject(BaseModel):   # line 114: path, name, reason: Literal["token_limit", "invalid"], detail, token_count, max_tokens
class SkillLoadReport(BaseModel):   # line 125: max_tokens: int; loaded: list[str]; rejected: list[SkillLoadReject]
# packages/ai-parrot/src/parrot/skills/file_registry.py
class SkillFileRegistry:                                                          # line 16
    def __init__(...): ...                                                        # line 28 (self._rejects at :40)
    def rejects(self) -> List[SkillLoadReject]: ...                               # line 50 (property, defensive copy)
    async def load(self) -> None: ...                                             # line 58 (clears _rejects at :62)
    def _record_reject(self, skill: SkillDefinition, detail: str) -> None: ...    # line 123
    def _register(self, skill: SkillDefinition) -> None: ...                      # line 139 (trigger loop :147-155)
    def add(self, skill: SkillDefinition) -> None: ...                            # line 179 (hot-add -> _register)
# packages/ai-parrot/src/parrot/skills/mixin.py
    skill_max_tokens: Optional[int] = None                                        # line 84
    def skill_load_report(self, tenant: Optional[str] = None) -> SkillLoadReport: ...  # line 195
# packages/ai-parrot/src/parrot/skills/parsers.py
def parse_skill_file(file_path: Path, *, max_tokens: Optional[int] = None) -> SkillDefinition: ...  # line 87
# packages/ai-parrot/src/parrot/registry/registry.py
class BotMetadata:  factory: Union[Type[AbstractBot], AgentFactory, None]  # line 79; bot_config: Optional[Any] = None  # line 88
# packages/ai-parrot-server/src/parrot/handlers/studio/files.py
class _StudioFilesMixin:                                                          # line 79
    def _registry(self): ...                                                      # line 82 (bot_manager.registry)
    async def _resolve_agent(self, name: str) -> tuple[bool, str | None]: ...      # line 101 (registry.get_metadata(name) at :110)
    def _validate_skill_content(content: str) -> str | None: ...                  # line 133 (staticmethod; parse at :146)
class StudioFilesHandler(_StudioFilesMixin, StudioBaseView):                      # line 185
    async def _legacy_put(self, ...): ...                                         # line 239 (validator call at :286)
# .../studio/skills_catalog/_helpers.py
def _validate_skill_markdown(content: str) -> str | None: ...                     # line 76 (parse at :86)
# .../studio/skills_catalog/_import.py
class _StudioSkillsImportLegacyMixin:                                             # line 75
    async def _legacy_post(self, ...): ...                                        # line 78 (validator call at :124; composed with _StudioFilesMixin in skills_catalog/__init__.py:122)
```

### Does NOT Exist
- ~~`SkillTriggerConflict`~~, ~~`SkillLoadReport.trigger_conflicts`~~ — query
  `git grep -n "class SkillTriggerConflict\|trigger_conflicts" -- packages` is empty (this task).
- ~~`_StudioFilesMixin._agent_skill_max_tokens`~~ — not defined (this task).
- ~~`SkillLoadReject.reason == "trigger_collision"`~~ — the reason literal has only `"token_limit"` and `"invalid"`; do not add one.
- ~~`BotMetadata.skill_max_tokens`~~ — the limit lives on the factory class or in `bot_config.config`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/skills/models.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/skills/file_registry.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/skills/mixin.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/studio/files.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/studio/skills_catalog/_helpers.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/src/parrot/handlers/studio/skills_catalog/_import.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/skills/test_load_report.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/studio/test_files.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot-server/tests/studio/test_skills_catalog.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/models.py#SkillLoadReport",
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry.__init__",
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry.load",
    "sym:packages/ai-parrot/src/parrot/skills/file_registry.py#SkillFileRegistry._register",
    "sym:packages/ai-parrot/src/parrot/skills/mixin.py#SkillRegistryMixin.skill_load_report",
    "sym:packages/ai-parrot-server/src/parrot/handlers/studio/files.py#_StudioFilesMixin._validate_skill_content",
    "sym:packages/ai-parrot-server/src/parrot/handlers/studio/files.py#StudioFilesHandler._legacy_put",
    "sym:packages/ai-parrot-server/src/parrot/handlers/studio/skills_catalog/_helpers.py#_validate_skill_markdown",
    "sym:packages/ai-parrot-server/src/parrot/handlers/studio/skills_catalog/_import.py#_StudioSkillsImportLegacyMixin._legacy_post"
  ]
}
```

## Implementation Notes

### Key Constraints
- Defaulted fields only (`trigger_conflicts = []`), so existing serialized reports stay valid (spec §7).
- `_agent_skill_max_tokens` never raises: an unknown agent, a missing `bot_config` or a non-positive / non-int value
  (reject `bool`) all mean `None` (deployment default via `resolve_skill_max_tokens` inside the parser).
- Keep the 422 response shape (`code="invalid_frontmatter"`) unchanged.

---

## Implementation Blueprint

### Steps (in order)
1. Add the model and the report field — *why*: AC28 needs a place for the conflict.
2. Rewrite the trigger loop of `_register` and add the property — *why*: AC28.
3. Extend `skill_load_report` — *why*: the report surfaces it per view.
4. Add the Studio `max_tokens` plumbing and the two call sites; fix the comment — *why*: AC29/AC30.
5. Write the three tests.

### `packages/ai-parrot/src/parrot/skills/models.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'class SkillLoadReport(BaseModel):' models.py)
# BEFORE SkillLoadReport (verified: models.py:125) add, and append the field to SkillLoadReport
class SkillTriggerConflict(BaseModel):
    """A registered skill whose triggers were partly taken by earlier skills."""

    path: Path
    name: str
    skipped_triggers: list[str]
    owners: dict[str, str]


# inside SkillLoadReport, after "rejected: list[SkillLoadReject]":
    trigger_conflicts: list[SkillTriggerConflict] = []
```

### `packages/ai-parrot/src/parrot/skills/file_registry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    def _register(self, skill: SkillDefinition) -> None:' file_registry.py)
# REPLACE the trigger loop of _register (file_registry.py:146-155)
        self._by_name[skill.name] = skill
        skipped: list[str] = []
        owners: dict[str, str] = {}
        for trigger in skill.triggers:
            if trigger in self._skills:
                skipped.append(trigger)
                owners[trigger] = self._skills[trigger].name
                continue
            self._skills[trigger] = skill
        if skipped:
            # FILL IN: append ONE SkillTriggerConflict(path=skill.file_path, name=skill.name, skipped_triggers=skipped,
            # owners=owners) to self._trigger_conflicts and log ONE self.logger.warning listing the triggers — AC28
            pass
# Also: self._trigger_conflicts: List[SkillTriggerConflict] = [] in __init__ (next to self._rejects, :40);
# self._trigger_conflicts.clear() in load() (next to :62); and the property:
    @property
    def trigger_conflicts(self) -> List[SkillTriggerConflict]:
        """Defensive copy of the partial trigger collisions of the last load and hot-adds."""
        return list(self._trigger_conflicts)
```

### `packages/ai-parrot/src/parrot/skills/mixin.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    def skill_load_report(self, tenant: Optional\[str\] = None) -> SkillLoadReport:' mixin.py)
# FILL IN: in skill_load_report (mixin.py:195-213) collect conflicts next to "rejected": extend from
# global_registry.trigger_conflicts and tenant_registry.trigger_conflicts, then pass
# trigger_conflicts=list(conflicts) to SkillLoadReport(...) — bounded by AC28
```

### `packages/ai-parrot-server/src/parrot/handlers/studio/files.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    def _validate_skill_content(content: str) -> str | None:' files.py)
# REPLACE the signature and the parse call (files.py:133, :146); fix the comment at :149-151
    def _validate_skill_content(content: str, *, max_tokens: int | None = None) -> str | None:
            parse_skill_file(tmp_path, max_tokens=max_tokens)
            # ValueError (missing frontmatter fields) or SkillTokenLimitError (body over the agent's
            # skill_max_tokens) — both surfaced verbatim as the 422 message.

# AFTER _resolve_agent (files.py:101-120)
    def _agent_skill_max_tokens(self, name: str) -> int | None:
        """Positive skill_max_tokens of the registered bot class or bot_config; None for the deployment default."""
        # FILL IN: registry = self._registry(); meta = registry.get_metadata(name) if registry else None;
        # inspect.isclass(meta.factory) -> getattr(meta.factory, "skill_max_tokens", None), else
        # (meta.bot_config.config or {}).get("skill_max_tokens"); positive int (not bool) or None — AC29

# occurrences: 1 (verified: grep -c '            error = self._validate_skill_content(content)' files.py)
# REPLACE (verified: files.py:286)
            error = self._validate_skill_content(content, max_tokens=self._agent_skill_max_tokens(agent_name))
# FILL IN: use the agent-name variable _legacy_put already holds (read it from the method) — bounded by AC29
```

### `packages/ai-parrot-server/src/parrot/handlers/studio/skills_catalog/_helpers.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def _validate_skill_markdown(content: str) -> str | None:' _helpers.py)
# REPLACE the signature (verified: _helpers.py:76) and the parse call (:86)
def _validate_skill_markdown(content: str, *, max_tokens: int | None = None) -> str | None:
        parse_skill_file(tmp_path, max_tokens=max_tokens)
```

### `packages/ai-parrot-server/src/parrot/handlers/studio/skills_catalog/_import.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '        error = _validate_skill_markdown(markdown)' _import.py)
# REPLACE (verified: _import.py:124)
        error = _validate_skill_markdown(markdown, max_tokens=self._agent_skill_max_tokens(agent_name))
```
**Why**: the handler class composes `_StudioFilesMixin` (`skills_catalog/__init__.py:122`), so one helper serves both call
sites; `agent_name` is the variable `_legacy_post` already uses in its 409 message (`_import.py:118`).

### Tests (MODIFY)
```python
# test_load_report.py — append test_partial_trigger_collision_reported_once (reuse _write_skill at :68)
# test_files.py — add test_studio_put_validates_at_agent_limit to TestStudioFiles (register a BasicBot subclass with
#   skill_max_tokens = 50 through registry.register, as _register_agent at :71 does)
# test_skills_catalog.py — add test_catalog_import_validates_at_agent_limit to TestSkillsImport (:448)
# FILL IN: test bodies per Test Specification
```

### FILL IN checklist
- [ ] one conflict + one WARNING in `_register`; AC28
- [ ] `skill_load_report` conflicts; AC28
- [ ] `_agent_skill_max_tokens` and the `_legacy_put` agent variable; AC29
- [ ] three tests

---

## Acceptance Criteria

- [ ] AC28: a partially colliding skill is loaded, absent from `rejected`, and reported once in `trigger_conflicts` with one WARNING.
- [ ] AC29: Studio legacy PUT and catalog import validate at the registered agent's positive `skill_max_tokens`, else at the
  deployment default.
- [ ] AC30: the comment at the old `files.py:150` names `SkillTokenLimitError`.
- [ ] `ruff check` is clean on every changed file.

## Validation Commands

- `pytest packages/ai-parrot/tests/skills/test_load_report.py -q`
- `pytest packages/ai-parrot/tests/unit/test_skill_file_registry.py -q`
- `pytest packages/ai-parrot/tests/integration/test_skill_on_demand.py -q`
- `pytest packages/ai-parrot-server/tests/studio/test_files.py -q`
- `pytest packages/ai-parrot-server/tests/studio/test_skills_catalog.py -q`

## Test Specification

Names from spec §4, Module 6:

- `test_partial_trigger_collision_reported_once` — skill B shares two of three triggers with A -> B loaded, not in
  `rejected`, one `SkillTriggerConflict` with both triggers and their owners, one WARNING.
- `test_studio_put_validates_at_agent_limit` — a registered bot class with `skill_max_tokens = 50`: a 100-token skill PUT ->
  422; a bot without the attribute -> accepted at the deployment default.
- `test_catalog_import_validates_at_agent_limit` — the same rule for the catalog import into a registered agent.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug skills-mixin-tech-debt --feature-id FEAT-1053`), never on `dev`.
2. Read the spec (§1, §2 M6, §4, §5, §7); every `Depends-on` task must be `"done"` in `sdd/tasks/index/skills-mixin-tech-debt.json`.
3. Verify the Codebase Contract against the source before writing code; fix a stale entry first; never use anything
   listed under "Does NOT Exist".
4. Set this task `"in-progress"` (with `started_at`) in the index and commit only that file.
5. Implement from the Implementation Blueprint; complete every `# FILL IN:`; never change a signature or path it fixes.
6. Run the Validation Commands from the worktree root with
   `PYTHONPATH=packages/ai-parrot/src:packages/ai-parrot-embeddings/src:packages/ai-parrot-server/src` (the shared venv
   is editable-installed against the main checkout).
7. Commit only the files this task lists (never `git add .` / `-A`).
8. Close with `parrot sdd task close TASK-6658 skills-mixin-tech-debt verified` (never move the file by hand), fill in the
   Completion Note, and commit the SDD state.

---

## Completion Note


- Task: TASK-6658
- Feature: skills-mixin-tech-debt
- Implementation SHA: a4086ed7d92c5b96bc72558576dd0ee50d8e542c
- Closed at (UTC): 2026-12-19T21:58:12+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 259 · Tokens: 4956451/18029 |
