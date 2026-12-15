# HOTFIX-worker-coder-fallback-gate-2: Launcher runs the coder preflight and exports its verdict to the worker

**Feature**: worker-coder-fallback-gate — sdd-worker falls back only after a verified parrot-sdd-coder failure
**Spec**: `sdd/briefs/worker-coder-fallback-gate.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: HOTFIX-worker-coder-fallback-gate-1
**Assigned-to**: unassigned

---

## Context

`_launch` prepares and starts the worker but never checks parrot-sdd-coder (brief, Root cause). This task runs the
task-1 preflight on the host before the session starts, prints the verdict, and hands it to the worker as
`PARROT_SDD_CODER_PREFLIGHT`, which the gate (task 3) and the step-0 prompt rule (host step) read.

## Scope

In `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`:

1. Add `def _coder_preflight(worktree: Path, env: dict[str, str]) -> str`: import `coder_preflight` **inside the
   function** (host-only; the tmux child runs under `python -S`), call
   `coder_preflight.run_coder_preflight(worktree, environ=env)`, set `env[coder_preflight.PREFLIGHT_ENV] =
   result.env_value()`, `env.setdefault("MCP_TIMEOUT", "90000")`, and return the stderr line:
   - reachable: `launch-worker: parrot-sdd-coder preflight: reachable (<n> tools, <elapsed>s)`
   - unreachable: `launch-worker: WARNING parrot-sdd-coder preflight: unreachable (<reason>); the worker will run the
     sequential fallback`
   An unexpected exception from the preflight must not crash the launch: catch `Exception`, set the env value to
   `unreachable:preflight_error:<ExceptionType>` and return a WARNING line naming it (the launch continues; the verdict
   is still explicit).
2. Call it in `_launch` right after the sandbox preflight block (after `_preflight_sandbox(worktree, effective_domains)` /
   the google branch, before `if not no_upstream:`), for both hosts, and `print(..., file=sys.stderr)` its line. It runs
   only when a new session is launched — never on the early attach-to-existing-tmux-session return.
3. `_tmux_environment`: also forward `MCP_TIMEOUT` (add it next to `PATH` / `VIRTUAL_ENV`). `PARROT_SDD_CODER_PREFLIGHT`
   is already forwarded by the `PARROT_SDD_` prefix rule — keep it that way.
4. Tests:
   - `packages/ai-parrot/tests/sdd/test_sdd_launch.py` and `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py`: add an
     autouse fixture that stubs `launcher._coder_preflight` (sets `env["PARROT_SDD_CODER_PREFLIGHT"] = "reachable"` and
     returns a line) so the existing tests never spawn an MCP server. Do not change any existing assertion.
   - `packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py` (new): stub
     `coder_preflight.run_coder_preflight` and assert the env value, the printed line, the `MCP_TIMEOUT` default (and that
     an operator value is kept), forwarding through `_tmux_environment`, the foreground `worker_env` reaching the
     stubbed `native_claude_sandbox.launch_worker`, the exception path, and that the attach path does not run it.

**NOT in scope**: `coder_preflight.py` itself (task 1), `native_claude_sandbox.py` (protected — do not edit it even if
its env handling looks relevant; report instead), hooks (task 3), prompts (host step).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `_coder_preflight`, call in `_launch`, `MCP_TIMEOUT` forwarding |
| `packages/ai-parrot/tests/sdd/test_sdd_launch.py` | MODIFY | Autouse stub of `_coder_preflight` |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | MODIFY | Autouse stub of `_coder_preflight` |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py` | CREATE | New launcher tests |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop import feature_launcher as launcher  # tests/sdd/test_sdd_launch.py:16
from parrot.sdd.scripts import coder_preflight  # created by HOTFIX-worker-coder-fallback-gate-1; import inside _coder_preflight only
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:941
def _launch(key: str, *, tmux: bool, detach: bool, sandbox: str | None, allowed_domains: Sequence[str],
            no_upstream: bool, claude_args: Sequence[str], base_env: Mapping[str, str] | None = None,
            gh_token: bool = True, host: Literal["claude", "google"] = "claude",
            extra_env: Mapping[str, str] | None = None) -> int:
    # env = dict(os.environ if base_env is None else base_env)  — the worker env built early in _launch
    # :1014-1018  if host == "google": google_worker_sandbox(...); _require_agy_hooks(worktree)
    #             else: _preflight_sandbox(worktree, effective_domains)
    # :1019       if not no_upstream: print(prepare_upstream(worktree), file=sys.stderr)
# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:885
def _tmux_environment(env: Mapping[str, str]) -> list[str]:  # :887 names = sorted(... startswith("PARROT_SDD_")); then ("PATH", "VIRTUAL_ENV")
# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:292
def _preflight_sandbox(worktree: Path, allowed_domains: Sequence[str]) -> None:
# packages/ai-parrot/tests/sdd/test_sdd_launch.py:20  _REAL_PREFLIGHT = launcher._preflight_sandbox (pattern to mirror)
```

### Does NOT Exist
- ~~`feature_launcher._coder_preflight`~~ — this task creates it.
- ~~`--no-coder-preflight`~~ — no opt-out flag; do not add one.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_sdd_launch.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_sdd_launch_env.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_launch",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_tmux_environment",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_preflight_sandbox"
  ]
}
```

## Implementation Notes

- The preflight costs one server start (several seconds); it runs once per launch, before `prepare_upstream`.
- Expansion uses `env` (the worker's environment), the same one Claude expands `.mcp.json` with.
- Keep `_launch`'s existing order and messages otherwise untouched.

## Acceptance Criteria

- [ ] A new launch prints exactly one preflight line on stderr and the worker env carries
      `PARROT_SDD_CODER_PREFLIGHT` (tmux `-e` assignment and foreground `worker_env`).
- [ ] `MCP_TIMEOUT=90000` is set when absent, kept when the operator set it, and forwarded to tmux.
- [ ] A preflight exception yields `unreachable:preflight_error:<Type>` and the launch continues.
- [ ] Attaching to an existing tmux session runs no preflight.
- [ ] Existing `test_sdd_launch.py` and `test_sdd_launch_env.py` tests pass unchanged apart from the autouse stub.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch_env.py -q`

## Test Specification

```python
# packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py
from parrot.flows.dev_loop import feature_launcher as launcher


def test_unreachable_env_and_warning(monkeypatch, tmp_path, capsys):
    # stub coder_preflight.run_coder_preflight -> PreflightResult(reachable=False, reason="timeout:90s")
    env: dict[str, str] = {}
    line = launcher._coder_preflight(tmp_path, env)
    assert env["PARROT_SDD_CODER_PREFLIGHT"] == "unreachable:timeout:90s"
    assert env["MCP_TIMEOUT"] == "90000" and "WARNING" in line


def test_tmux_forwards_mcp_timeout():
    assert "MCP_TIMEOUT=60000" in launcher._tmux_environment({"MCP_TIMEOUT": "60000", "PARROT_SDD_CODER_PREFLIGHT": "reachable"})
```

## Agent Instructions

When you pick up this task: verify the anchors, implement only the listed files, run the Validation Commands with
`PYTHONPATH=packages/ai-parrot/src`, commit, then close the task.

## Completion Note

Implemented by seat kimi-k3 (nova, us.moonshotai.kimi-k3): 2 attempts (attempt 1 salvaged, attempt 2 completed), 1 retry. _launch runs coder preflight, exports PARROT_SDD_CODER_PREFLIGHT and default MCP_TIMEOUT=90000 (tmux forwards MCP_TIMEOUT). Merge-tier validation green (161 passed). Review: no fixes needed.
