# TASK-5839: Documentation — claude-native-sandbox worker environment variables

**Feature**: FEAT-929 - Worker environment variables for SDD launch
**Spec**: `sdd/specs/env-vars-sdd-worker-launch.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5836, TASK-5837, TASK-5838
**Assigned-to**: unassigned


## Context

Implement spec section 10 / AC14. This is the single required documentation task. Follow `sdd/templates/techwiki-page.md` while preserving existing sandbox content. The skill's documentation dependency rule places this task after all documented interfaces; it supersedes the spec's suggestion that M3 can run concurrently.

### Approved operator clarification (2026-12-01)

The operator accepted **strict tmux isolation**, including forwarded variables already in the inherited environment and derived notification payloads. The operator also accepted **name-only invalid-input errors**: `--env BAD-NAME=secret` reports `BAD-NAME`, never `secret`. These explicit instructions supersede the contradictory raw-input diagnostic and unchanged-tmux-environment prose in spec section 2/section 4. Apply this correction in implementation, tests and docs. Do not silently restore the contradicted behavior.


## Scope

- Add `[--env NAME[=VALUE]]...` to the Interactive worker command.
- Add a Worker environment variables subsection covering syntax, reserved names, names-only output, private handoff, strict tmux isolation and reattach behavior.
- Document API references and the legacy/native/seat caveats without overstating guarantees.
- Reconcile existing supported-path and notification prose where it implies forwarded variables are still carried through tmux.

**NOT in scope**: production-code changes, new wiki pages, persistent env settings, generated reference files or unrelated sandbox documentation.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` | MODIFY | Document worker env syntax, isolation and operational caveats |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | MODIFY | Run the required spec-scoped wiki check through the registered pytest runner |

## Codebase Contract

Verified at `36b953de26`; dependency-created interfaces must be checked against their completed implementation.

### Verified Imports

The Markdown references `parrot.flows.dev_loop.feature_launcher` and `parrot.sdd.launch_cli` from spec docs.api_modules. The validation wrapper uses standard-library imports already verified in `packages/ai-parrot/tests/migrations/test_documentation.py:3–4` (plus standard-library json):

```python
import json
from pathlib import Path
import subprocess
```

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:645`: existing `launch`; TASK-5837 adds optional `extra_env`.
- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:927`: existing `main(argv: Sequence[str] | None = None) -> int`; TASK-5837 adds private `--env-file` handling.
- `packages/ai-parrot/src/parrot/sdd/launch_cli.py:42`: existing `worker`; TASK-5838 adds `--env`.
- Existing IDs: `sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch`, `sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#main`, `sym:packages/ai-parrot/src/parrot/sdd/launch_cli.py#worker`.
- TASK-5836 creates `is_reserved_env_name`, `parse_env_assignments`, `write_env_handoff` and `read_env_handoff`; do not claim these existed before this feature.
- `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md:78` starts `| Interactive worker |`, count **1**.
- `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md:86` contains `### Hook backends (`PARROT_SDD_SANDBOX_BACKEND`)`, count **1**.
- Notification description at lines 68–72 lists PATH/HOME/DISPLAY/WAYLAND_DISPLAY/DBUS_SESSION_BUS_ADDRESS/XDG_RUNTIME_DIR.
- `sdd/templates/techwiki-page.md` supplies title/summary, Purpose, Public API, Configuration & Parameters, Usage Examples, Gotchas and Related structure. Adapt these as subsections of the existing page instead of replacing its content.

### Does NOT Exist

- No persistent worker-env config; mention it only as future work if needed.
- No public worker `--env-file`, and no `--env` option on launch brief/fix.
- No guaranteed environment propagation into every coder seat and no retroactive erasure of already-held tmux global values.
- `test_worker_environment_techwiki` does not exist. Append it to the shared test file after TASK-5838; the existing migration documentation test supplies the subprocess wrapper pattern.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "wiki/sdd-tooling/dev_loop/claude-native-sandbox.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_sdd_launch_env.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/launch_cli.py#worker"
  ]
}
```

## Implementation Notes

The parent spec's original transport explanation is outdated by the approved clarification. Document the implemented filtered transport, including inherited-name removal and derived notification filtering. Preserve existing behavior without overrides. Never show real credentials, values from the operator environment or a value-printing command in captured evidence.

Use the API ref syntax from the template. Add a frontmatter summary if required by the techwiki checker; retain the existing title. This is the only wiki page target.

The current task graph recognizes pytest but not the techwiki CLI as a runner. Follow the existing `tests/migrations/test_documentation.py` pattern: a scoped pytest wrapper invokes the required CLI. The CLI's `--json` flag is verified in `parrot/sdd/scripts/techwiki_check.py:32`; warnings still exit 0, so assert JSON `status == "ok"` as well. This keeps the required check executable by the task runner without changing its registry or weakening validation.

## Implementation Blueprint

### Steps (in order)

1. Read the completed helper/launcher/CLI changes — because documentation must describe actual APIs.
2. Update the command row and add the subsection — because operators need syntax and transport guarantees together.
3. Reconcile adjacent notification wording and run the spec-scoped checker — because old blanket environment claims would contradict strict isolation.

### `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` (MODIFY)

```markdown
<!-- MODIFY the row beginning "| Interactive worker |", line 78; occurrences: 1.
Add [--env NAME[=VALUE]]... before [-- claude args], preserving the rest.
Qualify its environment description: forwarded names use the private handoff,
not tmux -e. Existing no-env behavior remains unchanged. -->

<!-- BEFORE "### Hook backends (`PARROT_SDD_SANDBOX_BACKEND`)", line 86;
occurrences: 1. Insert the subsection below. -->

### Worker environment variables (`--env`)

#### Purpose and configuration

Use repeatable `--env NAME=VALUE` to set a variable for one worker.
Use `--env NAME` to forward a variable already exported by the launching shell.
Bare names read the snapshot captured before importing parrot; values loaded later
from a project .env are unavailable. An unset bare name exits 2.
Empty values and values containing equals signs are accepted; the last assignment wins.
Invalid input exits 2 with a name-only diagnostic, never the supplied value.

#### Usage examples

    parrot sdd launch worker FEAT-ID --tmux --detach --env SCRATCH_DSN --env SITE_ROOT=/srv/project

Export SCRATCH_DSN through your normal secret-management mechanism first.
Bare forwarding avoids putting its value in shell history. Explicit NAME=VALUE
still appears in the original parrot invocation; the private handoff protects the
subsequent tmux transport, not shell history or the original command line.

#### Reserved names

The PARROT_SDD_ prefix and these names are reserved:
PYTHONPATH, PYTHONHOME, PYTHONSTARTUP, PYTHONUSERBASE, PYTHONSAFEPATH,
CLAUDE_CODE_SHELL_PREFIX, UV_NO_SYNC, PYTHONDONTWRITEBYTECODE,
XDG_CACHE_HOME, UV_CACHE_DIR, TIKTOKEN_CACHE_DIR, TMUX and TMUX_PANE.
They control launcher policy, worktree imports, interpreter startup or session state.
Use --sandbox for PARROT_SDD_SANDBOX_MODE. PATH, VIRTUAL_ENV, GH_TOKEN,
SITE_ROOT and SCRATCH_DSN remain allowed.

#### Transport and reach

The launcher reports sorted names only. Foreground workers receive a merged copy;
the host environment is not changed by --env. For tmux, a private 0600 env.json
inside a new 0700 directory carries values to the child, which validates and
deletes it before starting Claude or AGY. Forwarded names are excluded from all
launcher-created tmux client environments, -e assignments and derived notification
metadata, even when already exported by the operator. Values are not installed
in the new session environment. Existing unrelated server state is not scrubbed.
Reattaching with --env warns and ignores the new overrides; relaunch to change them.

Worker Bash commands, hooks and stdio MCP servers inherit the worker environment.
Coder-seat propagation depends on the server/dispatcher chain; it is not guaranteed.

#### Public API

- [Assignment parser](ref:parrot.flows.dev_loop.feature_launcher.parse_env_assignments)
- [Handoff writer](ref:parrot.flows.dev_loop.feature_launcher.write_env_handoff)
- [Handoff reader](ref:parrot.flows.dev_loop.feature_launcher.read_env_handoff)
- [Worker launcher](ref:parrot.flows.dev_loop.feature_launcher.launch)

#### Gotchas

Legacy Bubblewrap has a private /tmp. Paths outside native writable roots remain
read-only; --env grants no filesystem permissions. A bad SITE_ROOT fails inside
the worker, not during option parsing. An early child crash may leave an owned
handoff until best-effort cleanup or runtime-directory expiry; fallback temporary
directories may persist longer. Forwarded desktop values are omitted from
notification metadata, which can reduce notification availability.
<!-- FILL IN: verify precise cleanup/transport wording against completed APIs;
bounded by AC5–AC12 and the approved strict-isolation clarification. -->
```

**Why**: This follows the template's purpose/API/configuration/examples/gotchas shape without discarding existing sections. Correct the existing notification paragraph to say that forwarded names are omitted from the captured desktop values. Retain the page's related links; do not create new reference output manually.

### `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` (MODIFY)

Append after the complete function `def test_cli_env_help_and_passthrough(` from TASK-5838.
Expected occurrences after dependency completion: **1**; absent at planning time.
Verify that count and refresh the anchor before editing. Reuse the existing
json/Path/subprocess imports introduced by earlier tasks; do not duplicate them.

```python
def test_worker_environment_techwiki() -> None:
    """Require the declared wiki page to pass the real documentation check."""
    root = Path(__file__).resolve().parents[4]
    result = subprocess.run(
        [
            "parrot", "sdd", "techwiki", "check",
            "--spec", "sdd/specs/env-vars-sdd-worker-launch.spec.md",
            "--root", ".", "--json",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    decision = json.loads(result.stdout)
    assert decision["status"] == "ok", decision
```

**Why**: This runs the required checker through an existing registered runner. It checks the current checkout rather than a synthetic documentation fixture.

### FILL IN checklist

- [ ] Match the completed syntax, diagnostics, handoff cleanup and isolation behavior.
- [ ] Qualify the supported-path row and desktop-notification paragraph.
- [ ] Confirm reserved list, allowed PATH/VIRTUAL_ENV/GH_TOKEN and all caveats.
- [ ] Check API references and spec-scoped techwiki validation.

## Acceptance Criteria

- [ ] AC14: required page documents both forms, precedence, reserved names and the sandbox hint.
- [ ] Explains names-only output, private handoff, inherited-value isolation, both hosts and ignored reattach overrides.
- [ ] Explains explicit-value shell history/original argv exposure without falsely claiming full secret confidentiality.
- [ ] Includes legacy private-/tmp, native write-root, SITE_ROOT, notification and coder-seat caveats.
- [ ] API links resolve; existing unrelated documentation retained; no completed FILL IN markers.
- [ ] Spec-scoped technical wiki validation passes.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch_env.py::test_worker_environment_techwiki -q`

## Required Documentation Gate

Run `parrot sdd techwiki check --spec sdd/specs/env-vars-sdd-worker-launch.spec.md --root .`.
The pytest wrapper executes this same check with JSON output and asserts that warnings are absent.

## Test Specification

Run the technical wiki check through the wrapper after all documented APIs exist. Manually compare examples and reserved names against the finished code; no generated pages are needed.

## Agent Instructions

Work only in the feature worktree and declared files. Follow `$sdd-start` for state transitions, verify contracts after dependencies land, and remove all blueprint placeholders from completed implementation. Save validation logs under `artifacts/logs/`. Use the shared venv with `PYTHONPATH=packages/ai-parrot/src`. Finalize via `parrot sdd task finalize` with real completion evidence and the implementation HEAD; never manually move this task.

## Completion Note

Documented via sequential fallback; closed with `parrot sdd task close`.
- Added command-row option, "Worker environment variables (`--env`)" subsection, and qualified the notification paragraph and tmux `-e` wording in `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md`.
- `test_worker_environment_techwiki` passes (techwiki check status ok); 149 tests pass across the env and launch suites.
