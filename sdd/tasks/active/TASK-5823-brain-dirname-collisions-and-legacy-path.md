# TASK-5823: Brain directory names never collide, and a legacy brain under the raw agent name is reported

**Feature**: FEAT-889 — Agent's Brain
**Spec**: `sdd/specs/agent-brain.spec.md`
**Status**: in-progress
**Priority**: low
**Estimated effort**: XS (< 1h)
**Depends-on**: TASK-5813, TASK-5816, TASK-5822
**Assigned-to**: unassigned
**Discovered-from**: `issue:ec3e783f15ec`

## Context

Ledger follow-up `issue:ec3e783f15ec` (minor bug) from the FEAT-889 feature review, on
`memory/dream/service.py#_agent_dirname`:

- `_agent_dirname` sanitises the display name, so `Sales Bot` and `Sales-Bot` map to one brain root and
  share a brain.
- A name with no ASCII alphanumeric character raises in `configure()`, so such an agent cannot enable the
  brain at all.
- FEAT-390 named the directory with the raw agent id (spec §3: default `~/.parrot/brains/<agent_id>`). A
  legacy brain of an agent whose name needs sanitising sits under the raw name, so `start()` never warns
  about it.

The issue's own fix: append a short hash when sanitising changes the name, and also check the raw path.

## Scope

- `_agent_dirname(agent_id)`: a name that already is a safe segment is returned unchanged; any other name
  is sanitised and suffixed with `-<12 hex of sha256(raw name)>`; a name with nothing left after
  sanitising becomes `agent-<hash>`; a blank name still raises.
- `_legacy_brain_roots(agent_id, brain_root)`: with the default root, also the raw-name directory under
  the brains dir, when the raw name is one path segment (no `/`, NUL, `.`/`..`). It is only probed with
  `is_file()`, never created or written, so spaces and non-ASCII qualify. `secure_path` cannot be used
  for it: `SAFE_SEGMENT_RE` rejects spaces.
- `BrainService.start()` warns once per legacy root that holds a `wiki.db`. An explicit `brain_root`
  keeps today's single check.
- `wiki/memory/agent-brain.md`: the naming rule and the raw-name legacy path.

**NOT in scope**: migrating legacy brains, changing an explicit `brain_root`, the other FEAT-889 issues.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/memory/dream/service.py` | MODIFY | Collision-free dirname, raw-name legacy probe |
| `packages/ai-parrot/tests/memory/dream/test_service.py` | MODIFY | Naming and legacy tests; the display-name test's expectation changes |
| `wiki/memory/agent-brain.md` | MODIFY | Naming rule, legacy path |

## Codebase Contract (Anti-Hallucination)

Verified against `125e953745` on `feat-FEAT-889-agent-brain`, 2026-12-01.

### Verified Imports

```python
from parrot.memory.dream import BrainService, DreamConfig
from parrot.utils.paths import secure_path
from parrot.memory.dream.scope import has_legacy_brain
```

### Existing Signatures to Use

- `_agent_dirname(agent_id: str) -> str` and `_UNSAFE_RUN = re.compile(r"[^A-Za-z0-9._-]+")` — `memory/dream/service.py:30-38`.
- `secure_path(base, *segments, name="path segment") -> Path` — `utils/paths.py:52`; each segment must match
  `SAFE_SEGMENT_RE = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"` (`utils/paths.py:30`).
- `has_legacy_brain(brain_root: Path) -> bool` — `memory/dream/scope.py:50`.

### Does NOT Exist

- A FEAT-390 brain-path helper on `dev`: the raw-name rule comes from the spec (§3) and the issue.

## Acceptance Criteria

- [ ] **AC-1**: `Sales Bot` and `Sales-Bot` get different brain roots; `Sales-Bot` keeps its plain name, and the
  same name always maps to the same root.
- [ ] **AC-2**: A name with no usable character gets an `agent-<hash>` root instead of raising; two such names
  differ; a blank name still raises.
- [ ] **AC-3**: With the default root, a `wiki.db` under the raw agent-name directory is named in the legacy
  WARNING and left untouched.
- [ ] **AC-4**: `wiki/memory/agent-brain.md` describes the naming rule and the raw-name legacy path.

## Validation Commands

- `pytest packages/ai-parrot/tests/memory/dream/test_service.py packages/ai-parrot/tests/memory/dream/test_scope.py -q`

## Test Specification

`test_default_root_for_display_name` (AC-1, expectation changed from `Sales-Bot`),
`test_default_root_for_name_without_safe_characters` (AC-2), `test_legacy_brain_under_raw_agent_id_is_reported`
(AC-3). The existing `test_legacy_brain_warning_once` keeps the explicit-root behaviour.

## Agent Instructions

Implemented by hand from `/sdd-fix issue:7fcd5d52f2be` (group `fixgroup:1e63b2b4c9ca`) in the feature worktree.
Close with `scripts/sdd/close_task.sh TASK-5823 agent-brain verified`.

## Completion Note

*(Agent fills this in when done)*
