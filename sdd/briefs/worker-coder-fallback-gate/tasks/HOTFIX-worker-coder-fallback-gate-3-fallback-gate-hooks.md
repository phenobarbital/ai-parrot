# HOTFIX-worker-coder-fallback-gate-3: coder fallback gate (PreToolUse) and engine mark (PostToolUse) hooks + installer baking

**Feature**: worker-coder-fallback-gate — sdd-worker falls back only after a verified parrot-sdd-coder failure
**Spec**: `sdd/briefs/worker-coder-fallback-gate.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: L (4-8h)
**Depends-on**: HOTFIX-worker-coder-fallback-gate-1
**Assigned-to**: unassigned

---

## Context

A preflight verdict alone does not stop a model that decides to fall back anyway. This task adds the enforcement:
while the launcher verified parrot-sdd-coder reachable (`PARROT_SDD_CODER_PREFLIGHT=reachable`), the fallback path is
refused until the engine has answered in this session. It is a NEW hook module because `worktree_environment.py` (the
existing guard) is write-protected from workers (brief, Decision 5). The host step registers both hooks in the
sdd-worker frontmatter with the exact lines this task defines.

## Scope

Create `packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py` (stdlib + `coder_preflight` constants only):

1. Constants: `MARK_DIR = Path(".sdd-coder") / "fallback-gate"`,
   `ENGINE_TOOLS = ("mcp__parrot-sdd-coder__coder_begin_execution", "mcp__parrot-sdd-coder__coder_plan")`,
   `FALLBACK_ERROR_CODES = frozenset({"roster_empty"})`, `EDIT_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")`,
   and the fallback-only Bash commands it refuses: `parrot sdd task close`, `parrot sdd lint apply`, `close_task.sh`
   (match on tokenized words, so `PYTHONPATH=… parrot sdd task close …`, `cd x && parrot sdd task close …` and
   `bash scripts/sdd/close_task.sh …` all match; quoted text inside `echo '…'` does not).
2. `def worktree_root(cwd: str | Path) -> Path` — `git -C <cwd> rev-parse --show-toplevel` (5 s timeout); falls back to
   `Path(cwd)`.
3. `def mark_path(root: Path, session_id: str) -> Path` — `root / MARK_DIR / f"{session_id}.json"`; `ValueError` unless
   `session_id` matches `^[A-Za-z0-9_-]{1,128}$`.
4. `def engine_outcome(tool_name: str, tool_response: Any) -> tuple[str, str] | None` — parse the MCP result (accept a
   list of content items, a dict with `content`, or a JSON string; use the first `type == "text"` item) into the
   `{"status", "data", "error"}` envelope. Returns:
   - `("engine_fallback", data["fallback_reason"] or "fallback_required")` for an ok `coder_begin_execution` with
     `data.fallback_required` true;
   - `("engine", "")` for any other ok `coder_begin_execution` / `coder_plan`;
   - `("engine_fallback", code)` for a `coder_plan` error whose `error.code` is in `FALLBACK_ERROR_CODES`;
   - `None` otherwise (other errors, unparseable results, other tools).
5. `def record_mark(payload: dict[str, Any]) -> Path | None` (PostToolUse) — when `engine_outcome` returns a state, write
   `{"schema": 1, "session_id", "state", "reason", "tool", "preflight": os.environ.get(PREFLIGHT_ENV, ""),
   "recorded_at": <UTC ISO-8601>}` atomically (temp file + `os.replace`), creating the directory. An `engine` mark is
   never downgraded by a later call's `None`; an `engine_fallback` mark may replace an `engine` one.
6. `def gate_decision(payload: dict[str, Any], *, environ: Mapping[str, str]) -> dict[str, Any]` (PreToolUse):
   - Inactive (`environ.get(PREFLIGHT_ENV) != "reachable"`) → `{}`.
   - A mark for `payload["session_id"]` in the worktree root with state `engine` or `engine_fallback` → `{}`.
   - `Write`/`Edit`/`MultiEdit` (`tool_input.file_path`) or `NotebookEdit` (`tool_input.notebook_path`) whose resolved
     target (relative paths resolved against `payload["cwd"]`) is inside the worktree root and not under `<root>/sdd/` →
     deny. Targets outside the worktree (scratchpad, /tmp) → `{}`.
   - `Bash` whose command runs one of the fallback-only commands → deny.
   - Anything else → `{}`.
   - Any exception while the gate is active → deny with reason
     `coder fallback gate could not verify the engine state (<ExceptionType>: <msg>)` (fail-closed).
   Deny payload: `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
   "permissionDecisionReason": <REASON>}}` with
   REASON = "parrot-sdd-coder was verified reachable when this worker was launched (PARROT_SDD_CODER_PREFLIGHT=reachable)
   and no coder_begin_execution has succeeded in this session yet, so the sequential fallback is not allowed. MCP
   servers connect asynchronously: wait for the mcp__parrot-sdd-coder__ tools (one `sleep 15` Bash call, then check
   again, at most 2 minutes), then call coder_begin_execution. If they never arrive, STOP and report."
7. `def main(argv: Sequence[str] | None = None) -> None` — argparse positional `mode` in `{"gate", "mark"}` and a required
   `--hook` flag; read the JSON payload from stdin. `gate`: write `json.dumps(gate_decision(...))` + newline; a stdin or
   JSON error while active → the fail-closed deny. `mark`: record, write `{}`; never raise (log to stderr). Always exit 0.
8. Mount in `packages/ai-parrot/src/parrot/sdd/cli.py` under `VERBS["hooks"]`:
   `"coder-gate": ("coder_fallback_gate", ("gate",), "Serve the PreToolUse parrot-sdd-coder fallback gate (--hook).")` and
   `"coder-mark": ("coder_fallback_gate", ("mark",), "Record the parrot-sdd-coder engine outcome for the fallback gate (PostToolUse --hook).")`.
9. Installer baking in `packages/ai-parrot/src/parrot/sdd/installer.py`: add
   `CODER_GATE_HOOK_LINE = "parrot sdd hooks coder-gate --hook || true"`, `_CODER_GATE_SUFFIX = " sdd hooks coder-gate --hook || true"`,
   `CODER_MARK_HOOK_LINE = "parrot sdd hooks coder-mark --hook || true"`, `_CODER_MARK_SUFFIX = " sdd hooks coder-mark --hook || true"`,
   and `def coder_gate_hook_commands(guard: str) -> tuple[str, str]` (bare guard → the two bare lines; baked guard →
   `guard.removesuffix(_GUARD_HOOK_SUFFIX)` + each suffix, as `dangerous_hook_command` does). Extend `_rendered_payload`
   so that, when it bakes the guard line, it also replaces the two bare coder lines (YAML single-quote escaped the same
   way). A payload without the coder lines renders exactly as today.
10. Tests: `packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py` and `packages/ai-parrot/tests/sdd/test_installer_coder_gate.py`
    (synthetic asset payload via a monkeypatched `_assets_root`; do not depend on the real sdd-worker asset, which the
    host step changes later).

**NOT in scope**: `.claude/agents/sdd-worker.md` and every other agent file or `_assets` copy (host step — never edit
them), `worktree_environment.py` and `native_claude_sandbox.py` (protected), the launcher (task 2).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py` | CREATE | Gate + mark hook module |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | Mount `hooks coder-gate` / `hooks coder-mark` |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | Coder hook lines + baking in `_rendered_payload` |
| `packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py` | CREATE | Gate/mark unit tests |
| `packages/ai-parrot/tests/sdd/test_installer_coder_gate.py` | CREATE | Installer baking tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.sdd.scripts.coder_preflight import PREFLIGHT_ENV  # created by HOTFIX-worker-coder-fallback-gate-1
from parrot.sdd import installer  # packages/ai-parrot/src/parrot/sdd/installer.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/dangerous_actions.py:470 — stdin payload → one JSON line on stdout, always exit 0
def main(argv: Sequence[str] | None = None) -> None:
# packages/ai-parrot/src/parrot/sdd/scripts/dangerous_actions.py:426-429 — deny shape:
#   {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": ...}}
# packages/ai-parrot/src/parrot/sdd/installer.py:135-136
#   GUARD_HOOK_LINE = "parrot sdd worktree guard --hook || exit 2"; _GUARD_HOOK_SUFFIX = " sdd worktree guard --hook || exit 2"
# packages/ai-parrot/src/parrot/sdd/installer.py:352
def guard_hook_command(*, portable: bool | None) -> tuple[str, Literal["bare", "baked"]]:
# packages/ai-parrot/src/parrot/sdd/installer.py:376 — derived-line pattern to mirror
def dangerous_hook_command(*, portable: bool | None) -> tuple[str, Literal["bare", "baked"]]:
# packages/ai-parrot/src/parrot/sdd/installer.py:1081
def _rendered_payload(entry: dict[str, Any], hook: str) -> bytes:  # reads _assets_root() / entry["source"]
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:264  ExecutionPool.require_fallback(reason) -> view.fallback_required / fallback_reason
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:707  CoderFailure("roster_empty", ...)
# .gitignore:429  .sdd-coder/
```

### Does NOT Exist
- ~~`parrot.sdd.scripts.coder_fallback_gate`~~, ~~`hooks coder-gate` / `hooks coder-mark` verbs~~,
  ~~`installer.CODER_GATE_HOOK_LINE`~~, ~~`installer.coder_gate_hook_commands`~~ — this task creates them.
- ~~an MCP connection-status field in hook payloads~~ — there is none; the mark is the only engine signal.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/sdd/cli.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/installer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/sdd/test_installer_coder_gate.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/dangerous_actions.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#guard_hook_command",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#dangerous_hook_command",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#_rendered_payload"
  ]
}
```

## Implementation Notes

- The hooks inherit the worker session's environment, so `PARROT_SDD_CODER_PREFLIGHT` set by the launcher is visible
  to both modes; `session_id` comes from the hook payload (same value for every hook of one session).
- Tokenize Bash with `shlex.shlex(posix=True, punctuation_chars=True)` and split segments on `; && || | &` and parens;
  drop leading `NAME=value` words; a `ValueError` from shlex while active → fail-closed deny.
- `|| true` in the frontmatter line is deliberate (brief, Decision 6); the module itself must never rely on a non-zero
  exit to deny.
- Google-style docstrings, type hints, 120 columns; logging via `logging.getLogger(__name__)`.

## Acceptance Criteria

- [ ] Inactive gate (env unset or `unreachable:…`) never denies anything.
- [ ] Active gate, no mark: `Edit` on `<wt>/packages/x.py` → deny; on `<wt>/sdd/tasks/index/x.json` → allow; on a path
      outside the worktree → allow; `Bash` `parrot sdd task close TASK-1 slug verified`, `PYTHONPATH=a parrot sdd lint apply …`,
      `cd w && bash scripts/sdd/close_task.sh …` → deny; `git status`, `echo 'parrot sdd task close'` → allow.
- [ ] Active gate with an `engine` or `engine_fallback` mark for the same `session_id` → allow; a mark for another
      session id → still deny.
- [ ] `engine_outcome`: ok begin → `engine`; ok begin with `fallback_required` → `engine_fallback` + reason; plan error
      `roster_empty` → `engine_fallback`; other errors / garbage → `None`.
- [ ] Active gate + malformed stdin → deny JSON on stdout, exit 0.
- [ ] `parrot sdd hooks coder-gate --hook` and `coder-mark --hook` run through the CLI; `test_sdd_cli.py` green.
- [ ] Installer: baked render replaces the two coder lines with the baked forms; bare render and coder-free payloads are
      byte-identical to today.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_installer_coder_gate.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_cli.py -q`

## Test Specification

```python
# packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py
from parrot.sdd.scripts import coder_fallback_gate as gate

ACTIVE = {"PARROT_SDD_CODER_PREFLIGHT": "reachable"}


def test_edit_outside_sdd_denied_without_mark(git_worktree):  # fixture: tmp git repo
    payload = {"session_id": "s1", "cwd": str(git_worktree), "tool_name": "Edit",
               "tool_input": {"file_path": str(git_worktree / "packages" / "x.py")}}
    out = gate.gate_decision(payload, environ=ACTIVE)
    assert out["hookSpecificOutput"]["permissionDecision"] == "deny"


def test_engine_mark_unlocks(git_worktree):
    ok = [{"type": "text", "text": '{"status": "ok", "operation": "coder_begin_execution", "data": {"fallback_required": false}}'}]
    gate.record_mark({"session_id": "s1", "cwd": str(git_worktree),
                      "tool_name": "mcp__parrot-sdd-coder__coder_begin_execution", "tool_response": ok})
    payload = {"session_id": "s1", "cwd": str(git_worktree), "tool_name": "Edit",
               "tool_input": {"file_path": str(git_worktree / "packages" / "x.py")}}
    assert gate.gate_decision(payload, environ=ACTIVE) == {}
```

## Agent Instructions

When you pick up this task: verify the anchors, implement only the listed files, run the Validation Commands with
`PYTHONPATH=packages/ai-parrot/src`, commit, then close the task. Never edit any `.claude/` file or `_assets` copy.

## Completion Note

Implemented by native sonnet seat (attempt c6c0fa90..., 1 attempt). The seat could not commit (.git read-only); coder_merge committed. Added coder_fallback_gate.py, hooks coder-gate/coder-mark in cli.py, installer baking, 2 test modules. Merge-tier validation green; only baseline red: test_sdd_cli_mounts_every_helper (codex_review, pre-existing). Seat also reported a pre-existing failure test_installer_dangerous_guard::test_existing_blocker_makes_it_skip_with_note (fails on parent too). Host step (HOTFIX-4: agent definition, asset sync, _control_files, prompt pins) is NOT done.
