# TASK-6693: Frozen project root and validated engine mark for the coder fallback gate

**Feature**: FEAT-1064 — Harden the sdd-worker coder fallback gate (Bash writes, command matcher, mark forgery)
**Spec**: `sdd/specs/scripts-coder-fallback-gate-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:2f5250bd0ac7`

---

## Context

This task implements spec §3 **M1**.

`coder_fallback_gate.py` is the PreToolUse gate (`gate` mode) and PostToolUse mark (`mark` mode) of launched
`sdd-worker` sessions. Both modes derive the worktree root from the payload `cwd` through
`git rev-parse --show-toplevel`. The session can write `sdd/` and change directory, so a nested repository under
`sdd/` moves that root. The gate lifts for any mark file whose `state` is `engine` or `engine_fallback`, so a
hand-written `{"state": "engine"}` lifts it too (issue:2f5250bd0ac7 (c)).

This task pins the root to the launcher's frozen `PARROT_SDD_SANDBOX_ROOTS` (fallbacks: `CLAUDE_PROJECT_DIR`, then
today's derivation). It reads the mark without following symlinks and lifts the gate only for a mark that names this
session and an engine tool. TASK-6694 (spec M2) then replaces the Bash branch with the fail-closed allowlist, which
also stops Bash from writing the mark.

**Sandbox note.** `coder_fallback_gate.py` is a native-sandbox control file: the worker session itself cannot write
it in the feature worktree. Coder seats can, because they work in pool sub-worktrees. If this task falls to the worker
session (self-implementation, `lint apply`), stop and hand it to the host. Do not lift the sandbox.

---

## Scope

- Add `import stat` (stdlib) and the module constants `ROOTS_ENV`, `_PROJECT_DIR_ENV`, `_MARK_STATES`.
- Add `project_root(payload, environ) -> Path` with the spec M1 resolution order.
- Replace `_read_mark` with a no-follow, non-blocking, regular-file-only read. It returns `None` when the mark's
  directory path is not symlink-free.
- Add `_valid_mark(mark, session_id) -> bool`.
- `record_mark(payload, *, environ=None)`: use `project_root`, take `preflight` from `environ`, keep an existing
  mark only when it is valid, and refuse to write through a symlinked mark directory.
- `_evaluate(payload, environ)`: use `project_root` and `_valid_mark`. `gate_decision` passes `environ`, and
  `main()` passes `os.environ` to `record_mark`.
- Update the module docstring.
- Tests: an autouse fixture that clears `PARROT_SDD_SANDBOX_ROOTS` and `CLAUDE_PROJECT_DIR`, plus the M1 tests in
  spec §4.

**NOT in scope**:
- The Bash branch of `_evaluate`, `_segments`, `_is_fallback_command`, `FALLBACK_COMMANDS`, `FALLBACK_SCRIPTS`
  (TASK-6694 replaces them). Leave them exactly as they are.
- The Edit-tool decision logic beyond the root it uses (edits outside the root stay allowed; `sdd/` stays allowed).
- `engine_outcome`, `mark_path`, `worktree_root`, `REASON`, `_deny`, `_fail_closed`: unchanged.
- `.claude/agents/`, `native_claude_sandbox.py`, `installer.py`, `cli.py`: untouched.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py` | MODIFY | docstring; `import stat`; `ROOTS_ENV`/`_PROJECT_DIR_ENV`/`_MARK_STATES`; new `project_root` and `_valid_mark`; no-follow `_read_mark`; `record_mark`/`_evaluate`/`gate_decision`/`main` use them |
| `packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py` | MODIFY | `import os`; autouse env-clearing fixture; M1 tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

Line numbers are from origin/dev `273ec330c9` (coder_fallback_gate.py 272 lines, sha256 `ddfc3328fbb3…`;
test_coder_fallback_gate.py 145 lines, sha256 `6664af04f5e7…`).

### Verified Imports

```python
# packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py (lines 8-24, all present today)
from __future__ import annotations
import argparse, json, logging, os, re, shlex, subprocess, sys, tempfile  # one import per line in the file (10-18)
from collections.abc import Mapping, Sequence  # line 19
from datetime import datetime, timezone  # line 20
from pathlib import Path  # line 21
from typing import Any  # line 22
from parrot.sdd.scripts.coder_preflight import PREFLIGHT_ENV  # line 24 ("PARROT_SDD_CODER_PREFLIGHT")
import stat  # NEW (stdlib) — S_ISREG for the no-follow mark read; not imported today (grep -c 'import stat' = 0)

# packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py (lines 3-12)
from __future__ import annotations
import io, json, subprocess  # lines 5-7
from pathlib import Path  # line 8
import pytest  # line 10
from parrot.sdd.scripts import coder_fallback_gate as gate  # line 12
import os  # NEW in the test file (os.pathsep, os.symlink)
from parrot.sdd.scripts import native_claude_sandbox  # NEW in the test file; already imported the same way by
                                                      # tests/flows/dev_loop/test_worker_prompt_orchestrator.py:15
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py
MARK_DIR = Path(".sdd-coder") / "fallback-gate"  # line 28
ENGINE_TOOLS = ("mcp__parrot-sdd-coder__coder_begin_execution", "mcp__parrot-sdd-coder__coder_plan")  # lines 29-32
_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")  # line 41
def worktree_root(cwd: str | Path) -> Path:  # line 51 — git top-level (5 s timeout), else cwd
def mark_path(root: Path, session_id: str) -> Path:  # line 69 — root / MARK_DIR / f"{session_id}.json"; ValueError for a bad id
def engine_outcome(tool_name: str, tool_response: Any) -> tuple[str, str] | None:  # line 96
def _read_mark(path: Path) -> dict[str, Any] | None:  # line 115 (replaced by this task)
def record_mark(payload: dict[str, Any]) -> Path | None:  # line 123
    #   root = worktree_root(payload.get("cwd") or os.getcwd())          line 129
    #   existing-mark shortcut for state == "engine"                       lines 131-134
    #   "session_id": payload["session_id"],                               line 137
    #   "preflight": os.environ.get(PREFLIGHT_ENV, ""),                    line 141
    #   path.parent.mkdir(...) + mkstemp + os.replace                      lines 144-155
def _evaluate(payload: dict[str, Any]) -> dict[str, Any]:  # line 205
    #   root = worktree_root(cwd)                                          line 208
    #   mark = _read_mark(mark_path(root, session_id))                     line 209
    #   if mark is not None and mark.get("state") in ("engine", "engine_fallback"):   line 210
    #   real_root = Path(os.path.realpath(root))                           line 221
    #   if tool == "Bash": ... _is_fallback_command(command)               lines 228-231 (TASK-6694 owns these)
def gate_decision(payload: dict[str, Any], *, environ: Mapping[str, str]) -> dict[str, Any]:  # line 235
    #   return _evaluate(payload)                                          line 240
def main(argv: Sequence[str] | None = None) -> None:  # line 245
    #   record_mark(payload)                                               line 255

# packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py (read only)
ROOTS_ENV = "PARROT_SDD_SANDBOX_ROOTS"  # line 45 — "root, common git dir, primary checkout — frozen at launch"
#   launch_worker(): env.update(native_root_env(cwd)) before the legacy/native mode branch (every launched worker)

# packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py
ACTIVE = {"PARROT_SDD_CODER_PREFLIGHT": "reachable"}  # line 14
BEGIN = "mcp__parrot-sdd-coder__coder_begin_execution"  # line 15
def git_worktree(tmp_path: Path) -> Path:  # line 20 (fixture; git init, returns tmp_path.resolve())
def _text(obj: dict) -> list[dict]:  # line 25
def _edit(root: Path, rel: str, session: str = "s1", tool: str = "Edit") -> dict:  # line 29
def _bash(root: Path, command: str, session: str = "s1") -> dict:  # line 33
def _denied(out: dict) -> bool:  # line 37
def test_inactive_never_denies(git_worktree: Path) -> None:  # line 41 (first test)
def test_main_mark_never_raises(monkeypatch, capsys) -> None:  # line 142 (last test)
```

### Does NOT Exist

- ~~`project_root`, `_valid_mark`, `ROOTS_ENV`, `_PROJECT_DIR_ENV`, `_MARK_STATES`~~ in `coder_fallback_gate` —
  created by this task.
- ~~An `environ` parameter on `record_mark` or `_evaluate`~~ — added by this task.
- ~~`native_claude_sandbox._frozen_roots` as a public helper~~ — it is private and reads `os.environ` directly; do
  NOT import it (or anything) from `native_claude_sandbox` in the gate module.
- ~~A `CLAUDE_PROJECT_DIR` constant anywhere in `parrot.sdd`~~ — only a shell hook asset mentions it.
- ~~A mark field beyond `schema`, `session_id`, `state`, `reason`, `tool`, `preflight`, `recorded_at`~~ — do not add one.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py#_read_mark",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py#record_mark",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py#_evaluate",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py#gate_decision",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py#main"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- The hook runs on every worker tool call: keep it light. No import of `native_claude_sandbox` (it pulls in the
  whole sandbox planner). A test pins `ROOTS_ENV` to `native_claude_sandbox.ROOTS_ENV` instead.
- Use the frozen root regardless of the payload `cwd`. The worker's pool sub-worktrees never reach this hook before
  the engine answers, and once it has answered, the mark under the frozen root lifts the gate for every later call.
- `project_root` returns a canonical path (`os.path.realpath`), so `_evaluate` can drop its own
  `Path(os.path.realpath(root))` and use `root` directly.
- Open the mark with `os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK`: `O_NOFOLLOW` refuses a symlinked file, and
  `O_NONBLOCK` keeps a FIFO planted at the mark path from hanging the hook (no effect on a regular file).
- A symlinked directory on the mark path (`.sdd-coder` or `fallback-gate` pointing into `sdd/`) would let a file
  written under `sdd/` count as the mark. `_read_mark` returns `None` when `os.path.realpath(path.parent)` differs from
  `str(path.parent)` (the root is canonical, so any difference is a symlink). `record_mark` raises `ValueError` in
  that case instead of writing through it. `main()` already turns that into "mark skipped" on stderr.
- Keep `record_mark`'s atomic write (`mkstemp` + `os.replace`) and the "never downgrade engine_fallback to engine"
  rule. Only the existing-mark shortcut now also requires `_valid_mark`.
- Tests run inside worker sessions, where `PARROT_SDD_SANDBOX_ROOTS` and `CLAUDE_PROJECT_DIR` are set. Without the
  autouse fixture, the existing `record_mark` tests would write `.sdd-coder/` into the real worktree.
- 120 columns, Google docstrings, type hints, `logger` only (no `print`).

### References in Codebase

- `native_claude_sandbox.py:283-297` `_frozen_roots` — the same "three non-empty `os.pathsep` parts" parse; its
  docstring explains why a cwd-derived root can be steered.
- `coder_fallback_gate.py:144-155` — the atomic write to keep.

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block below to its declared
> path nearly verbatim, then complete every `# FILL IN:` marker. Blocks were derived
> from the spec's Interface Skeletons and re-verified against the Codebase Contract
> above when this task was written. This is NOT the full implementation:
> business-logic branches, edge cases and test bodies are `FILL IN` stubs by design.
> Never change a signature, class name, or file path the blueprint fixes.

### Steps (in order)

1. Add the test fixture and the M1 tests first, and run them on the unpatched module. *Why*: the frozen-root,
   forged-mark and symlink tests must fail today, which proves they cover the hazard.
2. Edits 1–3 (docstring, import, constants). *Why*: everything below references them.
3. Edit 4 (`project_root`), then Edit 5 (`_read_mark` + `_valid_mark`). *Why*: `record_mark` and `_evaluate` call both.
4. Edits 6–9 (`record_mark`, `_evaluate`, `gate_decision`, `main`). *Why*: switches both hook modes to the same root
   and the same validity rule; doing it in one pass keeps the gate and the mark consistent.
5. Run the Validation Commands; every pre-existing test must pass unchanged.

### `packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py` (MODIFY)

**Edit 1 — replace the module docstring (lines 1-6).**

```python
# occurrences: 1 (verified: grep -cF '"""Coder fallback gate: PreToolUse gate and PostToolUse engine mark' coder_fallback_gate.py)
# REPLACE lines 1-6
"""Coder fallback gate: PreToolUse gate and PostToolUse engine mark for ``sdd-worker`` sessions.

While the launcher verified ``parrot-sdd-coder`` reachable (``PARROT_SDD_CODER_PREFLIGHT=reachable``), the sequential
fallback (editing code, closing tasks) is refused until the engine has answered in this session. The PostToolUse
``mark`` mode records the engine outcome; the PreToolUse ``gate`` mode consults it.

Both modes use the worktree root the launcher froze in ``PARROT_SDD_SANDBOX_ROOTS`` (FEAT-1064), so changing directory
or nesting a repository under ``sdd/`` cannot move it. The gate lifts only for a mark that names this session and an
engine tool, read without following symlinks.
"""
```

**Edit 2 — add the stat import.**

```python
# occurrences: 1 (verified: grep -cF 'import shlex' coder_fallback_gate.py)
# AFTER — insert below the line "import shlex" (verified: coder_fallback_gate.py:15)
import stat
```

**Edit 3 — constants.**

```python
# occurrences: 1 (verified: grep -cF '_SESSION_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")' coder_fallback_gate.py)
# AFTER — insert below the _SESSION_RE line (verified: coder_fallback_gate.py:41)
#: The launcher's frozen policy roots (root, common git dir, primary checkout), joined with os.pathsep. Mirrors
#: native_claude_sandbox.ROOTS_ENV; not imported, so the hook stays light (FEAT-1064).
ROOTS_ENV = "PARROT_SDD_SANDBOX_ROOTS"
_PROJECT_DIR_ENV = "CLAUDE_PROJECT_DIR"
_MARK_STATES = ("engine", "engine_fallback")
```

**Edit 4 — project_root before mark_path.**

```python
# occurrences: 1 (verified: grep -cF 'def mark_path(root: Path, session_id: str) -> Path:' coder_fallback_gate.py)
# BEFORE — insert above the "def mark_path(" line (verified: coder_fallback_gate.py:69)
def project_root(payload: Mapping[str, Any], environ: Mapping[str, str]) -> Path:
    """Return the canonical worktree root the gate and the mark use.

    Order (FEAT-1064): the first part of the launcher's frozen ``PARROT_SDD_SANDBOX_ROOTS`` (exactly three non-empty
    ``os.pathsep`` parts, used whatever the payload ``cwd``), then ``CLAUDE_PROJECT_DIR`` when it names a directory,
    then the git top-level of the payload ``cwd``. The session can write ``sdd/`` and change directory, so a root
    derived from ``cwd`` alone can be steered.

    Args:
        payload: The hook payload; ``cwd`` is read only by the last fallback.
        environ: The hook process environment.

    Returns:
        The root as an absolute, symlink-free path.
    """
    raw = environ.get(ROOTS_ENV, "")
    parts = raw.split(os.pathsep) if raw else []
    if len(parts) == 3 and all(parts):
        return Path(os.path.realpath(parts[0]))
    project_dir = environ.get(_PROJECT_DIR_ENV, "")
    if project_dir and Path(project_dir).is_dir():
        return Path(os.path.realpath(project_dir))
    return Path(os.path.realpath(worktree_root(payload.get("cwd") or os.getcwd())))


```

**Why**: the three-part check is the same one `_frozen_roots` applies; a malformed value falls through instead of
trusting a partial string.

**Edit 5 — replace _read_mark (lines 115-120) and add _valid_mark.**

```python
# occurrences: 1 (verified: grep -cF 'def _read_mark(path: Path) -> dict[str, Any] | None:' coder_fallback_gate.py)
# REPLACE the whole function starting at the "def _read_mark(" line (verified: :115)
def _read_mark(path: Path) -> dict[str, Any] | None:
    """Read a mark without following symlinks; ``None`` for a symlink, a non-regular file or unreadable content.

    Also ``None`` when a directory on the mark's path is a symlink (``path.parent`` is not symlink-free): a file
    written under ``sdd/`` must never count as the mark (FEAT-1064).
    """
    if os.path.realpath(path.parent) != str(path.parent):
        return None
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "r", encoding="utf-8") as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                return None
            data = json.loads(fh.read())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _valid_mark(mark: Mapping[str, Any], session_id: str) -> bool:
    """Whether ``mark`` is one record_mark wrote for ``session_id`` (FEAT-1064).

    Args:
        mark: The parsed mark file.
        session_id: The session the hook is serving.

    Returns:
        True only for schema 1, this session, an engine state and an engine tool.
    """
    return (
        mark.get("schema") == 1
        and mark.get("session_id") == session_id
        and mark.get("state") in _MARK_STATES
        and mark.get("tool") in ENGINE_TOOLS
    )
```

**Why**: the parent check runs before `os.open` so a symlinked directory is refused even when the final component is
a regular file. `path.parent` is built from the canonical root, so equality is exact.

**Edit 6 — record_mark (lines 123-156): signature, root, existing-mark rule, preflight, symlink refusal.**

```python
# occurrences: 1 (verified: grep -cF 'def record_mark(payload: dict[str, Any]) -> Path | None:' coder_fallback_gate.py)
# REPLACE lines 123-143 (signature through the end of the record = {...} dict); keep lines 144-156 as they are
def record_mark(payload: dict[str, Any], *, environ: Mapping[str, str] | None = None) -> Path | None:
    """PostToolUse: persist the engine outcome for this session atomically; ``None`` when nothing to record.

    Args:
        payload: The PostToolUse hook payload.
        environ: The hook environment (root resolution and the recorded preflight); ``None`` means ``os.environ``.

    Returns:
        The mark path, or ``None`` when the tool result is not an engine outcome.

    Raises:
        ValueError: The session id is unsafe, or a directory on the mark path is a symlink.
    """
    env = os.environ if environ is None else environ
    outcome = engine_outcome(str(payload.get("tool_name") or ""), payload.get("tool_response"))
    if outcome is None:
        return None
    state, reason = outcome
    root = project_root(payload, env)
    session_id = str(payload.get("session_id") or "")
    path = mark_path(root, session_id)
    # FILL IN: refuse a symlinked mark directory — bounded by Key Constraints ("record_mark raises ValueError ...
    #   instead of writing through it"). Check only the directories that already exist (root / ".sdd-coder", then
    #   root / MARK_DIR): each must not be a symlink (Path.is_symlink()). Do it before mkdir.
    if state == "engine":
        existing = _read_mark(path)
        if existing is not None and _valid_mark(existing, session_id):
            return path
    record = {
        "schema": 1,
        "session_id": session_id,
        "state": state,
        "reason": reason,
        "tool": payload.get("tool_name"),
        "preflight": env.get(PREFLIGHT_ENV, ""),
        "recorded_at": datetime.now(timezone.utc).isoformat(),
    }
```

**Why**: the existing-mark shortcut used to trust any `state`; a forged mark would then never be replaced by the
real one. Keep lines 144-156 (mkdir, mkstemp, replace, cleanup, `return path`) unchanged.

**Edit 7 — _evaluate head (lines 205-211) and the root line in the Edit branch (line 221).**

```python
# occurrences: 1 (verified: grep -cF 'def _evaluate(payload: dict[str, Any]) -> dict[str, Any]:' coder_fallback_gate.py)
# REPLACE lines 205-211
def _evaluate(payload: dict[str, Any], environ: Mapping[str, str]) -> dict[str, Any]:
    session_id = str(payload.get("session_id") or "")
    cwd = payload.get("cwd") or os.getcwd()
    root = project_root(payload, environ)
    mark = _read_mark(mark_path(root, session_id))
    if mark is not None and _valid_mark(mark, session_id):
        return {}
```

```python
# occurrences: 1 (verified: grep -cF '        real_root = Path(os.path.realpath(root))' coder_fallback_gate.py)
# REPLACE that line (verified: :221) — project_root is already canonical
        real_root = root
```

**Edit 8 — gate_decision passes environ.**

```python
# occurrences: 1 (verified: grep -cF '        return _evaluate(payload)' coder_fallback_gate.py)
# REPLACE that line (verified: :240)
        return _evaluate(payload, environ)
```

**Edit 9 — main() mark mode passes os.environ.**

```python
# occurrences: 1 (verified: grep -cF '                record_mark(payload)' coder_fallback_gate.py)
# REPLACE that line (verified: :255)
                record_mark(payload, environ=os.environ)
```

### `packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py` (MODIFY)

**Edit 1 — imports.**

```python
# occurrences: 1 (verified: grep -cF 'import json' test_coder_fallback_gate.py)
# AFTER — insert below the line "import json" (verified: test_coder_fallback_gate.py:6)
import os
```

```python
# occurrences: 1 (verified: grep -cF 'from parrot.sdd.scripts import coder_fallback_gate as gate' test_coder_fallback_gate.py)
# AFTER — insert below that import (verified: :12)
from parrot.sdd.scripts import native_claude_sandbox
```

**Edit 2 — autouse fixture and helpers, before the git_worktree fixture.**

```python
# occurrences: 1 (verified: grep -cF 'def git_worktree(tmp_path: Path) -> Path:' test_coder_fallback_gate.py)
# BEFORE — insert above the @pytest.fixture line that decorates "def git_worktree(" (:19-20)
@pytest.fixture(autouse=True)
def _no_launcher_roots(monkeypatch: pytest.MonkeyPatch) -> None:
    """Worker sessions export both variables; without this, record_mark would write into the real worktree."""
    monkeypatch.delenv(gate.ROOTS_ENV, raising=False)
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)


def _frozen(root: Path) -> dict[str, str]:
    """ACTIVE plus the launcher's frozen roots naming root."""
    return {**ACTIVE, gate.ROOTS_ENV: os.pathsep.join((str(root), str(root / ".git"), str(root)))}


def _mark(session: str = "s1", tool: str = BEGIN, state: str = "engine") -> dict:
    """A mark as record_mark writes it."""
    return {
        "schema": 1,
        "session_id": session,
        "state": state,
        "reason": "",
        "tool": tool,
        "preflight": "reachable",
        "recorded_at": "2026-12-20T00:00:00+00:00",
    }


```

**Edit 3 — append the M1 tests at the end of the file (after test_main_mark_never_raises).**

```python
# occurrences: 1 (verified: grep -cF 'def test_main_mark_never_raises(' test_coder_fallback_gate.py)
# AFTER — append at the end of the file (below test_main_mark_never_raises, verified: :142-145)
def test_roots_env_matches_native_sandbox() -> None:
    assert gate.ROOTS_ENV == native_claude_sandbox.ROOTS_ENV


def test_frozen_root_wins_over_cwd(git_worktree: Path) -> None:
    nested = git_worktree / "sdd" / "nested"
    nested.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(nested)], check=True)
    target = str(git_worktree / "packages" / "x.py")
    payload = {"session_id": "s1", "cwd": str(nested), "tool_name": "Edit", "tool_input": {"file_path": target}}
    # FILL IN: assert gate.gate_decision(payload, environ=ACTIVE) == {} (the hazard: cwd-derived root moved) AND
    #   _denied(gate.gate_decision(payload, environ=_frozen(git_worktree))) — bounded by spec section 4.
    # FILL IN: record_mark with cwd=nested, environ=_frozen(git_worktree), BEGIN ok response → the returned path is
    #   gate.mark_path(git_worktree, "s1"); the same Edit is then allowed under _frozen(git_worktree).


def test_claude_project_dir_fallback(git_worktree: Path) -> None:
    # FILL IN: with environ {**ACTIVE, "CLAUDE_PROJECT_DIR": str(git_worktree)} gate.project_root(payload with
    #   cwd=<nested repo>, env) == git_worktree; a ROOTS_ENV value with two parts, or with an empty part
    #   (os.pathsep.join(("", "a", "b"))), falls through to CLAUDE_PROJECT_DIR — bounded by spec M1 resolution order.
    ...


def test_forged_mark_is_ignored(git_worktree: Path) -> None:
    # FILL IN: write {"state": "engine"} to gate.mark_path(git_worktree, "s1") (mkdir parents) → an Edit to
    #   packages/x.py is still denied under ACTIVE; then write _mark(session="s2") to the s1 path → still denied;
    #   then _mark(tool="Bash") → still denied — bounded by _valid_mark's four conditions.
    ...


def test_symlinked_mark_is_ignored(git_worktree: Path, tmp_path_factory: pytest.TempPathFactory) -> None:
    # FILL IN: (a) a valid _mark() written outside the worktree and os.symlink'ed to gate.mark_path(git_worktree, "s1")
    #   → denied; (b) a fresh worktree whose root / ".sdd-coder" / "fallback-gate" is a symlink to root / "sdd" / "m"
    #   holding a valid s1.json → denied, and gate.record_mark(..., environ={}) raises ValueError there —
    #   bounded by Key Constraints (symlinked file and symlinked directory).
    ...


def test_record_mark_replaces_a_forged_mark(git_worktree: Path) -> None:
    # FILL IN: forged {"state": "engine"} at the s1 path; record_mark(BEGIN ok, environ={}) → the file now satisfies
    #   gate._valid_mark(..., "s1") and the Edit is allowed — bounded by spec section 4 "invalid mark overwritten".
    ...
```

**Why**: `_frozen` builds the variable exactly as `native_root_env` does (three `os.pathsep` parts). The fixture is
autouse because the existing `record_mark` tests call it without `environ`, which defaults to `os.environ`.

### FILL IN checklist

- [ ] `record_mark` symlinked-directory refusal (checks existing `.sdd-coder` and `MARK_DIR` only, before `mkdir`).
- [ ] `test_frozen_root_wins_over_cwd` — both halves (hazard reproduced without the env, closed with it).
- [ ] `test_claude_project_dir_fallback` — fallback plus both malformed values.
- [ ] `test_forged_mark_is_ignored` — three forged variants.
- [ ] `test_symlinked_mark_is_ignored` — symlinked file and symlinked directory, plus the `record_mark` refusal.
- [ ] `test_record_mark_replaces_a_forged_mark`.
- [ ] Step 1 confirmed: the frozen-root, forged and symlink tests fail before the module edits.

---

## Acceptance Criteria

- [ ] `project_root` returns the first part of a three-part `PARROT_SDD_SANDBOX_ROOTS`, else `CLAUDE_PROJECT_DIR` (an
      existing directory), else the payload cwd's git top-level, always canonical.
- [ ] Gate and mark both use `project_root`; a nested repository under `sdd/` no longer turns a worktree edit into an
      "outside the root" edit when the frozen roots are set.
- [ ] A hand-written mark, a mark naming another session or a non-engine tool, a symlinked mark file and a mark under
      a symlinked directory never lift the gate.
- [ ] `record_mark` replaces an invalid existing mark, keeps a valid one for a repeated `engine` outcome, still lets
      `engine_fallback` replace `engine`, and refuses to write through a symlinked mark directory.
- [ ] Every pre-existing test in `test_coder_fallback_gate.py` passes unchanged.
- [ ] No import from `native_claude_sandbox` in the gate module; `ROOTS_ENV` equals `native_claude_sandbox.ROOTS_ENV`.
- [ ] The Bash branch, `_segments`, `_is_fallback_command` and `FALLBACK_*` are untouched (TASK-6694 owns them).
- [ ] `ruff check` on both files reports no finding that is not already present on origin/dev.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py -q`

---

## Test Specification

Unit tests on `gate.gate_decision`, `gate.record_mark` and `gate.project_root` with the `git_worktree` fixture and
explicit `environ` mappings. No subprocess other than `git init`.

| Test | Arrange | Assert |
|---|---|---|
| `test_roots_env_matches_native_sandbox` | — | constants equal |
| `test_frozen_root_wins_over_cwd` | nested `git init` under `sdd/`, payload cwd inside it | allowed without the env (hazard), denied with `_frozen(root)`; mark lands under the frozen root and lifts the gate |
| `test_claude_project_dir_fallback` | no roots env, `CLAUDE_PROJECT_DIR` = worktree | root = worktree; two-part and empty-part roots values fall through |
| `test_forged_mark_is_ignored` | `{"state": "engine"}`; wrong session; wrong tool | Edit still denied in all three |
| `test_symlinked_mark_is_ignored` | symlinked file; symlinked `fallback-gate` dir into `sdd/` | denied; `record_mark` raises `ValueError` for the directory case |
| `test_record_mark_replaces_a_forged_mark` | forged mark, then a real BEGIN ok | file valid, Edit allowed |

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-coder-fallback-gate-tech-debt --feature-id FEAT-1064`)
2. **Read the spec** at the path listed above for full context (§3 M1, §4, §5)
3. **Check dependencies** — none. TASK-6694 depends on this task (it calls `project_root` and edits the same files).
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every function in "Existing Signatures" still has the listed lines
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/scripts-coder-fallback-gate-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands from the worktree root with
   `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6693 scripts-coder-fallback-gate-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6693
- Feature: scripts-coder-fallback-gate-tech-debt
- Implementation SHA: f00d6f5e26178f6ea92dd4e9a658dd57bc28b351
- Closed at (UTC): 2026-12-20T02:08:17+00:00
- Fix commits: f00d6f5e26178f6ea92dd4e9a658dd57bc28b351

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: glm · Backend: nova · Model: zai.glm-4.7-flash · Attempts: 1 · Duration: 124s · Tokens: 1268011 in / 12641 out. Review fix: two forged-mark test cases never reached the validator (feedback coder-feedback:c83c9d76b32cc9386eb10d86). Reuse: extends the existing gate module; no new module or dependency. |
