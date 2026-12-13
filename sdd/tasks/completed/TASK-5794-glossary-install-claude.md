# TASK-5794: Install the glossary prompt hook for Claude Code

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5790
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 12 (Claude Code). `parrot claude install` / `wikitoolkit claude install` already merge a
`PreToolUse` nudge hook into `.claude/settings.json`. This task adds a `UserPromptSubmit` entry that runs
`wikitoolkit glossary-hook --host claude` (TASK-5790), identified by its command so repeated installs never
duplicate it, and removed exactly on uninstall.

---

## Scope

- `claude_code/assets.py`: `GLOSSARY_HOOK_SUBCOMMAND`, `GLOSSARY_HOOK_EVENT`, `glossary_hook_command`.
- `claude_code/installer.py`: `_is_our_glossary_command`, `_install_prompt_hook`, `_uninstall_prompt_hook`;
  call them from `install_claude_integration` and `uninstall_claude_integration`.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_install_claude.py`.

**NOT in scope**: codex / agy (TASK-5795).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/assets.py` | MODIFY | Hook command helpers |
| `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py` | MODIFY | Install / uninstall the entry |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_install_claude.py` | CREATE | Tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.claude_code import assets                   # verified: installer.py uses `assets.` throughout
from parrot.knowledge.wiki.glossary.hook import HOOK_SUBCOMMAND        # TASK-5790 (test only)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/assets.py
HOOK_BIN_NAME = "wikitoolkit"                                          # line 35
HOOK_SUBCOMMAND = "claude-hook"                                        # line 36 (occurrences: 1)
def resolve_wikitoolkit_bin(root: Path) -> str                         # above line 131 — venv, then PATH, then bare
def hook_command(root: Path, *, portable: bool = False) -> str         # line 131 — portable → bare "wikitoolkit claude-hook"

# packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py
def _script_basename(command: str) -> str                              # line 93
def _is_our_command(command: Any) -> bool                              # line 218 — shlex tokens; subcommand + bin basename
def _load_settings(path: Path) -> Optional[dict[str, Any]]             # line 251
def _write_settings(path: Path, settings: dict[str, Any]) -> None      # line 275
def _install_settings_hook(root: Path, *, portable: bool = False) -> str   # line 281 — merge pattern to copy
def install_claude_integration(...)                                    # line 1223
    actions.append(_install_settings_hook(root, portable=portable))    # line 1295 (occurrences: 1)
def uninstall_claude_integration(root: Path) -> list[str]:             # line 1327
    actions.extend(_uninstall_ledger_hooks(root))                      # line 1454 (occurrences: 1)
    if not actions: actions.append("nothing to remove — integration not installed")
```

Claude Code hook facts (spec §6, verified live): `UserPromptSubmit` entries take **no matcher** —
`{"hooks": {"UserPromptSubmit": [{"hooks": [{"type": "command", "command": "...", "timeout": 5}]}]}}`.

### Does NOT Exist
- ~~A `UserPromptSubmit` entry written by any wiki installer~~ — added here.
- ~~`_is_our_command` recognising `glossary-hook`~~ — it checks `assets.HOOK_SUBCOMMAND` (`claude-hook`); add a
  sibling `_is_our_glossary_command` instead of widening it (widening would make the PreToolUse uninstall
  remove the glossary entry too).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/assets.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_install_claude.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/assets.py#hook_command",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/assets.py#resolve_wikitoolkit_bin",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py#_is_our_command",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py#_load_settings",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py#_write_settings",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py#install_claude_integration",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py#uninstall_claude_integration"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Add the asset helpers — *why*: one place builds the command, portable or absolute.
2. Add `_is_our_glossary_command`, `_install_prompt_hook`, `_uninstall_prompt_hook` — *why*: idempotent merge
   that never touches foreign entries.
3. Call them from install / uninstall.
4. Write the tests; run the existing portable-installer tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/assets.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'HOOK_SUBCOMMAND = "claude-hook"' assets.py)
# AFTER `HOOK_SUBCOMMAND = "claude-hook"` (verified: assets.py:36)
#: FEAT-917 prompt hook; equal to parrot.knowledge.wiki.glossary.hook.HOOK_SUBCOMMAND (asserted in tests).
GLOSSARY_HOOK_SUBCOMMAND = "glossary-hook"
GLOSSARY_HOOK_EVENT = "UserPromptSubmit"

# AFTER the `hook_command` function (verified: assets.py:131) add:
def glossary_hook_command(root: Path, host: str = "claude", *, portable: bool = False) -> str:
    """Command line of the glossary prompt hook for ``host``.

    Args:
        root: Project root used to resolve the ``wikitoolkit`` binary.
        host: Coding host passed as ``--host``.
        portable: Emit the bare ``wikitoolkit glossary-hook --host <host>`` instead of the resolved absolute path.
    """
    binary = HOOK_BIN_NAME if portable else resolve_wikitoolkit_bin(root)
    return f"{binary} {GLOSSARY_HOOK_SUBCOMMAND} --host {host}"
```

### `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py` (MODIFY)
```python
# New functions — place them right after `_install_settings_hook` (installer.py:281):
def _is_our_glossary_command(command: Any) -> bool:
    """Whether a hook command runs our ``wikitoolkit glossary-hook`` (any spelling)."""
    # FILL IN: same shlex/basename logic as _is_our_command, with assets.GLOSSARY_HOOK_SUBCOMMAND


def _install_prompt_hook(root: Path, *, portable: bool = False) -> str:
    """Merge the UserPromptSubmit glossary entry into .claude/settings.json; idempotent."""
    # FILL IN: copy _install_settings_hook's structure for hooks["UserPromptSubmit"] (no matcher); update the
    #   command of an existing entry of ours in place, else append {"hooks": [{"type": "command",
    #   "command": assets.glossary_hook_command(root, "claude", portable=portable), "timeout": 5}]};
    #   return a one-line status (".claude/settings.json — glossary prompt hook installed|updated")


def _uninstall_prompt_hook(root: Path) -> str | None:
    """Remove only our glossary handlers (drop emptied entries/lists); None when nothing was removed."""
    # FILL IN

# occurrences: 1 (verified: grep -c '    actions.append(_install_settings_hook(root, portable=portable))' installer.py)
# AFTER `    actions.append(_install_settings_hook(root, portable=portable))` (verified: installer.py:1295)
    actions.append(_install_prompt_hook(root, portable=portable))

# occurrences: 1 (verified: grep -c '    actions.extend(_uninstall_ledger_hooks(root))' installer.py)
# AFTER `    actions.extend(_uninstall_ledger_hooks(root))` (verified: installer.py:1454)
    removed = _uninstall_prompt_hook(root)
    if removed:
        actions.append(removed)
```

### FILL IN checklist
- [ ] `_is_our_glossary_command`, `_install_prompt_hook`, `_uninstall_prompt_hook`
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] After install, `.claude/settings.json` has exactly one `UserPromptSubmit` entry running
      `… glossary-hook --host claude`; a second install leaves exactly one (command upgraded in place).
- [ ] Foreign `UserPromptSubmit` and `PreToolUse` entries are untouched by install and uninstall.
- [ ] Uninstall removes only the glossary handler; the PreToolUse uninstall does not remove it.
- [ ] `--portable` writes the bare `wikitoolkit glossary-hook --host claude`.
- [ ] `assets.GLOSSARY_HOOK_SUBCOMMAND == parrot.knowledge.wiki.glossary.hook.HOOK_SUBCOMMAND`.
- [ ] Existing Claude installer tests pass; `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_install_claude.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_claude_installer_portable.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_install_claude.py
import json

from parrot.knowledge.wiki.claude_code import assets
from parrot.knowledge.wiki.claude_code.installer import _install_prompt_hook, _uninstall_prompt_hook
from parrot.knowledge.wiki.glossary.hook import HOOK_SUBCOMMAND


def _settings(root):
    return json.loads((root / ".claude" / "settings.json").read_text())


def test_subcommand_matches_runtime():
    assert assets.GLOSSARY_HOOK_SUBCOMMAND == HOOK_SUBCOMMAND


def test_claude_prompt_hook_install_idempotent(tmp_path):
    settings = tmp_path / ".claude" / "settings.json"
    settings.parent.mkdir()
    foreign = {"hooks": [{"type": "command", "command": "echo hi"}]}
    settings.write_text(json.dumps({"hooks": {"UserPromptSubmit": [foreign]}}))
    _install_prompt_hook(tmp_path, portable=True)
    _install_prompt_hook(tmp_path, portable=True)
    entries = _settings(tmp_path)["hooks"]["UserPromptSubmit"]
    assert foreign in entries and len(entries) == 2
    assert entries[-1]["hooks"][0]["command"] == "wikitoolkit glossary-hook --host claude"
    assert _uninstall_prompt_hook(tmp_path)
    assert _settings(tmp_path)["hooks"]["UserPromptSubmit"] == [foreign]
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5790 is `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract (re-run every `grep -c`); set this task `in-progress`; commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5794 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-luna
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 342s · Tokens: n/a. No corrections to the delivery.

**Deviations from spec**: tests/knowledge/wiki/test_claude_code.py action count 12→13 (outside the task file list, 2e33605060)
