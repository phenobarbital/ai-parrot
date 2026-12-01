# TASK-5790: Coding-host prompt hook runtime (`wikitoolkit glossary-hook --host …`)

**Feature**: FEAT-917 — Glossary of Terms Integrated into WikiToolkit
**Spec**: `sdd/specs/wiki-glossary-terms.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-5781, TASK-5782, TASK-5784
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 11 and §6 "Host hook facts" (all verified by live probes on 2026-12-01). When a user submits
a prompt to Claude Code, codex or agy, the host runs this hook; it matches the prompt against the
repository bank and returns the definitions as additional model context. It must be fast and silent:
light imports, always exit 0, no output when there is nothing to add.

---

## Scope

- Create `glossary/hook.py`: `HOSTS`, `HOOK_SUBCOMMAND`, `host_from_argv`, `extract_prompt`,
  `build_envelope`, `run_prompt_hook`.
- `entry.py`: dispatch `glossary-hook` to the hook runtime **before** importing the click CLI.
- `cli.py`: hidden `glossary-hook` command with `--host` (same behaviour through click).
- Regenerate `golden/cli_surface.json` for the new hidden command.
- Write `packages/ai-parrot/tests/knowledge/wiki/test_glossary_hook.py`.

**NOT in scope**: installing the hook in host settings (TASK-5794 / TASK-5795).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/hook.py` | CREATE | Hook runtime |
| `packages/ai-parrot/src/parrot/knowledge/wiki/entry.py` | MODIFY | Light dispatch of `glossary-hook` |
| `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` | MODIFY | Hidden click command |
| `packages/ai-parrot/tests/knowledge/wiki/golden/cli_surface.json` | MODIFY | Regenerated golden |
| `packages/ai-parrot/tests/knowledge/wiki/test_glossary_hook.py` | CREATE | Unit + process tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.glossary.bank import find_repo_plane_dir, load_bank      # TASK-5782 (stdlib only)
from parrot.knowledge.wiki.glossary.matcher import GlossaryMatcher                  # TASK-5781 (stdlib only)
from parrot.knowledge.wiki.glossary.render import render_glossary_block             # TASK-5784 (stdlib only)
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/entry.py
HOOK_ARGV = ["claude-hook"]                                   # line 18
def main() -> None:                                           # line 21
    if sys.argv[1:] == HOOK_ARGV:                             # line 23
        from parrot.knowledge.wiki.claude_code.hook import run_pre_tool_use_hook
        sys.exit(run_pre_tool_use_hook())
    from parrot.knowledge.wiki.cli import main as cli_main
    cli_main()
# The console script is parrot.launcher:main_wikitoolkit, which loads entry.main (launcher.py:391).

# packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/hook.py:250 — discipline to copy
def run_pre_tool_use_hook(stdin=None, stdout=None) -> int:    # json.load(stdin); dict check; json.dump; always 0

# packages/ai-parrot/src/parrot/knowledge/wiki/cli.py
@wiki.command(name="claude-hook", hidden=True)                # line 6757
def claude_hook() -> None: ...
    sys.exit(run_pre_tool_use_hook())                         # line 6768 (occurrences: 1)

# packages/ai-parrot/tests/knowledge/wiki/test_cli_surface.py — golden at golden/cli_surface.json;
#   regenerate with: UPDATE_GOLDEN=1 pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_surface.py
```

Host contract (spec §6 Host hook facts — verified live):
| host | event | prompt key | stdout envelope |
|---|---|---|---|
| `claude` | `UserPromptSubmit` | `prompt` | `{"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": block}}` |
| `codex` | `UserPromptSubmit` | `prompt` | same as claude |
| `agy` | `PreInvocation` | `lastUserInput` | `{"injectSteps": [{"systemMessage": {"systemMessage": block}}]}` |

agy fires `PreInvocation` before **every** model invocation; `invocationNum` is a string that is `"0"` exactly
on the first invocation of each user prompt (verified across two turns of one conversation). Inject only then.
codex reported the *parent* of the working directory as `cwd`; locate the plane by walking up, never assume.

### Does NOT Exist
- ~~`parrot.knowledge.wiki.glossary.hook`~~ — created here.
- ~~An agy `UserPromptSubmit` event~~ — the string exists in the binary but the event does not fire.
- ~~Importing `parrot.knowledge.wiki.project`, `click`, `pydantic` models or the store on this path~~ — forbidden.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/glossary/hook.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/entry.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/cli.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/golden/cli_surface.json", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_glossary_hook.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/entry.py#main",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/hook.py#run_pre_tool_use_hook",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/cli.py#claude_hook"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Create `hook.py` — *why*: one runtime for three hosts, stdlib + glossary stdlib modules only.
2. Add the light dispatch to `entry.py` — *why*: a hook on every prompt cannot pay the ~240 ms click import.
3. Add the hidden click command; regenerate the CLI golden — *why*: identical behaviour on the click path and
   the surface test pins every command.
4. Write the tests.

### `packages/ai-parrot/src/parrot/knowledge/wiki/glossary/hook.py` (CREATE)
```python
"""Prompt-time glossary injection for coding hosts (FEAT-917). Stdlib + glossary stdlib modules only."""
from __future__ import annotations

import json
import logging
import os
import sys
import time
from pathlib import Path
from typing import Any, Mapping, Optional, Sequence, TextIO

from parrot.knowledge.wiki.glossary.bank import find_repo_plane_dir, load_bank
from parrot.knowledge.wiki.glossary.matcher import GlossaryMatcher
from parrot.knowledge.wiki.glossary.render import render_glossary_block

logger = logging.getLogger(__name__)
HOSTS = ("claude", "codex", "agy")
HOOK_SUBCOMMAND = "glossary-hook"
TIME_BUDGET_SECONDS = 1.5
TOOL_HINT = "glossary_define"
_PROMPT_KEYS = {"claude": "prompt", "codex": "prompt", "agy": "lastUserInput"}


def host_from_argv(argv: Sequence[str]) -> Optional[str]:
    """Parse ``--host X`` / ``--host=X`` by hand; None for a missing or unknown host."""
    raise NotImplementedError  # FILL IN


def extract_prompt(host: str, payload: Mapping[str, Any]) -> Optional[str]:
    """The submitted prompt for ``host``, or None (agy: only when invocationNum is "0" / 0)."""
    raise NotImplementedError  # FILL IN: host contract table above


def build_envelope(host: str, block: str) -> dict[str, Any]:
    """The JSON object ``host`` expects on stdout to add ``block`` to the model context."""
    raise NotImplementedError  # FILL IN: host contract table above


def run_prompt_hook(host: Optional[str], stdin: Optional[TextIO] = None, stdout: Optional[TextIO] = None) -> int:
    """Entry point: read the payload, match, print the envelope or nothing. Always returns 0."""
    started = time.monotonic()
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    try:
        if host not in HOSTS:
            return 0
        payload = json.load(stdin)
        if not isinstance(payload, dict):
            return 0
        prompt = extract_prompt(host, payload)
        if not prompt:
            return 0
        plane_dir = find_repo_plane_dir(Path(payload.get("cwd") or os.getcwd()))
        bank = load_bank(plane_dir) if plane_dir is not None else None
        if not bank:
            return 0
        matches = GlossaryMatcher(bank).match(prompt)
        block = render_glossary_block(matches, bank, tool_hint=TOOL_HINT)
        if not block or time.monotonic() - started > TIME_BUDGET_SECONDS:
            return 0
        json.dump(build_envelope(host, block), stdout)
        stdout.write("\n")
    except Exception:  # noqa: BLE001 — a hook must never break the session
        return 0
    return 0
```
**Why this shape**: mirrors `run_pre_tool_use_hook`; every failure path is silent and exits 0.

### `packages/ai-parrot/src/parrot/knowledge/wiki/entry.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'HOOK_ARGV = \["claude-hook"\]' entry.py)
# AFTER `HOOK_ARGV = ["claude-hook"]` (verified: entry.py:18)
#: Equal to ``glossary.hook.HOOK_SUBCOMMAND`` (asserted in tests); a literal keeps this module import-free.
GLOSSARY_HOOK_SUBCOMMAND = "glossary-hook"

# occurrences: 1 (verified: grep -c '    if sys.argv\[1:\] == HOOK_ARGV:' entry.py)
# BEFORE `    if sys.argv[1:] == HOOK_ARGV:` (verified: entry.py:23)
    if sys.argv[1:2] == [GLOSSARY_HOOK_SUBCOMMAND]:
        from parrot.knowledge.wiki.glossary.hook import host_from_argv, run_prompt_hook

        sys.exit(run_prompt_hook(host_from_argv(sys.argv[2:])))
```
Update the module docstring to mention the second fast path.

### `packages/ai-parrot/src/parrot/knowledge/wiki/cli.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    sys.exit(run_pre_tool_use_hook())' cli.py)
# AFTER the claude_hook function, i.e. below `    sys.exit(run_pre_tool_use_hook())` (verified: cli.py:6768)


@wiki.command(name="glossary-hook", hidden=True)
@click.option("--host", type=click.Choice(["claude", "codex", "agy"]), required=True, help="Coding host.")
def glossary_hook(host: str) -> None:
    """Coding-host prompt hook runtime: inject glossary definitions (reads stdin JSON). Always exits 0."""
    from parrot.knowledge.wiki.glossary.hook import run_prompt_hook

    sys.exit(run_prompt_hook(host))
```
Then: `UPDATE_GOLDEN=1 pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_surface.py` and confirm the
golden diff adds only `"wiki glossary-hook"`.

### FILL IN checklist
- [ ] `host_from_argv`, `extract_prompt`, `build_envelope`
- [ ] golden regenerated; diff = one added entry
- [ ] tests below implemented

---

## Acceptance Criteria

- [ ] claude / codex payloads with a known term produce their envelope with a `<glossary>` block naming
      `glossary_define`; agy produces `injectSteps` only when `invocationNum == "0"`.
- [ ] No bank, no prompt, no match, an unknown host or invalid JSON → no output, exit code 0.
- [ ] The plane is found from a subdirectory `cwd` and from a linked worktree.
- [ ] `wikitoolkit glossary-hook --host claude` through `entry.main` never imports `parrot.knowledge.wiki.cli`
      or `click`; `entry.GLOSSARY_HOOK_SUBCOMMAND == hook.HOOK_SUBCOMMAND`.
- [ ] `test_cli_surface.py` and `test_hook_startup.py` pass.
- [ ] `ruff check` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_glossary_hook.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_surface.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_hook_startup.py -q`

---

## Test Specification

```python
# packages/ai-parrot/tests/knowledge/wiki/test_glossary_hook.py
import io
import json
import subprocess
import sys

import pytest

from parrot.knowledge.wiki import entry
from parrot.knowledge.wiki.glossary import hook
from parrot.knowledge.wiki.glossary.bank import write_bank


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    plane = tmp_path / ".parrot" / "glossary"
    plane.mkdir(parents=True)
    write_bank(plane, {"schema_version": 1, "version": "1", "entries": [
        {"term_id": "term:fast-lane", "name": "Fast Lane", "definition": "The quick SDD path.",
         "aliases": ["fast lane"], "case_sensitive": False, "status": "active", "replaced_by": None,
         "related": [], "layer": "repo"}]})
    (tmp_path / "sub").mkdir()
    return tmp_path


def _run(host, payload):
    out = io.StringIO()
    assert hook.run_prompt_hook(host, io.StringIO(json.dumps(payload)), out) == 0
    return out.getvalue()


def test_hook_envelopes(repo):
    cwd = str(repo / "sub")
    claude = json.loads(_run("claude", {"prompt": "use the fast lane", "cwd": cwd}))
    assert "Fast Lane" in claude["hookSpecificOutput"]["additionalContext"]
    assert json.loads(_run("codex", {"prompt": "use the fast lane", "cwd": cwd}))["hookSpecificOutput"]
    agy = json.loads(_run("agy", {"lastUserInput": "use the fast lane", "invocationNum": "0", "cwd": cwd}))
    assert "Fast Lane" in agy["injectSteps"][0]["systemMessage"]["systemMessage"]
    assert _run("agy", {"lastUserInput": "use the fast lane", "invocationNum": "1", "cwd": cwd}) == ""


def test_hook_silent_paths(repo, tmp_path_factory):
    assert _run("claude", {"prompt": "nothing relevant", "cwd": str(repo)}) == ""
    assert _run("claude", {"prompt": "fast lane", "cwd": str(tmp_path_factory.mktemp("empty"))}) == ""
    assert _run("nope", {"prompt": "fast lane", "cwd": str(repo)}) == ""
    out = io.StringIO()
    assert hook.run_prompt_hook("claude", io.StringIO("not json"), out) == 0 and out.getvalue() == ""


def test_hook_entry_fast_path():
    assert entry.GLOSSARY_HOOK_SUBCOMMAND == hook.HOOK_SUBCOMMAND
    code = (
        "import sys, io\n"
        "sys.argv = ['wikitoolkit', 'glossary-hook', '--host', 'claude']\n"
        "sys.stdin = io.StringIO('{}')\n"
        "from parrot.knowledge.wiki.entry import main\n"
        "try:\n    main()\nexcept SystemExit:\n    pass\n"
        "print('parrot.knowledge.wiki.cli' in sys.modules, 'click' in sys.modules)\n"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip().splitlines()[-1] == "False False"
```

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug wiki-glossary-terms --feature-id FEAT-917`).
2. Confirm TASK-5781, TASK-5782 and TASK-5784 are `done` in `sdd/tasks/index/wiki-glossary-terms.json`.
3. Verify the Codebase Contract; set this task `in-progress`; commit only the index.
4. Implement from the blueprint; complete every `# FILL IN:`.
5. Run the Validation Commands (`PYTHONPATH=packages/ai-parrot/src`) and `ruff check`.
6. Commit only the listed files; close with `parrot sdd task close TASK-5790 wiki-glossary-terms verified`.
7. Fill in the Completion Note and commit the staged SDD state.

---

## Completion Note

**Completed by**: sdd-worker (orchestrator), coder gpt-5.6-luna
**Date**: 2026-12-01
**Notes**: Seat: gpt-5.6-luna · Backend: codex · Model: gpt-5.6-luna · Attempts: 1 · Duration: 464s · Tokens: n/a. Merge-tier run: 54 passed. No corrections.

**Deviations from spec**: none
