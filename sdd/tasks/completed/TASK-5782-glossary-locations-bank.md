# TASK-5782: Glossary locations, alias-bank file helpers and project paths

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5781
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3 (locations + bank) and the repository-sharing rule (Module 7, `glossary_source`). Every
reader of the glossary works from a compiled `bank.json` next to `glossary.db`; this task owns the file
helpers (load / merge / atomic write), the stdlib walk that finds the repository plane from any directory
(including a linked worktree), the deployment layer directories, and the two `WikiProjectConfig` additions.

---

## Scope

- Create `glossary/locations.py` (`DB_NAME`, `BANK_NAME`, `SHARED_DIRNAME`, `AGENT_DIRNAME`, `layer_dirs`).
- Create `glossary/bank.py` (stdlib only): `load_bank`, `merge_banks`, `write_bank`, `find_repo_plane_dir`.
- Add `WikiProjectConfig.glossary_source` (default `"wiki/glossary"`) and `WikiProjectConfig.glossary_path`.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_bank.py`.

**NOT in scope**: compiling a bank from the database (TASK-5783), composing views (TASK-5784).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/locations.py` | CREATE | Layer directory rules |
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/bank.py` | CREATE | Bank file helpers, repo-plane walk |
| `packages/ai-parrot/src/parrot/knowledge/wiki/project.py` | MODIFY | `glossary_source` field, `glossary_path()` |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_bank.py` | CREATE | Unit tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.utils.paths import secure_path, validate_path_segment      # verified: parrot/skills/tenancy.py:16
from parrot.knowledge.wiki.glossary.matcher import normalize_text      # created by TASK-5781 (stdlib only)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/utils/paths.py
def validate_path_segment(value: str, name: str = "path segment") -> str   # line 33
def secure_path(base, *segments) -> Path                                     # line 52 — refuses escapes

# packages/ai-parrot/src/parrot/knowledge/wiki/project.py
PARROT_DIR = ".parrot"                                                       # line 47
class WikiProjectConfig(BaseModel):                                          # line 590
    storage_dir: str = Field(default=f"{PARROT_DIR}/wiki")                   # line 633
    def ledger_path(self, root: Path) -> Path                                # line 758 → root / PARROT_DIR / "ledger"
    def schema_path(self, root: Path) -> Path                                # line 770
def _is_temp_root(candidate: Path) -> bool                                   # line 1031 — walk stops at the temp dir
def resolve_git_common_dir(git_dir: Path) -> Path                            # line 1507 — .git file → gitdir → commondir
def find_shared_root(start: Path | None = None) -> Path | None              # line 1568 — algorithm to mirror
```

### Does NOT Exist
- ~~`WikiProjectConfig.glossary_path`~~, ~~`WikiProjectConfig.glossary_source`~~ — added here.
- ~~Importing `parrot.knowledge.wiki.project` from `bank.py`~~ — forbidden: it costs ~0.26 s against
  ~0.05 s for the whole Claude hook module (measured); `bank.py` is on the prompt-hook path.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/locations.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/bank.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/project.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_bank.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#WikiProjectConfig",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#find_shared_root",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#resolve_git_common_dir",
    "sym:packages/ai-parrot/src/parrot/utils/paths.py#secure_path"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `bank.py` imports only the standard library plus `glossary.matcher` (itself stdlib-only).
- `merge_banks` precedence (spec §3 Module 3): banks are given highest precedence first; an entry is dropped
  when an earlier bank already has an entry with the same `normalize_text(name)`; an alias already claimed by
  an earlier bank is removed from a later entry (the entry stays, so `define_term` can still find it by id);
  senses of one name inside the **same** bank are all kept. Output keeps entry order: bank 1 entries, then
  bank 2, … with `version` = the input versions joined by `"+"`.
- `write_bank` is atomic: write to a temp file in the same directory, then `os.replace`.
- `find_repo_plane_dir(start)`: walk up from `start` to the first directory containing `.git` (stop at the
  system temp directory itself, like `_is_temp_root`); resolve the common git dir the way
  `resolve_git_common_dir` does (a `.git` *file* means a linked worktree: `gitdir:` → that dir's `commondir`);
  the shared root is the common dir's parent; return `<shared root>/.parrot/glossary` when it contains
  `bank.json`, else `None`. Never raise.
- Adding a field to `WikiProjectConfig` adds a key to newly saved `wiki.json` files
  (`save_project_config` dumps every field); that is expected. Existing project tests must pass.

---

## Implementation Blueprint

### Steps (in order)
1. Create `locations.py` — *why*: one place for every path rule (bots and CLI share it).
2. Create `bank.py` — *why*: the only reader/writer of `bank.json`, light enough for the hook.
3. Add the config field and method — *why*: repository plane location and tracked term-file directory.
4. Write the tests; run the regression project tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/locations.py` (CREATE)
```python
"""Where glossary planes live (FEAT-917)."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from parrot.knowledge.wiki.glossary.bank import BANK_NAME  # noqa: F401 — re-exported; bank.py owns the value
from parrot.utils.paths import secure_path, validate_path_segment

#: Deployment layer names (the same values as models.GlossaryLayer minus "repo"); declared locally so this
#: module does not depend on the pydantic models.
DeploymentLayer = Literal["agent_tenant", "agent", "shared_tenant", "shared"]

DB_NAME = "glossary.db"
SHARED_DIRNAME = "_glossary"  # AGENTS_DIR/_glossary
AGENT_DIRNAME = "glossary"  # AGENTS_DIR/{agent_id}/glossary
TENANTS_DIRNAME = "tenants"


def layer_dirs(agents_dir: Path, agent_id: str, tenant: str | None) -> list[tuple[DeploymentLayer, Path]]:
    """Plane directories in precedence order, highest first.

    agent_tenant  AGENTS_DIR/{agent_id}/tenants/{tenant}/glossary   (only when tenant)
    agent         AGENTS_DIR/{agent_id}/glossary
    shared_tenant AGENTS_DIR/_glossary/tenants/{tenant}             (only when tenant)
    shared        AGENTS_DIR/_glossary

    ``agent_id`` is trusted configuration (a bot name such as "HR Bot" is valid, exactly as skills join
    ``agents_dir / agent_id`` raw — skills/mixin.py:353): reject only an empty value, a path separator,
    "." / "..", or a result outside ``agents_dir``. ``tenant`` is request input: validate it with
    validate_path_segment and join the segments below the agent / shared roots with secure_path.
    A directory that does not exist is returned anyway.

    Raises:
        ValueError: On an unsafe ``agent_id`` (rules above) or an unsafe ``tenant``.
    """
    # FILL IN: agent_root = agents_dir / agent_id after the checks above (resolve and confirm containment);
    #   shared_root = agents_dir / SHARED_DIRNAME; tenant paths via secure_path(root, TENANTS_DIRNAME, tenant, ...)
    raise NotImplementedError
```
**Why**: the order is fixed by spec G4 (agent-tenant > agent > shared-tenant > shared). The layer names are
a local `Literal` on purpose — importing `models.GlossaryLayer` would make this task depend on TASK-5780 for a
type annotation only.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/bank.py` (CREATE)
```python
"""Compiled alias-bank file helpers (FEAT-917). Standard library only: runs in the prompt hook."""
from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Mapping, Sequence

from parrot.knowledge.wiki.glossary.matcher import normalize_text

logger = logging.getLogger(__name__)
BANK_NAME = "bank.json"
BANK_SCHEMA_VERSION = 1


def load_bank(plane_dir: Path) -> dict[str, Any] | None:
    """Read bank.json as a plain dict; None when missing, unreadable or schema_version != 1."""
    # FILL IN: json.load; validate {"schema_version": 1, "entries": list}; log debug on failure, never raise
    raise NotImplementedError


def write_bank(plane_dir: Path, bank: Mapping[str, Any]) -> Path:
    """Atomically write ``bank`` to ``plane_dir/bank.json`` (temp file + os.replace); return the path."""
    # FILL IN: tempfile.NamedTemporaryFile(dir=plane_dir, delete=False) + os.replace; utf-8, sort_keys=True
    raise NotImplementedError


def merge_banks(banks: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Merge banks given highest precedence first (name shadowing, alias shadowing, same-bank senses kept)."""
    # FILL IN: implement the precedence rules in Implementation Notes; never mutate the inputs
    raise NotImplementedError


def find_repo_plane_dir(start: Path | None = None) -> Path | None:
    """Return ``<shared root>/.parrot/glossary`` when it holds a bank, else None; never raises.

    Mirrors parrot.knowledge.wiki.project.find_shared_root without importing it.
    """
    # FILL IN: walk up to the nearest .git; stop at Path(tempfile.gettempdir()).resolve();
    #   resolve the common git dir (.git file -> gitdir -> commondir); check BANK_NAME — bounded by
    #   find_shared_root semantics (project.py:1568)
    raise NotImplementedError
```
**Why**: `bank.py` owns `BANK_NAME` (it must stay stdlib-only and cannot import `locations.py`, which imports
`parrot.utils.paths`); `locations.py` re-exports it so non-hook callers have one module for every path rule.

### `packages/ai-parrot/src/parrot/knowledge/wiki/project.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    storage_dir: str = Field(default=f"{PARROT_DIR}/wiki")' packages/ai-parrot/src/parrot/knowledge/wiki/project.py)
# AFTER — insert below `    storage_dir: str = Field(default=f"{PARROT_DIR}/wiki")` (verified: project.py:633)
    glossary_source: str = Field(default="wiki/glossary")

# occurrences: 1 (verified: grep -c '    def schema_path(self, root: Path) -> Path:' packages/ai-parrot/src/parrot/knowledge/wiki/project.py)
# BEFORE — insert above `    def schema_path(self, root: Path) -> Path:` (verified: project.py:770)
    def glossary_path(self, root: Path) -> Path:
        """Directory of the repository glossary plane (``.parrot/glossary``, FEAT-917).

        Args:
            root: Shared root (main checkout).

        Returns:
            ``<root>/.parrot/glossary``.
        """
        return root / PARROT_DIR / "glossary"
```
**Why**: same shape as `ledger_path` / `schema_path`. Document `glossary_source` in the class docstring's
attribute list (tracked Markdown term files, relative to the project root).

### FILL IN checklist
- [ ] `locations.layer_dirs` — 4 / 2 layers, validated segments
- [ ] `bank.load_bank` / `write_bank` / `merge_banks` / `find_repo_plane_dir` — per Implementation Notes
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] `layer_dirs(agents, "bot1", "acme")` returns the four layers in precedence order; with `tenant=None`, two.
- [ ] `layer_dirs(agents, "HR Bot", None)` works (bot names are trusted, like skills); `layer_dirs(agents, "../x", None)`
      and `layer_dirs(agents, "bot1", "../acme")` raise `ValueError`.
- [ ] `merge_banks` applies name shadowing, alias shadowing and keeps same-bank senses.
- [ ] `write_bank` + `load_bank` round-trip; a bank with `schema_version: 2` loads as `None`; garbage loads as `None`.
- [ ] `find_repo_plane_dir` finds the plane from a subdirectory and from a linked worktree; returns `None`
      when there is no bank.
- [ ] `WikiProjectConfig().glossary_source == "wiki/glossary"`; `glossary_path(root) == root/".parrot"/"glossary"`.
- [ ] `import parrot.knowledge.wiki.glossary.bank` does not import `parrot.knowledge.wiki.project`.
- [ ] `ruff check` passes; existing project tests pass.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_bank.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_project_roots.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_build_storage_dir.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_bank.py
import subprocess
import sys

import pytest

from parrot.knowledge.wiki.glossary.bank import find_repo_plane_dir, load_bank, merge_banks, write_bank
from parrot.knowledge.wiki.glossary.locations import layer_dirs


def _e(term_id, name, aliases, layer):
    return {"term_id": term_id, "name": name, "definition": "d", "aliases": aliases, "layer": layer}


def test_layer_dirs_order(tmp_path):
    names = [layer for layer, _ in layer_dirs(tmp_path, "bot1", "acme")]
    assert names == ["agent_tenant", "agent", "shared_tenant", "shared"]
    assert [layer for layer, _ in layer_dirs(tmp_path, "bot1", None)] == ["agent", "shared"]
    assert layer_dirs(tmp_path, "HR Bot", None)[0][1].name == "glossary"
    with pytest.raises(ValueError):
        layer_dirs(tmp_path, "../x", None)
    with pytest.raises(ValueError):
        layer_dirs(tmp_path, "bot1", "../acme")


def test_merge_banks_shadowing():
    high = {"schema_version": 1, "version": "a", "entries": [_e("term:lane.a", "Lane", ["lane"], "agent"),
                                                              _e("term:lane.b", "Lane", ["lane"], "agent")]}
    low = {"schema_version": 1, "version": "b", "entries": [_e("term:lane", "Lane", ["lane"], "shared"),
                                                             _e("term:road", "Road", ["road", "lane"], "shared")]}
    merged = merge_banks([high, low])
    ids = [e["term_id"] for e in merged["entries"]]
    assert ids == ["term:lane.a", "term:lane.b", "term:road"]
    assert merged["entries"][2]["aliases"] == ["road"]


def test_bank_roundtrip_and_rejects(tmp_path):
    write_bank(tmp_path, {"schema_version": 1, "version": "1", "entries": []})
    assert load_bank(tmp_path)["version"] == "1"
    (tmp_path / "bank.json").write_text('{"schema_version": 2, "entries": []}')
    assert load_bank(tmp_path) is None
    (tmp_path / "bank.json").write_text("garbage")
    assert load_bank(tmp_path) is None


def test_find_repo_plane_dir_from_worktree(tmp_path):
    main = tmp_path / "main"
    subprocess.run(["git", "init", "-q", str(main)], check=True)
    subprocess.run(["git", "-C", str(main), "commit", "-q", "--allow-empty", "-m", "x"], check=True)
    plane = main / ".parrot" / "glossary"
    plane.mkdir(parents=True)
    write_bank(plane, {"schema_version": 1, "version": "1", "entries": []})
    (main / "sub").mkdir()
    assert find_repo_plane_dir(main / "sub") == plane.resolve()
    wt = tmp_path / "wt"
    subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", str(wt)], check=True)
    assert find_repo_plane_dir(wt) == plane.resolve()


def test_bank_module_is_light():
    code = "import sys, parrot.knowledge.wiki.glossary.bank as b; print('parrot.knowledge.wiki.project' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "False"
```
Note: `git commit` in a fresh repo needs an identity; set `-c user.email=t@t -c user.name=t` (or the
`GIT_AUTHOR_*` / `GIT_COMMITTER_*` env vars) in the test.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5781 is `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract; set this task `in-progress` and commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5782 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-sol
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-sol · Backend: codex · Model: gpt-5.6-sol · Attempts: 1 · Duration: 374s · Tokens: n/a. Merge-tier run: 103 passed, 1 known unrelated failure (issue:1a14d2dda7dc). No corrections.

**Deviations from spec**: none
