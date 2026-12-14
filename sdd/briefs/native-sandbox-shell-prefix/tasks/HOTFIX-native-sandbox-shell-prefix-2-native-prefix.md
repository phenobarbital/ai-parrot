# HOTFIX-native-sandbox-shell-prefix-2: apply the task environment and RTK through the prefix in native mode

**Feature**: native-sandbox-shell-prefix — stop the native sandbox hook from rewriting Bash calls under auto mode
**Spec**: `sdd/briefs/native-sandbox-shell-prefix.brief.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: HOTFIX-native-sandbox-shell-prefix-1
**Assigned-to**: unassigned

---

## Context

With task 1 the rewrite is short but every coder call is still refused once. `CLAUDE_CODE_SHELL_PREFIX` runs below
auto-mode review and, since at least Claude Code 2.1.347, inside the native sandbox (brief, Research findings).

## Scope

1. `shell_prefix.py`
   - `_EVAL_PAYLOAD` also accepts a payload with no `< /dev/null` when ` && pwd -P >| ` follows it directly.
   - Extract `_eval_payload(arg)`, shared by `rtk_payload` and the new function.
   - `task_environment(arg: str, cwd: Path) -> dict[str, str]`: for a recognised payload,
     `native_command_environment(native_task_cwd(cwd, <command>))`; otherwise `{}`, with a stderr warning when the
     argument contains an `eval` word.
   - `main`: for a `run` decision (native mode), merge it into the child environment.
2. `native_claude_sandbox.py`
   - Copy `native_claude_sandbox.py` into the session runtime (`_PREFIX_RUNTIME_FILES`).
   - `prepare_shell_prefix`: collect hook commands from `sdd-worker.md` **and** `sdd-coder.md`; in `native` mode skip
     the MCP snapshot and record no MCP entries.
   - `launch_worker`: replace `_NATIVE_PREFIX_RTK_QUALIFIED` with `MIN_NATIVE_PREFIX_CLAUDE_VERSION = (2, 1, 347)`.
     Pass policy mode `native`. If the native prefix is unavailable, warn and launch without it; legacy still
     returns 1. Only legacy passes `--mcp-config … --strict-mcp-config`. A degraded launch never gets the prefix.
3. `worktree_environment.py`, `_wrap_bash`: with a valid `native` prefix policy, not degraded and no explicit
   `timeout`/`run_in_background`, return the guarded command unchanged.

**NOT in scope**: the dev-loop dispatcher (headless seats are not refused); removing the explicit-timeout backstop.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/shell_prefix.py` | MODIFY | both preamble shapes; `task_environment` |
| `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py` | MODIFY | native prefix launch; runtime copy; coder hooks |
| `packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py` | MODIFY | hook leaves ordinary commands unchanged under the native prefix |
| `packages/ai-parrot/tests/sdd/test_shell_prefix.py` | MODIFY | shapes, environment, warning |
| `packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py` | MODIFY | native launch, fallback, policy contents, real runtime copy |
| `packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py` | MODIFY | hook behaviour under a native policy |

## Codebase Contract (Anti-Hallucination)

### Existing Signatures to Use (origin/dev @ cf9eab6789)

- `shell_prefix.py:33` — `_EVAL_PAYLOAD`; `:158` — `def rtk_payload(arg: str) -> str`; `:194` — `def main(argv=None) -> NoReturn`
- `worktree_environment.py:837` — `def _shell_prefix_policy() -> Any | None`
- `worktree_environment.py` — `def _load_native_sandbox() -> Any` (package and script mode)
- `native_claude_sandbox.py:744` — `def native_task_cwd(session_cwd: Path, command: str) -> Path` (raises `ValueError`)
- `native_claude_sandbox.py:789` — `def native_command_environment(cwd, environ=None) -> dict[str, str]`
- `native_claude_sandbox.py:1162` — `def _agent_hook_commands(path: Path) -> list[str]` (a missing file yields `[]`)
- `native_claude_sandbox.py:1342` — `def prepare_shell_prefix(cwd, settings, mode, *, rtk, environ=None) -> dict[str, str]`
- `native_claude_sandbox.py:1541` — `uses_prefix = …` in `launch_worker`

### Does NOT Exist

- `task_environment`, `_eval_payload`, `MIN_NATIVE_PREFIX_CLAUDE_VERSION` — this task creates them
- a policy mode other than `legacy` / `native` (`load_policy` rejects `required` and `preferred`)

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/shell_prefix.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_shell_prefix.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/shell_prefix.py#rtk_payload",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/shell_prefix.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#prepare_shell_prefix",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#launch_worker",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#native_task_cwd",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#native_command_environment",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py#_wrap_bash",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py#_shell_prefix_policy"
  ]
}
```

## Acceptance Criteria

- [ ] Under a valid native policy the hook returns no `updatedInput` for an ordinary sub-worktree command; the scope
      guard still blocks an over-broad pytest.
- [ ] Through the real session runtime copy, `cd <sub-worktree> && …` sees the sub-worktree's `PYTHONPATH` for the
      plain, pipe, heredoc and stdin-redirect shapes.
- [ ] An unrecognised `eval` preamble runs unchanged and warns on stderr.
- [ ] An explicit `timeout` in a sub-worktree is still rewritten, with the task worktree's `PYTHONPATH`.
- [ ] A native launch on 2.1.347 sets the prefix and passes no `--mcp-config`; on 2.1.346 or with an unsafe state root
      it warns and launches without it. Legacy behaviour is unchanged.
- [ ] The policy lists the hook commands of `sdd-coder.md`.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_shell_prefix.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_sdd_launch.py -q`

## Test Specification

- `test_eval_payload_accepts_both_preamble_shapes`, `test_task_environment_*`
- `test_native_prefix_runtime_sets_task_pythonpath` (parametrized shapes, real session copy)
- `test_launch_worker_native_*` (prefix used, old CLI, unsafe state root, degraded)
- `test_native_prefix_policy_leaves_subworktree_command_unchanged` and its timeout/guard counterparts

## Agent Instructions

Read the brief first. Touch only the listed files. Work from a host session: these files are write-protected inside
the worker sandbox.

## Completion Note

Implemented from a host session (Opus 5.5). The native prefix sets the task worktree's environment and applies RTK;
the hook returns ordinary commands unchanged when the policy token is valid. `_eval_payload` reads both preamble
shapes, so heredoc and stdin-redirect commands also get their own worktree's imports. Validation: 488 passed, 1 skipped
(the opt-in live test) over the four suites plus `test_codex_review_exception.py`. Measured cost: ~65 ms per command.
`_shell_prefix_environment` was extracted from `launch_worker` to hold the version gate for both modes.
