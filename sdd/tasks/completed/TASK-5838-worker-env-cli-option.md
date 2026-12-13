# TASK-5838: Expose repeatable worker env options with pre-import snapshot validation

**Feature**: FEAT-929 - Worker environment variables for SDD launch
**Spec**: `sdd/specs/env-vars-sdd-worker-launch.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5837
**Assigned-to**: unassigned


## Context

Implement spec section 3 M2 after the launcher accepts `extra_env`. CLI validation rejects invalid/reserved names before worktree, upstream or tmux side effects.

### Approved operator clarification (2026-12-01)

The operator accepted **strict tmux isolation**, including forwarded variables already in the inherited environment and derived notification payloads. The operator also accepted **name-only invalid-input errors**: `--env BAD-NAME=secret` reports `BAD-NAME`, never `secret`. These explicit instructions supersede the contradictory raw-input diagnostic and unchanged-tmux-environment prose in spec section 2/section 4. Apply this correction in implementation, tests and docs. Do not silently restore the contradicted behavior.


## Scope

- Add repeatable `--env NAME[=VALUE]` to `parrot sdd launch worker`.
- Parse inside the existing LaunchError handler using the snapshot taken before importing parrot.flows.
- Forward `extra_env` for every worker host and feature/brief key.
- Extend the shared test file with CLI coverage, including mutation during lazy import.

**NOT in scope**: options on brief/fix, a public `--env-file`, transport changes, config defaults, documentation or changing snapshot timing.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/launch_cli.py` | MODIFY | Click option and validated extra_env forwarding |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | MODIFY | CLI parsing, error and snapshot tests |

## Codebase Contract

Verified at `36b953de26`. Test append anchor is created by the declared predecessor.

### Verified Imports

```python
from __future__ import annotations
import builtins
import os
from pathlib import Path
import click
import pytest
from click.testing import CliRunner
from parrot.cli import cli as devloop
from parrot.flows.dev_loop import feature_launcher
from parrot.flows.dev_loop import feature_launcher as launcher
```

`click/os` exist at `launch_cli.py:5–8`, and the lazy feature_launcher import at line 60. Test imports match `test_sdd_launch.py:5–15`. `builtins` is stdlib; click/pytest are declared in `packages/ai-parrot/pyproject.toml:149,884`.

### Existing Signatures to Use

- `packages/ai-parrot/src/parrot/sdd/launch_cli.py:42`: `worker(ctx: click.Context, feature: str, use_tmux: bool, detach: bool, sandbox: str | None, allowed_domains: tuple[str, ...], no_upstream: bool, no_gh_token: bool, host: str, claude_args: tuple[str, ...]) -> None`.
- Snapshot `base_env = dict(os.environ)` at line 59 precedes the lazy import at line 60.
- Existing `try` at lines 62–74 calls `feature_launcher.launch`; `except feature_launcher.LaunchError` at 75–77 emits `launch-worker: ...` and exits using `exc.exit_code`.
- Existing IDs: `sym:packages/ai-parrot/src/parrot/sdd/launch_cli.py#worker` and `sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch`.
- TASK-5836 introduces `parse_env_assignments(values: Sequence[str], base_env: Mapping[str, str]) -> dict[str, str]`; TASK-5837 introduces `launch(..., extra_env: Mapping[str, str] | None = None) -> int`. Verify these dependency-created interfaces before implementation.

### Does NOT Exist

- No worker `--env` or `env_assignments` parameter in the baseline CLI.
- No env option on brief/fix or public `--env-file`.
- No post-import snapshot is safe for bare forwarding; do not use `os.environ` at parse time.
- `test_tmux_transport_context_restored` is absent at planning time and created by TASK-5837.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/launch_cli.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_sdd_launch_env.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/launch_cli.py#worker",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch"
  ]
}
```

## Implementation Notes

Leave `--detach requires --tmux` validation intact. Keep existing worker context settings and Claude passthrough. Empty options yield an empty dict, selecting the launcher's exact no-env path. Parse errors must be raised before calling `launch`.

## Implementation Blueprint

### Steps (in order)

1. Add option and typed parameter — because Click must distinguish overrides from Claude passthrough.
2. Parse against the existing snapshot inside try — because .env imports must not become forwardable and errors must map to exit 2.
3. Add import-time mutation tests — because ordinary exported-value tests cannot prove snapshot timing.

### `packages/ai-parrot/src/parrot/sdd/launch_cli.py` (MODIFY)

```python
# AFTER this unique anchor at line 38 (occurrences: 1):
# @click.option("--no-gh-token", is_flag=True, default=False,
#               help="Do not resolve GH_TOKEN from the host's gh.")
# The anchor is one physical line; retain the @_host_option() after it.
@click.option(
    "--env",
    "env_assignments",
    multiple=True,
    metavar="NAME[=VALUE]",
    help="Set a variable in the worker's environment; a bare NAME forwards its current value. Repeatable.",
)
# Add to existing worker signature at line 42, occurrences: 1.
# Preserve every existing decorator and parameter.
def worker(
    ctx: click.Context,
    feature: str,
    use_tmux: bool,
    detach: bool,
    sandbox: str | None,
    allowed_domains: tuple[str, ...],
    no_upstream: bool,
    no_gh_token: bool,
    host: str,
    env_assignments: tuple[str, ...],
    claude_args: tuple[str, ...],
) -> None:
    """Prepare FEATURE and launch its sdd-worker console."""
    # FILL IN: retain existing detach check, snapshot and lazy import unchanged.
    # Inside existing try followed by code = feature_launcher.launch(
    # (line 62, occurrences: 1 with context), insert:
    # extra_env = feature_launcher.parse_env_assignments(env_assignments, base_env)
    # After gh_token=not no_gh_token, (line 72, occurrences: 1), add:
    # extra_env=extra_env,
    # Preserve LaunchError -> click.echo -> ctx.exit handling.
    raise NotImplementedError
```

Exact option anchor: `@click.option("--no-gh-token", is_flag=True, default=False, help="Do not resolve GH_TOKEN from the host's gh.")`. All counts were rechecked at authoring.

**Why**: Preserve the pre-import snapshot and exact error protocol. This is a modification; never replace the original body with a stub or drop decorators.

### `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` (MODIFY)

Append after the complete function `def test_tmux_transport_context_restored(` from TASK-5837. Expected occurrences after that dependency: **1**, not present in the baseline. Recount before applying. CLI pattern verified at `test_sdd_launch.py:927–934`.

```python
import builtins
from click.testing import CliRunner
from parrot.cli import cli as devloop


def test_cli_env_option_parses_and_forwards(monkeypatch: pytest.MonkeyPatch) -> None:
    """Repeated assignments and bare values reach launch as one validated mapping."""
    # FILL IN: explicit/empty/embedded-equals/duplicate and host/key cases; AC1/AC2.
    raise NotImplementedError


def test_cli_env_reserved_name_exits_two(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reserved and invalid names fail before any launch side effect."""
    # FILL IN: launch stub must fail if called; no sentinel value in output.
    raise NotImplementedError


def test_cli_env_bare_name_uses_pre_import_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    """Values injected during the lazy import cannot be forwarded by bare name."""
    # FILL IN: narrowly wrap __import__ to mutate os.environ on the specific
    # lazy import; restore imports/environment via monkeypatch.
    # A previously exported value remains usable and wins over later mutation.
    raise NotImplementedError


def test_cli_env_help_and_passthrough(monkeypatch: pytest.MonkeyPatch) -> None:
    """Expose NAME[=VALUE] and keep args after -- for the worker host."""
    # FILL IN: help, no-options behavior and literal passthrough.
    raise NotImplementedError
```

**Why**: Testing lazy-import timing prevents forwarding navconfig-loaded secrets even if the module is cached.

### FILL IN checklist

- [ ] Wire option, parameter, parser call and keyword without moving the snapshot.
- [ ] Confirm errors contain names only and launch is never called on rejection.
- [ ] Verify pre-import values versus import-injected or changed values.
- [ ] Check help, both hosts, feature/brief keys, empty options and passthrough.

## Acceptance Criteria

- [ ] AC1/AC2/AC4: repeatable explicit/bare assignments, empty values, embedded equals and last value wins.
- [ ] AC3: reserved names rejected with exit 2 before launch, including sandbox hint.
- [ ] Invalid-name diagnostic never echoes the value portion.
- [ ] Values injected after the snapshot are unavailable to bare forwarding.
- [ ] No changes on brief/fix; existing error handling and no-env behavior preserved.
- [ ] Focused tests and cached regressions pass; black/ruff clean.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch_env.py -k test_cli_env -q`

## Test Specification

Implement M2 tests in spec section 4 and approved corrections. Parameterize reserved names in bare and explicit forms; assert no calls to launch. Test exported values changed during import and values absent until import. Use dummy secrets only.

## Agent Instructions

Work only in the feature worktree and declared files. Follow `$sdd-start` for state transitions, verify contracts after dependencies land, and remove all blueprint placeholders from completed implementation. Save validation logs under `artifacts/logs/`. Use the shared venv with `PYTHONPATH=packages/ai-parrot/src`. Finalize via `parrot sdd task finalize` with real completion evidence and the implementation HEAD; never manually move this task.

## Completion Note

Implemented via sequential fallback; closed with `parrot sdd task close`.
- `--env NAME[=VALUE]` (repeatable) on `launch worker`; parsed inside the existing try against the pre-import snapshot; errors exit 2 name-only.
- Deviation: `parse_env_assignments` is only called when `--env` is given (else `{}`), because the existing test `test_cli_snapshots_environment_before_importing_parrot_flows` fakes the launcher module without that attribute and must pass unchanged.
- Tests: 148 pass (env + existing launch suites); ruff/black clean.
