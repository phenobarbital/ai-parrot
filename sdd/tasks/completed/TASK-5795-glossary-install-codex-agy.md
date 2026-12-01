# TASK-5795: Install the glossary prompt hook for codex and agy

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5790
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 12 (codex, agy) and §6 Host hook facts (verified live 2026-12-01). The codex and Google/agy wiki
integrations gain a prompt-time hook running `wikitoolkit glossary-hook --host codex|agy` (TASK-5790). Both
hook files are **shared with `parrot/sdd/installer.py`** (which writes experience and permission hooks there),
so this task merges by identity and never rewrites or drops foreign content. An invalid agy group makes agy
ignore the whole file, so the agy entry shape must be exact.

---

## Scope

- `codex/installer.py`: `_install_glossary_hook` / `_uninstall_glossary_hook` for `.codex/hooks.json`; call
  them from `install_codex_integration` / `uninstall_codex_integration`.
- `google/installer.py`: `AGY_GLOSSARY_GROUP`, `_install_glossary_hook` / `_uninstall_glossary_hook` for
  `.agents/hooks.json`; call them from `install_google_integration` / `uninstall_google_integration`.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_install_codex_agy.py`.

**NOT in scope**: Claude Code (TASK-5794); `parrot/sdd/installer.py` (unchanged).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/codex/installer.py` | MODIFY | `.codex/hooks.json` entry |
| `packages/ai-parrot/src/parrot/knowledge/wiki/google/installer.py` | MODIFY | `.agents/hooks.json` named group |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_install_codex_agy.py` | CREATE | Tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.codex import assets      # verified: codex/installer.py:11
from parrot.knowledge.wiki.google import assets     # verified: google/installer.py:12
from parrot.knowledge.wiki.glossary.hook import HOOK_SUBCOMMAND   # TASK-5790 (test only)
```

### Existing Signatures to Use
```python
# codex/assets.py:60 and google/assets.py:70 (identical shape)
def resolve_binary(root: Path, name: str) -> str     # project venv, then PATH, then bare name

# packages/ai-parrot/src/parrot/knowledge/wiki/codex/installer.py
def install_codex_integration(...)                   # line 427
    actions.append(_install_rules(root, portable=portable))      # line 477 (occurrences: 1)
def uninstall_codex_integration(root: Path) -> list[str]:        # line 492
    if not actions:                                              # line 534 (occurrences: 1)
        actions.append("nothing to remove — integration not installed")

# packages/ai-parrot/src/parrot/knowledge/wiki/google/installer.py
def install_google_integration(...)                  # line 448
    actions.extend(_install_mcp(root, mcp_path=mcp_config_path, portable=portable))   # line 496 (occurrences: 1)
def uninstall_google_integration(...)                # line 512
    if not actions:                                  # line 582 (occurrences: 1)
```

Host facts (spec §6, verified live):
- codex `.codex/hooks.json`: `{"hooks": {"<Event>": [{"matcher"?: "...", "hooks": [{"type": "command", "command": "...", "timeout": N}]}]}}`.
  Our entry: event `UserPromptSubmit`, no matcher. Project hooks run only in a **trusted** codex project and are
  skipped under `--ignore-user-config`.
- agy `.agents/hooks.json`: top-level **named groups**; each maps an event to a list. `PreInvocation` takes a
  **flat** list of command hooks (a nested `{"hooks": [...]}` group is rejected and one invalid group makes agy
  ignore the whole file). Our group: `"parrot-wiki-glossary": {"PreInvocation": [{"type": "command", "command":
  "... glossary-hook --host agy", "timeout": 5}]}`.
- This repository's own files today hold groups/events written by `parrot/sdd/installer.py`
  (`parrot-sdd-permissions`, `parrot-sdd-experience`; codex `PreToolUse` / `PostToolUse`) — tests must prove
  they survive install and uninstall.

### Does NOT Exist
- ~~A glossary entry in `.codex/hooks.json` or `.agents/hooks.json`~~ — added here.
- ~~A shared hooks-file helper in the wiki installers~~ — write small local load/merge/save helpers in each
  installer (JSON with `indent=2`, trailing newline); do not import from `parrot/sdd/installer.py`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/codex/installer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/google/installer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_install_codex_agy.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/codex/installer.py#install_codex_integration",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/codex/installer.py#uninstall_codex_integration",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/google/installer.py#install_google_integration",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/google/installer.py#uninstall_google_integration",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/codex/assets.py#resolve_binary",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/google/assets.py#resolve_binary"
  ]
}
```

---

## Implementation Notes

- Command: portable → `wikitoolkit glossary-hook --host <host>`; otherwise
  `f"{assets.resolve_binary(root, 'wikitoolkit')} glossary-hook --host <host>"`.
- Identity: a handler is ours when its `command` contains the token `glossary-hook` and `--host <host>`; an
  existing handler of ours is upgraded in place (no duplicates).
- codex: append `{"hooks": [handler]}` to `hooks["UserPromptSubmit"]` (create keys as needed). The install status
  line ends with "(codex runs project hooks only in a trusted project)" so users know why it may not fire.
- agy: set `data["parrot-wiki-glossary"] = {"PreInvocation": [handler]}`; never touch other groups.
- Uninstall removes only our handler / group, drops emptied lists and the empty file's `hooks` key (codex), and
  deletes the file only when nothing else remains. A malformed file → raise `RuntimeError(f"{path}: …")`, like
  `_install_settings_hook`, rather than overwrite unknown content.

---

## Implementation Blueprint

### Steps (in order)
1. Add the codex helpers and calls — *why*: `.codex/hooks.json` is shared; merge by identity.
2. Add the agy group helpers and calls — *why*: exact flat shape or agy drops every hook.
3. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/codex/installer.py` (MODIFY)
```python
GLOSSARY_HOOKS_PATH = Path(".codex/hooks.json")


def _install_glossary_hook(root: Path, *, portable: bool = False) -> str:
    """Merge the UserPromptSubmit glossary entry into .codex/hooks.json; idempotent."""
    raise NotImplementedError  # FILL IN: Implementation Notes


def _uninstall_glossary_hook(root: Path) -> str | None:
    """Remove only our glossary handler; None when nothing was removed."""
    raise NotImplementedError  # FILL IN

# occurrences: 1 (verified: grep -c '    actions.append(_install_rules(root, portable=portable))' codex/installer.py)
# AFTER `    actions.append(_install_rules(root, portable=portable))` (verified: codex/installer.py:477)
    actions.append(_install_glossary_hook(root, portable=portable))

# occurrences: 1 (verified: grep -c '    if not actions:' codex/installer.py)
# BEFORE `    if not actions:` (verified: codex/installer.py:534) inside uninstall_codex_integration
    removed = _uninstall_glossary_hook(root)
    if removed:
        actions.append(removed)
```

### `packages/ai-parrot/src/parrot/knowledge/wiki/google/installer.py` (MODIFY)
```python
AGY_HOOKS_PATH = Path(".agents/hooks.json")
AGY_GLOSSARY_GROUP = "parrot-wiki-glossary"


def _install_glossary_hook(root: Path, *, portable: bool = False) -> str:
    """Upsert the named PreInvocation group in .agents/hooks.json; idempotent."""
    raise NotImplementedError  # FILL IN: Implementation Notes (flat list, exact shape)


def _uninstall_glossary_hook(root: Path) -> str | None:
    raise NotImplementedError  # FILL IN

# occurrences: 1 (verified: grep -c '    actions.extend(_install_mcp(root, mcp_path=mcp_config_path, portable=portable))' google/installer.py)
# AFTER that line (verified: google/installer.py:496)
    actions.append(_install_glossary_hook(root, portable=portable))

# occurrences: 1 (verified: grep -c '    if not actions:' google/installer.py)
# BEFORE `    if not actions:` (verified: google/installer.py:582) inside uninstall_google_integration
    removed = _uninstall_glossary_hook(root)
    if removed:
        actions.append(removed)
```

### FILL IN checklist
- [ ] codex install / uninstall helpers
- [ ] agy install / uninstall helpers
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] codex: one `UserPromptSubmit` handler running `… glossary-hook --host codex` after repeated installs;
      existing `PreToolUse` / `PostToolUse` entries are byte-identical after install and after uninstall.
- [ ] agy: group `parrot-wiki-glossary` with exactly `{"PreInvocation": [{"type": "command", "command": "…
      glossary-hook --host agy", "timeout": 5}]}`; other groups untouched by install and uninstall.
- [ ] Uninstall removes only our handler / group.
- [ ] A malformed hooks file raises `RuntimeError` and is not overwritten.
- [ ] Existing codex / google installer tests pass; `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_install_codex_agy.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_codex_installer_conventions.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_google_installer_conventions.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_install_codex_agy.py
import json

import pytest

from parrot.knowledge.wiki.codex import installer as codex_installer
from parrot.knowledge.wiki.glossary.hook import HOOK_SUBCOMMAND
from parrot.knowledge.wiki.google import installer as google_installer

CODEX_FOREIGN = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
    {"type": "command", "command": "sh scripts/sdd/codex_hook.sh", "timeout": 10}]}]}}
AGY_FOREIGN = {"parrot-sdd-permissions": {"PreToolUse": [{"matcher": "run_command", "hooks": [
    {"type": "command", "command": "sh ../scripts/sdd/agy_hook.sh", "timeout": 20}]}]}}


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def test_codex_hook_preserves_foreign(tmp_path):
    path = tmp_path / ".codex" / "hooks.json"
    _write(path, CODEX_FOREIGN)
    codex_installer._install_glossary_hook(tmp_path, portable=True)
    codex_installer._install_glossary_hook(tmp_path, portable=True)
    data = json.loads(path.read_text())
    assert data["hooks"]["PreToolUse"] == CODEX_FOREIGN["hooks"]["PreToolUse"]
    handlers = [h for e in data["hooks"]["UserPromptSubmit"] for h in e["hooks"]]
    assert [h["command"] for h in handlers] == ["wikitoolkit glossary-hook --host codex"]
    assert HOOK_SUBCOMMAND in handlers[0]["command"].split()  # the runtime TASK-5790 dispatches on
    assert codex_installer._uninstall_glossary_hook(tmp_path)
    assert json.loads(path.read_text()) == CODEX_FOREIGN


def test_agy_group_exact_shape(tmp_path):
    path = tmp_path / ".agents" / "hooks.json"
    _write(path, AGY_FOREIGN)
    google_installer._install_glossary_hook(tmp_path, portable=True)
    data = json.loads(path.read_text())
    assert data["parrot-wiki-glossary"] == {"PreInvocation": [
        {"type": "command", "command": "wikitoolkit glossary-hook --host agy", "timeout": 5}]}
    assert data["parrot-sdd-permissions"] == AGY_FOREIGN["parrot-sdd-permissions"]
    assert google_installer._uninstall_glossary_hook(tmp_path)
    assert json.loads(path.read_text()) == AGY_FOREIGN


def test_malformed_file_not_overwritten(tmp_path):
    path = tmp_path / ".codex" / "hooks.json"
    path.parent.mkdir(parents=True)
    path.write_text("{not json")
    with pytest.raises(RuntimeError):
        codex_installer._install_glossary_hook(tmp_path)
    assert path.read_text() == "{not json"
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5790 is `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract (re-run every `grep -c`); set this task `in-progress`; commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5795 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder sonnet (native)
**Date**: 2026-12-01
**Notes**: Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 435s · Tokens: 161004 total. No corrections to the delivery.

**Deviations from spec**: tests/knowledge/wiki/test_codex_integration.py action count 8→9 (outside the task file list, 2e33605060)
