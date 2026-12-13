---
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling]
tags: [sdd, launcher, worker, environment, tmux, sandbox]
docs:
  policy: required
  pages: [wiki/sdd-tooling/dev_loop/claude-native-sandbox.md]
  api_modules: [parrot.flows.dev_loop.feature_launcher, parrot.sdd.launch_cli]
---

# Feature Specification: `--env KEY=VALUE` for `parrot sdd launch worker`

**Feature ID**: FEAT-929
**Date**: 2026-12-01
**Author**: Jesus Lara (with Claude)
**Status**: approved
**Target version**: next minor

---

## 1. Motivation & Business Requirements

### Problem Statement

When an operator starts a feature worker with `parrot sdd launch worker <FEAT-ID|KEY>`, there is no
supported way to give that one worker its own environment, for example a scratch database
(`SCRATCH_DSN`) for the integration tests the feature runs, or a different navconfig project root
(`SITE_ROOT`). Operator request: *"cuando se lanza un sdd worker launch a un feature, nos gustaría
personalizar algunas variables de entorno como SCRATCH_DSN o SITE_ROOT. Un `--env KEY=VAL` lo
resolvería."*

The obvious workaround, `SCRATCH_DSN=… parrot sdd launch worker FEAT-X`, works only in some cases:

- **Non-tmux launch**: works. The CLI snapshots `os.environ` before importing `parrot`
  (`launch_cli.py:59`) and that snapshot becomes the worker's environment.
- **`--tmux` launch against a tmux server that is already running**: the variable is silently
  dropped. The launcher only forwards `PARROT_SDD_*`, `PATH` and `VIRTUAL_ENV` through tmux `-e`
  (`feature_launcher.py:622-628`). Any other variable reaches the pane only when the tmux client
  starts a *new* server, because the client's environment seeds the server's global environment.
  So whether a worker sees `SCRATCH_DSN` depends on whether some other tmux session was already
  open.
- **The workaround is implicit.** Nothing records which variables the operator meant for the
  worker and which were just in their shell.

### Goals

- G1: `parrot sdd launch worker` accepts a repeatable `--env NAME=VALUE` option. Each variable it
  sets reaches the worker process in every launch path: non-tmux and tmux (new or existing
  server), host `claude` and host `google`, features and briefs.
- G2: A bare `--env NAME` forwards `NAME`'s value from the operator's environment (docker-style).
  This keeps secrets out of shell history. The value comes from the pre-`parrot`-import snapshot,
  so values that navconfig loaded from `.env` can never be forwarded.
- G3: `--env` cannot override variables owned by the launcher, the sandbox, tmux, or the
  worktree's import path. Those names are rejected with exit 2 and a message naming the
  variable. **`PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONUSERBASE` and `PYTHONSAFEPATH`
  are reserved (operator decisions, 2026-12-01).**
- G4: In tmux mode, values never appear in a process argv, in the tmux client environment, or in
  the tmux server or session environment. They travel through a private, single-use handoff file
  that the tmux child reads and deletes.
- G5: Values are never printed. The launcher prints only the names it forwards.
- G6: Without `--env`, behavior is identical to today. Every existing test passes unchanged and
  the tmux command line is byte-identical.

### Non-Goals (explicitly out of scope)

- `parrot sdd launch brief|fix`. They exec an interactive session that already inherits the
  operator's shell environment, with no tmux in between.
- An `--env-file` option.
- Persistent per-repository worker variables. **They are wanted as a follow-up feature** (operator
  decision 2026-12-01, §8), declared in `sdd/config.json`, per decision
  `sdd-config-json-is-the-settings-home` (`sdd/specs/sdd-non-python-repos.spec.md`). This spec
  only keeps that follow-up cheap: the validation and reserved-name helpers in M1 are the single
  point the config block must reuse (§7).
- Changing the environment of a worker that is already running (a reattach). `--env` is warned
  about and ignored there (see §2).
- The deprecated `scripts/sdd/launch_worker.sh` entry and the dev-loop `ClaudeCodeDispatcher`.
- Guaranteeing that a variable reaches every coder seat. Seats inherit the environment of the
  `parrot-sdd-coder` stdio MCP server, which Claude Code starts from the worker's environment, and
  the codex and gemini dispatchers copy `os.environ`. That chain is documented and checked by hand
  (§5), but it is not re-engineered here.
- Validating what a variable means (for example, that `SITE_ROOT` exists). `--env` is generic.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:92f9b99a0ef49643bce7a58389c3dfbdc03d0effe883b1d35b9d435176b1a854 evaluation_digest=sha256:fb07530280485739d106b3a6aeb7446c03ee72f75ae2b76de1f99bfd13e17ec2 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**CLI surface.** `parrot sdd launch worker FEATURE [...] --env NAME[=VALUE] [--env ...]`
(`multiple=True`, metavar `NAME[=VALUE]`). The Click command parses the values with
`feature_launcher.parse_env_assignments(values, base_env)` inside its existing
`try/except LaunchError` block, so a bad value exits 2 with `launch-worker: <message>`, the same
way other launch errors do. It then passes the resulting `dict[str, str]` to
`feature_launcher.launch(..., extra_env=...)`.

**Parsing rules (`parse_env_assignments`).**
- `NAME=VALUE`: split on the first `=`. `VALUE` may be empty or contain `=`.
- Bare `NAME`: the value comes from `base_env[NAME]`. If `NAME` is unset there, exit 2 with
  `--env NAME: NAME is not set in the launching environment`.
- `NAME` must match `^[A-Za-z_][A-Za-z0-9_]*$`. Otherwise exit 2: `--env <raw>: invalid variable name`.
- Reserved names exit 2 with `--env NAME: NAME is set by the launcher and cannot be overridden`.
  `PARROT_SDD_SANDBOX_MODE` adds the hint `; use --sandbox`.
- A repeated name keeps the last value.

**Reserved names** (`is_reserved_env_name`). Each one is overwritten, derived, or interpreted by
the launch chain, so an operator value would be ignored without notice or would bypass a policy:

| Name(s) | Why reserved | Evidence |
|---|---|---|
| `PARROT_SDD_*` (prefix) | Launcher and sandbox markers: backend, roots, mode, degraded flag, cache dir, notify, shell-prefix policy, AGY unattended, experience isolation. `--sandbox` is the supported switch for mode. | `native_claude_sandbox.py:41-51`, `feature_launcher.py:672-679,750-752,785` |
| `PYTHONPATH` | Derived from the worktree's own `packages/*/src` roots. An operator value would put code from outside the worktree on the import path of every test the worker runs. **Operator decision 2026-12-01.** | `native_claude_sandbox.py:710-716`, `worktree_environment.py:514-517` |
| `PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONSAFEPATH` | CPython interpreter variables. They change where the standard library is found (`PYTHONHOME`), which user site-packages directory is used (`PYTHONUSERBASE`), whether the script's directory goes on `sys.path` (`PYTHONSAFEPATH`), or what code runs at interactive start-up (`PYTHONSTARTUP`). Any of them can change which code the worker's tests import or run. The launcher sets none of them. **Operator decision 2026-12-01.** | CPython command-line and environment documentation |
| `CLAUDE_CODE_SHELL_PREFIX` | Set or removed by `launch_worker` for the session's own shell-prefix policy. | `native_claude_sandbox.py:1457,1463` |
| `UV_NO_SYNC`, `PYTHONDONTWRITEBYTECODE`, `XDG_CACHE_HOME`, `UV_CACHE_DIR`, `TIKTOKEN_CACHE_DIR` | Always overwritten for the session (native) or for each command (Bubblewrap). `UV_NO_SYNC=1` guards the shared venv. | `native_claude_sandbox.py:707,724-726`, `worktree_environment.py:510-511` |
| `TMUX`, `TMUX_PANE` | Owned by tmux. `TMUX_PANE` drives the completion-notification wiring. | `native_claude_sandbox.py:1419` |

`GH_TOKEN`, `PATH`, `VIRTUAL_ENV`, `SITE_ROOT`, `SCRATCH_DSN` and every other name are allowed.
The rule is: **`--env` can set nothing that the operator's own shell environment could not already
set**, except the reserved names above, which it cannot set at all. `GH_TOKEN` keeps its existing
behavior: an operator-supplied token wins over host resolution (`native_claude_sandbox.py:1400`).

**Inside `launch()`** (`extra_env: Mapping[str, str] | None = None`, already validated):
1. `env` is built exactly as today (snapshot copy, `PARROT_SDD_NOTIFY_*` cleared, sandbox mode).
   `extra_env` is **not** merged into `env`. `env` stays the launcher's own prepared environment.
2. **Existing tmux session** (the `if tmux_session_exists(name):` branch): when `extra_env` is
   non-empty, print `launch-worker: --env ignored: a worker already runs in tmux session <name>;
   stop it to relaunch with new variables` to stderr. Then continue unchanged: attach, the
   detach hint, the dead-worker error, or the non-tmux refusal.
3. After the push-protection line, when `extra_env` is non-empty, print
   `launch-worker: worker environment: <NAME>, <NAME>` (sorted names, never values) to stderr.
4. **Non-tmux**: pass `worker_env = {**env, **extra_env}` as `base_env` to `launch_agy_worker` or
   `native_claude_sandbox.launch_worker`. The launcher process's own `os.environ` is never changed.
5. **tmux**: after the Windows and `tmux` availability checks, when `extra_env` is non-empty,
   `handoff = write_env_handoff(extra_env)` and append `--env-file <handoff>` to the child
   arguments, before the `--` that introduces claude args. The tmux `-e` list and the tmux client
   environment still come from `env` alone (G4). If `tmux new-session` fails (`_require` raises),
   remove the handoff and re-raise. If the detached start poll reports a dead worker, remove the
   handoff if it still exists (best effort) before raising.

**Handoff file.** `write_env_handoff` creates a directory with
`tempfile.mkdtemp(prefix="parrot-sdd-env-", dir=$XDG_RUNTIME_DIR or None)` (mode 0700). Inside it,
it writes `env.json` (a JSON object of str→str) through `os.open(O_CREAT|O_EXCL|O_WRONLY, 0o600)`.
The tmux child calls `main(["--in-session", ..., "--env-file", path, ...])` and then
`read_env_handoff(path)`. That function refuses (`LaunchError(2)`) a path that is a symlink, is
not a regular file, is not owned by the current uid, has any group or other permission bits, or
does not hold a str→str JSON object whose names pass the same validation and reserved-name rules.
It deletes the file and its directory **before** returning. `main()` applies the mapping with
`os.environ.update(...)` before it launches either host, so `shutil.which`, `launch_worker` and
`launch_agy_worker` all see one consistent environment. On a `LaunchError` it prints
`launch-worker: <message>` and returns the exit code.

**Why a handoff file and not tmux `-e`.** `-e NAME=VALUE` puts the value in the tmux client's
argv, and `/proc/<pid>/cmdline` is world-readable on default Linux mounts. It also stores the
value in the session environment for the session's lifetime, where `tmux show-environment`
shows it. Seeding the value through the client environment is worse: it reaches the global
environment of a new server and leaks into every later session on that server. The project
already keeps secrets out of tmux: `GH_TOKEN` is resolved inside the child, never passed on the
tmux command line.

**Reach.** The worker is Claude Code (or AGY) started with this environment. Its Bash tool,
hooks and stdio MCP servers inherit it. The Bubblewrap legacy hook does not clear the environment
(`worktree_environment.py:469-519` uses `--setenv` only). navconfig loads `.env` with
`override=False` (`navconfig/loaders/abstract.py:42`), so a `--env` value wins over a `.env`
value in any `parrot` process the worker starts.

### Component Diagram
```
parrot sdd launch worker FEAT --env A=1 --env B
  launch_cli.worker ── base_env snapshot (pre-parrot import)
        │  parse_env_assignments(values, base_env) ──► {A: "1", B: base_env["B"]}   (exit 2 on bad/reserved)
        ▼
  feature_launcher.launch(..., extra_env)
        ├─ non-tmux ──► launch_worker / launch_agy_worker(base_env = env ∪ extra_env)
        └─ tmux ──► write_env_handoff(extra_env) ─► $XDG_RUNTIME_DIR/parrot-sdd-env-XXXX/env.json (0600)
                     tmux new-session -e <PARROT_SDD_*,PATH,VIRTUAL_ENV only> -- python -S feature_launcher.py
                                                     --in-session FEAT --cwd WT --env-file <path>
                          tmux child main(): read_env_handoff (validate, delete) → os.environ.update → launch
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `launch_cli.worker` | modifies | New `--env` option; parses via M1; passes `extra_env` |
| `feature_launcher.launch()` | modifies | New `extra_env` kwarg; non-tmux merge; tmux handoff; reattach warning |
| `feature_launcher.main()` | modifies | New `--env-file` argument for the tmux child |
| `native_claude_sandbox.launch_worker()` | uses (unchanged) | Receives `worker_env` as `base_env` (non-tmux) or `os.environ` (tmux child) |
| `feature_launcher.launch_agy_worker()` | uses (unchanged) | Same as above for `--host google` |
| `_tmux_environment()` | unchanged | Still selects only `PARROT_SDD_*`, `PATH`, `VIRTUAL_ENV` from `env` |

### Data Models
No Pydantic models. `feature_launcher.py` stays standard-library only, because the tmux child runs it
with `python -S`. The handoff payload is a flat JSON object `{"NAME": "VALUE", ...}`.

### New Public Interfaces
```python
# parrot.flows.dev_loop.feature_launcher
RESERVED_ENV_PREFIXES: tuple[str, ...]
RESERVED_ENV_NAMES: frozenset[str]
def is_reserved_env_name(name: str) -> bool: ...
def parse_env_assignments(values: Sequence[str], base_env: Mapping[str, str]) -> dict[str, str]: ...
def write_env_handoff(extra_env: Mapping[str, str]) -> Path: ...
def read_env_handoff(path: Path) -> dict[str, str]: ...
def launch(..., extra_env: Mapping[str, str] | None = None) -> int: ...
```
CLI: `parrot sdd launch worker FEATURE --env NAME[=VALUE] ...`

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: worker env forwarding in `feature_launcher` | yes | Signatures, reserved set, error messages, handoff layout (0700 dir, 0600 `env.json`, O_EXCL), child validation and delete order, tmux/non-tmux split: all fixed in §2/§3 | — |
| M2: `--env` CLI option | yes | Click option `--env`, `multiple=True`, metavar `NAME[=VALUE]`, parse inside the existing try, kwarg `extra_env` | — |
| M3: documentation | yes | Row text and subsection content fixed in §10 | — |

### Module 1: Worker env forwarding (`feature_launcher`)
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
- **Responsibility**: Parse and validate `--env` values; reserved-name policy; merge into the
  non-tmux worker environment; write the tmux handoff file and pass `--env-file` to the child;
  the child reads, validates and deletes it, then applies it; print the reattach warning and the
  name list; clean up the handoff on tmux failure.
- **Depends on**: existing `LaunchError`, `launch()`, `main()`. Standard library only (`tempfile`
  is a new import).
- **Tests**: new `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` (unit + launcher-level,
  same stubbing style as `test_sdd_launch.py`: `_tmux_runner`, `monkeypatch` of
  `ensure_feature_worktree` / `tmux_session_exists` / `launch_worker`).
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py  (modifies)
  import tempfile  # new; stdlib only — the tmux child runs this file with `python -S` (verified: feature_launcher.py:1-5)

  ENV_HANDOFF_NAME = "env.json"
  RESERVED_ENV_PREFIXES: tuple[str, ...] = ("PARROT_SDD_",)
  RESERVED_ENV_NAMES: frozenset[str] = frozenset(
      {
          "PYTHONPATH",  # verified: parrot/sdd/scripts/native_claude_sandbox.py:716, worktree_environment.py:517
          "PYTHONHOME", "PYTHONSTARTUP", "PYTHONUSERBASE", "PYTHONSAFEPATH",  # interpreter vars — operator decision 2026-12-01
          "CLAUDE_CODE_SHELL_PREFIX",  # verified: native_claude_sandbox.py:1457,1463
          "UV_NO_SYNC", "PYTHONDONTWRITEBYTECODE",  # verified: native_claude_sandbox.py:707
          "XDG_CACHE_HOME", "UV_CACHE_DIR", "TIKTOKEN_CACHE_DIR",  # verified: native_claude_sandbox.py:724-726
          "TMUX", "TMUX_PANE",  # verified: native_claude_sandbox.py:1419
      }
  )

  def is_reserved_env_name(name: str) -> bool:
      """Return True when ``name`` is set by the launcher, the sandbox, tmux or the worktree import path."""

  def parse_env_assignments(values: Sequence[str], base_env: Mapping[str, str]) -> dict[str, str]:
      """Turn ``--env`` values into a name→value mapping for the worker.

      ``NAME=VALUE`` sets NAME (split on the first ``=``; VALUE may be empty). A bare ``NAME``
      forwards ``base_env[NAME]`` — the operator snapshot taken before ``parrot`` was imported, so
      navconfig ``.env`` values are unreachable. A repeated NAME keeps its last value.

      Raises:
          LaunchError: exit code 2 for an invalid name, a reserved name, or a bare NAME unset in base_env.
      """

  def write_env_handoff(extra_env: Mapping[str, str]) -> Path:
      """Write ``extra_env`` as JSON to a new 0600 ``env.json`` inside a new 0700 directory; return the file path.

      The directory comes from ``tempfile.mkdtemp(prefix="parrot-sdd-env-")`` under ``$XDG_RUNTIME_DIR``
      when set; the file is created with ``O_CREAT | O_EXCL | O_WRONLY``.
      """

  def read_env_handoff(path: Path) -> dict[str, str]:
      """Validate, load and delete a handoff written by :func:`write_env_handoff` (file, then its directory).

      Raises:
          LaunchError: exit code 2 when ``path`` is a symlink or not a regular file, is not owned by the
              current uid, has group/other permission bits, or does not hold a str→str JSON object of
              valid, non-reserved names.
      """

  def _discard_env_handoff(path: Path) -> None:
      """Best-effort removal of a handoff file and its directory; never raises."""

  def launch(  # verified: feature_launcher.py:645
      key: str,
      *,
      tmux: bool,
      detach: bool,
      sandbox: str | None,
      allowed_domains: Sequence[str],
      no_upstream: bool,
      claude_args: Sequence[str],
      base_env: Mapping[str, str] | None = None,
      gh_token: bool = True,
      host: Literal["claude", "google"] = "claude",
      extra_env: Mapping[str, str] | None = None,  # new: validated --env variables, worker only
  ) -> int:
      """(existing docstring) + ``extra_env`` reaches the worker only: merged over ``env`` for a non-tmux
      launch, delivered through a handoff file for tmux; never in tmux argv/-e/client env; ignored with a
      warning when the worker's tmux session already exists."""

  def main(argv: Sequence[str] | None = None) -> int:  # verified: feature_launcher.py:927
      """(existing) + ``--env-file PATH``: read_env_handoff → os.environ.update → launch."""
  ```

### Module 2: `--env` CLI option (`launch_cli`)
- **Path**: `packages/ai-parrot/src/parrot/sdd/launch_cli.py`
- **Responsibility**: Expose `--env NAME[=VALUE]` (repeatable) on `parrot sdd launch worker`, parse
  it with M1 against the pre-import `base_env` snapshot inside the existing `try`, and forward
  `extra_env`.
- **Depends on**: Module 1 (`parse_env_assignments`, the `launch(..., extra_env=)` kwarg).
- **Tests**: CLI cases in `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` using
  `CliRunner().invoke(devloop, ["sdd", "launch", "worker", ...])`, as in
  `test_click_command_maps_launch_errors`.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/launch_cli.py  (modifies launch_cli.py:31-78)
  @click.option(
      "--env",
      "env_assignments",
      multiple=True,
      metavar="NAME[=VALUE]",
      help="Set a variable in the worker's environment; a bare NAME forwards its current value. Repeatable.",
  )
  def worker(..., env_assignments: tuple[str, ...], ...) -> None:
      """Prepare FEATURE and launch its sdd-worker console."""
      # inside the existing try: extra_env = feature_launcher.parse_env_assignments(env_assignments, base_env)
      #                         feature_launcher.launch(..., extra_env=extra_env)
  ```

### Module 3: Documentation
- **Path**: `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md`
- **Responsibility**: Add `[--env NAME[=VALUE]]...` to the "Interactive worker" row of
  *Supported launch paths* (line 78). Add a subsection "Worker environment variables (`--env`)"
  covering: the two forms, the reserved names and why (including the `PYTHON*` interpreter
  variables), names-only
  output, the tmux handoff file and why tmux `-e` is not used, reattach behavior, and the reach
  and caveats listed in §7.
- **Depends on**: none at the code level. Its content is fixed by this spec.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_parse_env_assignments_sets_and_forwards` | M1 | `A=1`, `B=` (empty), `C=x=y` (value keeps `=`), bare `D` read from base_env; repeated name keeps the last value |
| `test_parse_env_assignments_rejects_invalid_names` | M1 | `=x`, `1A=x`, `A-B=x`, `""` → `LaunchError` exit 2 naming the raw value |
| `test_parse_env_assignments_rejects_reserved_names` | M1 | parametrized over every `RESERVED_ENV_NAMES` entry, `PARROT_SDD_ANYTHING`, `PYTHONPATH=/x`, bare `PYTHONPATH`, `PYTHONHOME=/x`, `PYTHONSAFEPATH=1` → exit 2 naming the variable; `PARROT_SDD_SANDBOX_MODE` message contains `--sandbox` |
| `test_parse_env_assignments_bare_name_unset_is_exit_two` | M1 | bare `MISSING` absent from base_env → exit 2 "not set in the launching environment" |
| `test_write_and_read_env_handoff_round_trip` | M1 | dir mode 0700, file mode 0600, content round-trips; after read both file and dir are gone |
| `test_read_env_handoff_refuses_unsafe_files` | M1 | symlink, mode 0644, non-object JSON, non-str value, reserved name → exit 2 (file still deleted or untouched as specified: refusal never follows a symlink) |
| `test_launch_non_tmux_merges_extra_env_into_worker_only` | M1 | `launch_worker` receives `base_env` with the extras; `launcher.os.environ` unchanged; stderr lists names, not values |
| `test_launch_google_non_tmux_receives_extra_env` | M1 | `host="google"`: `launch_agy_worker` receives the extras in `base_env` |
| `test_tmux_launch_hands_off_env_without_argv_or_client_env` | M1 | tmux command contains `--env-file <path>` after `--cwd`; no `-e` for extra names; no value substring anywhere in the argv; `_run(env=...)` lacks extra names; handoff file exists with the values |
| `test_tmux_child_applies_env_file_and_deletes_it` | M1 | `main([... "--env-file", p])` → `launch_worker` sees values via `os.environ`; file and dir removed |
| `test_tmux_new_session_failure_removes_handoff` | M1 | `_run` fails on `new-session` → `LaunchError`; handoff dir gone |
| `test_existing_session_warns_env_ignored` | M1 | session exists + `--tmux` + extras → stderr warning naming the session; attach path unchanged; no handoff written |
| `test_no_env_keeps_tmux_command_identical` | M1 | `extra_env=None` and `{}` → command equal to today's (no `--env-file`) |
| `test_cli_env_option_parses_and_forwards` | M2 | `--env A=1 --env B` (B in env) → `launch` called with `extra_env={"A": "1", "B": ...}` |
| `test_cli_env_reserved_name_exits_two` | M2 | `--env PYTHONPATH=/x` → exit 2, output `launch-worker: --env PYTHONPATH: ...`; `launch` not called |
| `test_cli_env_bare_name_uses_pre_import_snapshot` | M2 | a variable inserted into `os.environ` *after* the snapshot (simulating navconfig `.env`) is not forwardable: bare name → exit 2 |

### Integration Tests
| Test | Description |
|---|---|
| `test_tmux_child_receives_no_gh_token` / `test_tmux_new_session_carries_environment_and_detaches` (existing) | Regression: unchanged behavior without `--env` |
| `test_in_session_child_runs_in_the_worktree_after_parrot_import` (existing) + a new subprocess variant with `--env-file` | The child, run as a real subprocess, applies the handoff and deletes it |

### Validation Contract

tests:
- packages/ai-parrot/tests/sdd/test_sdd_launch.py
- packages/ai-parrot/tests/sdd/test_sdd_launch_env.py
markers: none

### Test Data / Fixtures
```python
@pytest.fixture
def handoff_dir(tmp_path, monkeypatch):
    """Point XDG_RUNTIME_DIR at tmp_path so handoff files land in a test-owned directory."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    return tmp_path
```

---

## 5. Acceptance Criteria

- [ ] AC1: `parrot sdd launch worker FEAT-X --env SCRATCH_DSN=postgres://u:p@h/db --env SITE_ROOT=/srv/proj`
      starts a worker whose process environment holds both values in all four paths: non-tmux
      or tmux, crossed with host `claude` or `google`. For tmux this holds for a new server and
      for an already-running one.
- [ ] AC2: A bare `--env NAME` forwards the operator's value. An unset `NAME` exits 2. A value
      present only through navconfig's `.env` load (after the snapshot) cannot be forwarded.
- [ ] AC3: Every reserved name (prefix `PARROT_SDD_`, `PYTHONPATH`, `PYTHONHOME`, `PYTHONSTARTUP`,
      `PYTHONUSERBASE`, `PYTHONSAFEPATH`, `CLAUDE_CODE_SHELL_PREFIX`,
      `UV_NO_SYNC`, `PYTHONDONTWRITEBYTECODE`, `XDG_CACHE_HOME`, `UV_CACHE_DIR`,
      `TIKTOKEN_CACHE_DIR`, `TMUX`, `TMUX_PANE`) exits 2 in both forms, before any worktree,
      upstream or tmux side effect, with a message naming the variable.
- [ ] AC4: Invalid names (`=x`, `1A=x`, `A-B=x`) exit 2. Values may be empty and may contain `=`.
- [ ] AC5: In tmux mode, no `--env` value appears in the tmux argv, in a tmux `-e` assignment, or
      in the environment passed to the tmux client process. The values reach the child only
      through a 0600 `env.json` in a 0700 directory, which the child deletes before launching
      Claude or AGY.
- [ ] AC6: A failed `tmux new-session` leaves no handoff directory behind.
- [ ] AC7: The child refuses (exit 2, nothing launched) a handoff that is a symlink, is foreign-owned,
      has group or other permission bits, is malformed, or names a reserved variable.
- [ ] AC8: The launcher prints `launch-worker: worker environment: <sorted names>` and never prints
      a value.
- [ ] AC9: Reattaching to an existing session with `--env` prints the "--env ignored" warning and
      otherwise behaves as today.
- [ ] AC10: Without `--env`, the tmux command line and every existing test in
      `packages/ai-parrot/tests/sdd/test_sdd_launch.py` are unchanged.
- [ ] AC11: In a non-tmux launch, the host launcher process's `os.environ` is not modified by `--env`.
- [ ] AC12: `feature_launcher.py` imports only the standard library, so the tmux child still runs
      under `python -S`.
- [ ] AC13: All tests in the Validation Contract pass; `ruff check` is clean on the touched files.
- [ ] AC14: `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` documents `--env` (§10)
      (`parrot sdd techwiki check`).
- [ ] AC15 (manual, recorded in the Completion Note): a real `--tmux --detach` launch with
      `--env SCRATCH_DSN=…` against a running tmux server. Inside the worker, `printenv SCRATCH_DSN`
      (Bash tool) shows the value, `tmux show-environment -t <session> SCRATCH_DSN` reports it
      unset, and the handoff directory no longer exists.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.flows.dev_loop import feature_launcher  # verified: launch_cli.py:60 (lazy, after the env snapshot)
from parrot.flows.dev_loop import feature_launcher as launcher  # verified: tests/sdd/test_sdd_launch.py:15
from parrot.cli import cli as devloop  # verified: tests/sdd/test_sdd_launch.py:14
from click.testing import CliRunner  # verified: tests/sdd/test_sdd_launch.py:12
# feature_launcher sibling imports (script mode under python -S): verified feature_launcher.py:24-30
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/launch_cli.py
_PASSTHROUGH = {"ignore_unknown_options": True, "allow_interspersed_args": False}  # line 10
@launch.command("worker", context_settings={"ignore_unknown_options": True})  # line 31
def worker(ctx, feature, use_tmux, detach, sandbox, allowed_domains, no_upstream, no_gh_token, host,
           claude_args: tuple[str, ...]) -> None:  # lines 42-53; base_env = dict(os.environ) at line 59 BEFORE import (line 60)
    # try: feature_launcher.launch(...) lines 62-74; except LaunchError → click.echo(f"launch-worker: {exc}", err=True); ctx.exit(exc.exit_code)  lines 75-77

# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py  (stdlib only; tmux child runs it with python -S — lines 1-5)
class LaunchError(Exception):  # line 55
    def __init__(self, exit_code: int, message: str) -> None: ...  # line 58; attr .exit_code
def _run(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]: ...  # line 63
def _require(result: subprocess.CompletedProcess[str]) -> subprocess.CompletedProcess[str]: ...  # line 79
def _invocation_dir() -> Path: ...  # line 86
def tmux_session_exists(name: str) -> bool: ...  # line 522
def _await_worker_start(name: str) -> None: ...  # line 583
def _tmux_environment(env: Mapping[str, str]) -> list[str]: ...  # line 622 — PARROT_SDD_* + PATH + VIRTUAL_ENV only
def launch(key, *, tmux, detach, sandbox, allowed_domains, no_upstream, claude_args,
           base_env=None, gh_token=True, host="claude") -> int: ...  # lines 645-782
    # env = dict(os.environ if base_env is None else base_env)  line 671; NOTIFY_ clearing 672-674
    # existing-session branch 683-694; non-tmux returns 727-737; Windows refusal 738-739
    # tmux command build 750-776; _require(_run(command, cwd=worktree, env=env)) line 777; detach poll 778-781
def launch_agy_worker(agy_args, *, cwd: Path, initial_prompt: str, base_env=None) -> int: ...  # line 814
def main(argv: Sequence[str] | None = None) -> int: ...  # lines 927-951 (argparse: --in-session, --cwd, --host, --sandbox-allow-domain, --no-gh-token, claude_args REMAINDER)

# packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py
MODE_ENV = "PARROT_SDD_SANDBOX_MODE"  # line 46
def native_command_environment(cwd: Path, environ: Mapping[str, str] | None = None) -> dict[str, str]: ...  # line 690
def launch_worker(argv, *, cwd=None, initial_prompt=None, base_env=None) -> int: ...  # line 1335; env = dict(... base_env) line 1373
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `--env` option | `parse_env_assignments(values, base_env)` | call inside existing try | `launch_cli.py:62` |
| `launch(extra_env=)` non-tmux | `native_claude_sandbox.launch_worker(base_env=...)` | kwarg (merged dict) | `feature_launcher.py:732-737` |
| `launch(extra_env=)` non-tmux google | `launch_agy_worker(base_env=...)` | kwarg (merged dict) | `feature_launcher.py:728-731` |
| tmux handoff | child argv `--env-file` | appended next to `*token_args` | `feature_launcher.py:768` |
| child | `read_env_handoff` → `os.environ.update` | in `main()` after `parse_args` | `feature_launcher.py:937-951` |

### Does NOT Exist (Anti-Hallucination)
- ~~`parrot sdd launch worker --env` / `--env-file`~~ — no env option exists on any launch command today.
- ~~`feature_launcher.parse_env_assignments` / `write_env_handoff` / `read_env_handoff` / `RESERVED_ENV_NAMES`~~ — created by this spec.
- ~~an env allowlist or `--clearenv` in the sandbox~~ — the Bubblewrap wrapper only `--setenv`s fixed names (`worktree_environment.py:510-517`); `_SAFE_ENV` in `agy_permissions.py:92` is an AGY permission-rule set, unrelated.
- ~~`[tool.parrot.sdd] worker_env` / an `sdd/config.json` env block~~ — no persistent worker-env config exists, and this spec adds none (it is the planned follow-up, §8).
- ~~`launch_session(..., extra_env=)`~~ — brief/fix sessions are out of scope.

### Edit Sites (Blueprint Anchors)

Verified against: `32aeb2ed92`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/launch_cli.py` | MODIFY | `@click.option("--no-gh-token", is_flag=True, default=False, help="Do not resolve GH_TOKEN from the host's gh.")` | `launch_cli.py:38` | 1 |
| `packages/ai-parrot/src/parrot/sdd/launch_cli.py` | MODIFY | `            gh_token=not no_gh_token,` | `launch_cli.py:72` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `    gh_token: bool = True,` ⏎ `    host: Literal["claude", "google"] = "claude",` ⏎ `) -> int:` (launch signature; the `host` line alone occurs twice: 656, 886) | `feature_launcher.py:655-657` | 1 (with context) |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `    name = _existing_session(primary, ref)` ⏎ `    if tmux_session_exists(name):` (bare `if` line occurs twice: 512, 683) | `feature_launcher.py:682-683` | 1 (with context) |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `    print(_enable_push_protection(worktree), file=sys.stderr)` | `feature_launcher.py:722` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `            *token_args,` | `feature_launcher.py:768` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `    _require(_run(command, cwd=worktree, env=env))` | `feature_launcher.py:777` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `    parser.add_argument("--no-gh-token", action="store_true", default=False)` | `feature_launcher.py:935` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `AGY_UNATTENDED_ENV = "PARROT_SDD_AGY_UNATTENDED"` (new constants/helpers go above `launch`, near `_tmux_environment`) | `feature_launcher.py:785` | 1 |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | CREATE | — | — | — |
| `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` | MODIFY | `\| Interactive worker \| \`parrot sdd launch worker <FEAT-ID\\|slug> [--tmux] ...` | `claude-native-sandbox.md:78` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Keep `feature_launcher.py` **stdlib-only**. Never import `parrot` at module level there (`python -S` child).
- Snapshot discipline: bare `--env NAME` reads the `base_env` snapshot taken in `launch_cli.worker`
  before `from parrot.flows.dev_loop import feature_launcher`. Never read `os.environ` for it.
- Errors are `LaunchError(2, ...)`. User-facing lines start with `launch-worker:` on stderr. Values
  never appear in a message, log line or exception text. Name-only messages.
- Validate everything before any side effect (worktree ensure, upstream push, push protection,
  tmux). Parsing happens in the CLI before `launch()` runs.
- Tests reuse `test_sdd_launch.py` helpers by import or by copying the small `_primary` and
  `_tmux_runner` shapes. The autouse fixtures (`_no_real_sandbox_probe`, `_no_grace_sleep`) must
  apply to the new file too: copy them, or move them into a `conftest.py` only if the task lists
  that file.
- **Follow-up readiness (`sdd/config.json` worker env).** Keep name validation and
  `is_reserved_env_name` as standalone functions with no CLI coupling, so the follow-up can
  validate a config block with the same rules. Guidance for the follow-up spec, not decided here:
  - Read the block from the primary checkout only, as `load_launch_config` does
    (`native_claude_sandbox.py:822`).
  - `--env` wins over config values for the same name.
  - Config values travel the same paths: non-tmux merge and the tmux handoff.

### Known Risks / Gotchas
- **Legacy (Bubblewrap) mode mounts a private `/tmp`** (`worktree_environment.py:481-482`). A
  `--env` value pointing at a path under `/tmp` (other than the Claude scratch root) is invisible
  to worker commands in `--sandbox legacy`. Document it.
- **Native sandbox write policy.** `SITE_ROOT` or any other path variable outside the writable
  roots is readable but not writable by worker commands. navconfig only reads `SITE_ROOT`, and
  exits on a missing directory (`navconfig/project.py:129-136`). A bad `SITE_ROOT` therefore
  fails inside the worker, not at launch. That is by design (G-scope: no semantic validation).
- **Coder-seat reach** depends on Claude Code passing its environment to the `parrot-sdd-coder`
  stdio MCP server (`.mcp.json` declares no `env` for it), and on each dispatcher copying
  `os.environ` (`dispatchers/codex.py:335`, `gemini.py:333`). AC15 checks the worker Bash path
  only. Record the seat observation in the Completion Note; do not change dispatchers.
- **Stale handoff.** If the tmux child dies before `read_env_handoff` (for example, `python -S`
  fails to start), the 0600 file stays in its 0700 directory under `$XDG_RUNTIME_DIR`. That
  directory is a per-user tmpfs cleared at logout. The detach poll's dead-worker path removes it
  on a best-effort basis. An attached launch cannot (`os.execvp`).
- **Reserved `PYTHON*` variables from the operator shell** still flow in through the `base_env`
  snapshot, as they do today. `PYTHONPATH` is appended after the worktree roots. The new rule
  only forbids *setting* them through `--env`; it does not strip them from the inherited
  environment.
- Windows: `read_env_handoff` relies on `os.getuid` and POSIX modes. It is reachable only through
  the tmux child, and tmux is refused on native Windows (`feature_launcher.py:738-739`). Write the
  handoff only after that check.

### External Dependencies
None (standard library: `tempfile`, `json`, `os`, `stat`, `re`).

---

## Decisions

```yaml
schema_version: 1
document_id: env-vars-sdd-worker-launch
entries:
  - id: worker-env-values-never-on-tmux-command-line
    statement: Variables supplied with `parrot sdd launch worker --env` reach a tmux-launched worker only through a single-use 0600 handoff file that the tmux child validates and deletes; they never appear in tmux argv, tmux -e assignments, or the tmux client environment.
    relation: forbids
    about: [sdd-tooling, dev-loop]
    targets: [sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch, sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#main]
    contradicts: []
    supersedes: []
    rationale: "Process argv is world-readable through /proc on default Linux mounts, tmux keeps -e values in the session environment for its lifetime, and a client environment seeds a new server's global environment for every later session; the launcher already keeps GH_TOKEN off the tmux command line for the same reason."
    rejected_alternatives: ["tmux new-session -e NAME=VALUE", "seed the tmux client environment", "tmux set-environment after session creation"]
  - id: worker-env-cannot-override-launcher-owned-names
    statement: The `--env` option rejects with exit 2 every name the launch chain sets or derives and every interpreter variable that changes which code the worker imports or runs — the PARROT_SDD_ prefix, PYTHONPATH, PYTHONHOME, PYTHONSTARTUP, PYTHONUSERBASE, PYTHONSAFEPATH, CLAUDE_CODE_SHELL_PREFIX, UV_NO_SYNC, PYTHONDONTWRITEBYTECODE, XDG_CACHE_HOME, UV_CACHE_DIR, TIKTOKEN_CACHE_DIR, TMUX and TMUX_PANE.
    relation: forbids
    about: [sdd-tooling, dev-loop]
    targets: [sym:packages/ai-parrot/src/parrot/sdd/launch_cli.py#worker, sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch]
    contradicts: []
    supersedes: []
    rationale: "These are overwritten (silently ignored), are policy markers with dedicated flags (--sandbox), or define the interpreter's import path; operator decisions 2026-12-01 reserve PYTHONPATH, PYTHONHOME, PYTHONSTARTUP, PYTHONUSERBASE and PYTHONSAFEPATH so worker tests always import the worktree's own sources with the shared interpreter's standard library."
    rejected_alternatives: ["allow PYTHONPATH and append it after the worktree roots", "reserve PYTHONPATH only", "allow everything and let the launcher overwrite", "warn instead of refusing"]
```

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:92f9b99a0ef49643bce7a58389c3dfbdc03d0effe883b1d35b9d435176b1a854 evaluation_digest=sha256:fb07530280485739d106b3a6aeb7446c03ee72f75ae2b76de1f99bfd13e17ec2 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:env-vars-sdd-worker-launch#worker-env-values-never-on-tmux-command-line@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch impacts 11 dependent(s): sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_login_pages_browser_mode.py#browser_page, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detach_on_existing_dead_session_reports_it, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_reports_a_signalled_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_reports_a_worker_that_died_while_starting, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_returns_once_the_worker_execs_claude, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_warns_when_start_cannot_be_confirmed, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_enables_push_protection_before_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_no_upstream_skips_stale_base_advisory, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_prints_stale_base_advisory_between_upstream_and_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_push_protection_refusal_is_not_fatal, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_client_and_e_pairs_use_the_pre_import_environment; inferred: sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_advisory_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_launch_detached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_tmux_new_session, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_bad_primary_launch_config_fails_before_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_attaches_without_host_prep, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_refuses_non_tmux_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_with_detach_only_prints_hint, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_foreground_uses_agy_without_claude_launcher_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_snap_refusal_happens_before_host_preparation, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_tmux_child_propagates_host_without_claude_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_invalid_sandbox_mode_is_exit_two, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_brief_uses_existing_worktree_and_slug_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_no_gh_token_reaches_launch_worker_directly, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_non_tmux_passes_worktree_and_worker_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_resolves_from_invocation_dir_not_process_cwd, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_another_repo_is_ignored, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_reattached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_still_refused, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_non_tmux_launch_hands_the_pre_import_environment_to_launch_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_preflight_refusal_happens_before_push_or_tmux, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_sandbox_flag_reaches_non_tmux_child_environment, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_child_receives_no_gh_token, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_launch_enables_push_protection, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_new_session_carries_environment_and_detaches, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_refused_on_windows_or_without_tmux
- `blast-radius` [advisory]; waived_by: not recorded; participants: adr:spec:env-vars-sdd-worker-launch#worker-env-cannot-override-launcher-owned-names@1; scope: sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch; message: sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch impacts 11 dependent(s): sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_login_pages_browser_mode.py#browser_page, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detach_on_existing_dead_session_reports_it, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_reports_a_signalled_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_reports_a_worker_that_died_while_starting, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_returns_once_the_worker_execs_claude, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_warns_when_start_cannot_be_confirmed, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_enables_push_protection_before_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_no_upstream_skips_stale_base_advisory, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_prints_stale_base_advisory_between_upstream_and_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_push_protection_refusal_is_not_fatal, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_client_and_e_pairs_use_the_pre_import_environment; inferred: sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_advisory_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_launch_detached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_tmux_new_session, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_bad_primary_launch_config_fails_before_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_attaches_without_host_prep, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_refuses_non_tmux_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_with_detach_only_prints_hint, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_foreground_uses_agy_without_claude_launcher_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_snap_refusal_happens_before_host_preparation, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_tmux_child_propagates_host_without_claude_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_invalid_sandbox_mode_is_exit_two, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_brief_uses_existing_worktree_and_slug_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_no_gh_token_reaches_launch_worker_directly, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_non_tmux_passes_worktree_and_worker_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_resolves_from_invocation_dir_not_process_cwd, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_another_repo_is_ignored, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_reattached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_still_refused, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_non_tmux_launch_hands_the_pre_import_environment_to_launch_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_preflight_refusal_happens_before_push_or_tmux, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_sandbox_flag_reaches_non_tmux_child_environment, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_child_receives_no_gh_token, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_launch_enables_push_protection, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_new_session_carries_environment_and_detaches, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_refused_on_windows_or_without_tmux

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, sdd-tooling, skills, tools
- Unmapped tags: environment, launcher, sandbox, tmux, worker
- Targets resolved: 3/3
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 3,
    "targets_total": 3,
    "unmapped_tags": [
      "environment",
      "launcher",
      "sandbox",
      "tmux",
      "worker"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:fb07530280485739d106b3a6aeb7446c03ee72f75ae2b76de1f99bfd13e17ec2",
  "exit_code": 0,
  "findings": [
    {
      "blocking": false,
      "fingerprint": "sha256:882b6133d958dc074d3f15e7ad077b1f3bd2819ad9e9ed50fa30fd0039c700d2",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch impacts 11 dependent(s): sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_login_pages_browser_mode.py#browser_page, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detach_on_existing_dead_session_reports_it, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_reports_a_signalled_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_reports_a_worker_that_died_while_starting, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_returns_once_the_worker_execs_claude, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_warns_when_start_cannot_be_confirmed, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_enables_push_protection_before_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_no_upstream_skips_stale_base_advisory, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_prints_stale_base_advisory_between_upstream_and_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_push_protection_refusal_is_not_fatal, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_client_and_e_pairs_use_the_pre_import_environment; inferred: sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_advisory_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_launch_detached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_tmux_new_session, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_bad_primary_launch_config_fails_before_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_attaches_without_host_prep, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_refuses_non_tmux_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_with_detach_only_prints_hint, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_foreground_uses_agy_without_claude_launcher_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_snap_refusal_happens_before_host_preparation, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_tmux_child_propagates_host_without_claude_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_invalid_sandbox_mode_is_exit_two, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_brief_uses_existing_worktree_and_slug_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_no_gh_token_reaches_launch_worker_directly, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_non_tmux_passes_worktree_and_worker_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_resolves_from_invocation_dir_not_process_cwd, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_another_repo_is_ignored, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_reattached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_still_refused, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_non_tmux_launch_hands_the_pre_import_environment_to_launch_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_preflight_refusal_happens_before_push_or_tmux, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_sandbox_flag_reaches_non_tmux_child_environment, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_child_receives_no_gh_token, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_launch_enables_push_protection, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_new_session_carries_environment_and_detaches, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_refused_on_windows_or_without_tmux",
      "participants": [
        {
          "decision_id": "adr:spec:env-vars-sdd-worker-launch#worker-env-values-never-on-tmux-command-line",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch"
      ],
      "waived_by": null
    },
    {
      "blocking": false,
      "fingerprint": "sha256:8b84de6d683926bf8e744d84aa7e77834e89787df28e13b33479dcb9de17bf71",
      "kind": "blast-radius",
      "message": "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch impacts 11 dependent(s): sym:packages/ai-parrot-integrations/tests/integrations/telegram/test_login_pages_browser_mode.py#browser_page, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detach_on_existing_dead_session_reports_it, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_reports_a_signalled_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_reports_a_worker_that_died_while_starting, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_returns_once_the_worker_execs_claude, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_detached_launch_warns_when_start_cannot_be_confirmed, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_enables_push_protection_before_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_no_upstream_skips_stale_base_advisory, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_prints_stale_base_advisory_between_upstream_and_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_push_protection_refusal_is_not_fatal, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_client_and_e_pairs_use_the_pre_import_environment; inferred: sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_advisory_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_launch_detached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#_tmux_new_session, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_bad_primary_launch_config_fails_before_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_attaches_without_host_prep, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_refuses_non_tmux_launch, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_existing_session_with_detach_only_prints_hint, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_foreground_uses_agy_without_claude_launcher_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_snap_refusal_happens_before_host_preparation, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_google_tmux_child_propagates_host_without_claude_options, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_invalid_sandbox_mode_is_exit_two, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_brief_uses_existing_worktree_and_slug_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_no_gh_token_reaches_launch_worker_directly, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_non_tmux_passes_worktree_and_worker_prompt, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_launch_resolves_from_invocation_dir_not_process_cwd, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_another_repo_is_ignored, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_reattached, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_legacy_session_of_this_repo_is_still_refused, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_non_tmux_launch_hands_the_pre_import_environment_to_launch_worker, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_preflight_refusal_happens_before_push_or_tmux, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_sandbox_flag_reaches_non_tmux_child_environment, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_child_receives_no_gh_token, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_launch_enables_push_protection, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_new_session_carries_environment_and_detaches, sym:packages/ai-parrot/tests/sdd/test_sdd_launch.py#test_tmux_refused_on_windows_or_without_tmux",
      "participants": [
        {
          "decision_id": "adr:spec:env-vars-sdd-worker-launch#worker-env-cannot-override-launcher-owned-names",
          "revision": 1
        }
      ],
      "rule_version": 1,
      "scope": [
        "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#launch"
      ],
      "waived_by": null
    }
  ],
  "input_digest": "sha256:92f9b99a0ef49643bce7a58389c3dfbdc03d0effe883b1d35b9d435176b1a854",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:a10e9cdec4a389055b336613496fd0b71d00df7b6260f32037db367dbb88c126",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Should `PYTHONPATH` be settable through `--env`? — *Owner: Jesus Lara*: No. Reserved (exit 2), operator decision 2026-12-01 (§2 reserved table, AC3, decision `worker-env-cannot-override-launcher-owned-names`).
- [x] How do values reach a tmux worker? — *Owner: spec author*: A single-use 0600 handoff file, never tmux `-e`. Rationale in §2 and decision `worker-env-values-never-on-tmux-command-line`.
- [x] `--env` on reattach to a live session? — *Owner: spec author*: Warn and ignore; attach behavior unchanged (AC9).
- [x] Should other interpreter-path variables (`PYTHONHOME`, `PYTHONSTARTUP`, `PYTHONUSERBASE`, `PYTHONSAFEPATH`) join the reserved set alongside `PYTHONPATH`? — *Owner: Jesus Lara*: Yes, operator decision 2026-12-01 (§2 reserved table, M1 skeleton, AC3, decision `worker-env-cannot-override-launcher-owned-names`).
- [x] Is a persistent per-repository worker env wanted as a follow-up? — *Owner: Jesus Lara*: Yes, declared in `sdd/config.json`, operator decision 2026-12-01. It is a separate follow-up feature, not this spec (§1 Non-Goals; follow-up readiness in §7).

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: skipped (no accepted exploration document: the spec was seeded from
> inline notes, with no brainstorm/proposal and no intake run)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` — update: add `[--env NAME[=VALUE]]...` to
    the "Interactive worker" row of *Supported launch paths*, and a new subsection "Worker
    environment variables (`--env`)" covering the forms, the reserved names (with the `PYTHON*`
    interpreter variables and the reason), names-only output, the tmux handoff file, reattach behavior, and the
    legacy-`/tmp` and coder-seat caveats.
- **API modules**:
  - `parrot.flows.dev_loop.feature_launcher`
  - `parrot.sdd.launch_cli`

---

## Worktree Strategy

- **Isolation**: one feature worktree for this spec; the `sdd-coder` engine gives each task its own sub-worktree.
- **Module dependency graph**: M2 → M1 (M2 calls `feature_launcher.parse_env_assignments` and
  passes `launch(..., extra_env=)`, both created by M1). M3 has no code edge and can run
  concurrently with M1/M2.
- **Shared files**: `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` (M1 creates it, M2 adds
  CLI cases). M2 already depends on M1, so they serialize.
- **Exclusive resources**: none (no lockfile, migration or native rebuild).
- **Cross-feature dependencies**: none.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-01 | Jesus Lara / Claude | Initial draft from inline notes; `PYTHONPATH` reserved per operator |
| 0.2 | 2026-12-01 | Jesus Lara / Claude | §8 resolved: `PYTHONHOME`/`PYTHONSTARTUP`/`PYTHONUSERBASE`/`PYTHONSAFEPATH` reserved; `sdd/config.json` worker env confirmed as a follow-up feature |
