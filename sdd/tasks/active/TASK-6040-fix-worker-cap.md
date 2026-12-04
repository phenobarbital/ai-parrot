# TASK-6040: `fix_max_workers` and `parrot sdd launch workers`

**Feature**: FEAT-965 — /sdd-brief and /sdd-fix build through sdd-worker + sdd-coder seats
**Spec**: `sdd/specs/sdd-brief-worker-coder.spec.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4 (`fix-worker-cap`), Goal G5, AC6/AC7. One `/sdd-fix` run starts at most `fix_max_workers`
workers (a `sdd/config.json` key, default 3). Before claiming each delegated group the command asks
`parrot sdd launch workers --json` how many this repository already runs. The cap counts every live worker
of the repository (feature and brief workers alike), because they compete for the same seats.

---

## Scope

**Ladder**: R7 · reuses `tmux_session_exists` (`feature_launcher.py:715`), `_session_path` (`:688`), `_dead_worker_status` (`:732`), `_run` (`:249`), `SddConfig` (`config.py:48`), the `launch` group (`launch_cli.py:26`) · est. ~55 LOC

- Add `SddConfig.fix_max_workers: int = Field(default=3, ge=1)`.
- Add `live_worker_sessions(primary)` to `feature_launcher.py`.
- Add the `parrot sdd launch workers [--json]` command.
- Tests.

**NOT in scope**: enforcing the cap (that is the `/sdd-fix` prompt, TASK-6044); starting or stopping sessions — this command is read-only.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/config.py` | MODIFY | `fix_max_workers` field |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | MODIFY | `live_worker_sessions` |
| `packages/ai-parrot/src/parrot/sdd/launch_cli.py` | MODIFY | `workers` command |
| `packages/ai-parrot/tests/sdd/test_config.py` | MODIFY | default and bounds |
| `packages/ai-parrot/tests/sdd/test_sdd_launch.py` | MODIFY | session filtering + JSON shape |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop import feature_launcher   # verified: launch_cli.py:67 — import INSIDE the command body (after any env snapshot)
from parrot.sdd.config import SddConfigError, load_sdd_config   # verified: config.py:21, :303
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/config.py
class SddConfigError(ValueError):                                     # line 21
class SddConfig(BaseModel):                                           # line 48 — model_config = ConfigDict(extra="forbid")
    procedure: ProcedureSettings | None = None                        # line 68  (Field is already imported — used at line 35)
def default_sdd_config() -> SddConfig:                                # line 121
def load_sdd_config(root: Path | None = None) -> SddConfig:          # line 303

# packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py
class LaunchError(Exception):                                         # line 59 — has .exit_code
def _run(argv: Sequence[str], *, cwd: Path, env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[str]:  # line 249; raises LaunchError on OSError
def _invocation_dir() -> Path:                                        # line 279
def resolve_primary_checkout(cwd: Path) -> Path:                      # line 424
def _session_path(name: str) -> Path | None:                          # line 688
def tmux_session_exists(name: str) -> bool:                           # line 715 — `shutil.which("tmux") is None` ⇒ False
def _dead_worker_status(name: str) -> str | None:                     # line 732 — None for a live pane or a missing session
# line 725: "# A detached launch polls the new pane until the launcher process has exec'ed into claude (the"

# packages/ai-parrot/src/parrot/sdd/launch_cli.py
@click.group(name="launch")
def launch() -> None:                                                 # lines 26-27
@launch.command("fix", context_settings=_PASSTHROUGH, add_help_option=False)   # line 114
    _session(ctx, ["/sdd-fix", *rest], host=host)                     # line 120 (last line of file)

# packages/ai-parrot/tests/sdd/test_config.py:43
def test_defaults_match_today() -> None:
# packages/ai-parrot/tests/sdd/test_sdd_launch.py:1448
def test_launch_help_lists_three_verbs() -> None:
```

### Does NOT Exist
- ~~a concurrency / max-workers setting anywhere in `feature_launcher.py` or `SddConfig`~~ — added here
- ~~`parrot sdd launch workers`~~ — added here
- ~~a `--max-workers` flag on `/sdd-fix`~~ — decided: config key only
- ~~a helper that lists tmux sessions~~ — `tmux_session_exists` checks one name only

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/config.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/launch_cli.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_config.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_sdd_launch.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#SddConfig",
    "sym:packages/ai-parrot/src/parrot/sdd/config.py#load_sdd_config",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_run",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_session_path",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_dead_worker_status",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#resolve_primary_checkout",
    "sym:packages/ai-parrot/src/parrot/sdd/launch_cli.py#launch"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- `launch_cli.py` imports only `click` at module level ("light"); import `feature_launcher` and `parrot.sdd.config` inside the command.
- Read-only: `live_worker_sessions` runs `tmux list-sessions` and display queries only — never `kill-session`, `new-session`.
- No tmux, no tmux server, or any `LaunchError` ⇒ `[]` (never raise).
- A session counts only when its start directory is inside `primary` — the tmux server is shared across the user's repositories.
- `default_sdd_config()` gains the field automatically; new repos get `"fix_max_workers": 3` from `write_default_config` — expected.

---

## Implementation Blueprint

### Steps (in order)
1. Add the config field — *why*: AC6.
2. Add `live_worker_sessions` after `tmux_session_exists` — *why*: reuses the same seam (`_run`) the tests already stub.
3. Add the `workers` command at the end of `launch_cli.py` — *why*: AC7.
4. Tests.

### `packages/ai-parrot/src/parrot/sdd/config.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    procedure: ProcedureSettings | None = None' config.py)
# AFTER — insert below `    procedure: ProcedureSettings | None = None` (line 68):
    #: FEAT-965 — most workers one /sdd-fix run may leave running (counts every live worker of the repository).
    fix_max_workers: int = Field(default=3, ge=1)
```

### `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c "# A detached launch polls the new pane" feature_launcher.py)
# BEFORE — insert above that comment line (725), i.e. right after tmux_session_exists:
def live_worker_sessions(primary: Path) -> list[str]:
    """Names (sorted) of this repository's live worker tmux sessions (FEAT-965).

    A session counts when its name starts with ``sdd-``, its start directory is inside ``primary``
    (``_session_path``) and its pane is not dead (``_dead_worker_status``). No tmux, or no server ⇒ ``[]``.
    Read-only.

    Args:
        primary: The repository's primary checkout.

    Returns:
        Sorted session names.
    """
    if shutil.which("tmux") is None:
        return []
    try:
        result = _run(["tmux", "list-sessions", "-F", "#{session_name}"], cwd=Path.cwd())
    except LaunchError:
        return []
    if result.returncode != 0:
        return []
    # FILL IN: filter names (prefix "sdd-"; _session_path inside primary.resolve(); _dead_worker_status(name) is None)
    #          and return them sorted — bounded by test_live_worker_sessions_filters_repo_and_dead
    ...
```

### `packages/ai-parrot/src/parrot/sdd/launch_cli.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    _session(ctx, \["/sdd-fix", \*rest\], host=host)' launch_cli.py)
# AFTER — append below the last line (120), separated by two blank lines:
@launch.command("workers")
@click.option("--json", "as_json", is_flag=True, default=False, help="Print the result as JSON.")
@click.pass_context
def workers(ctx: click.Context, as_json: bool) -> None:
    """Print this repository's live workers and the remaining /sdd-fix capacity (read-only)."""
    from parrot.flows.dev_loop import feature_launcher  # noqa: PLC0415
    from parrot.sdd.config import SddConfigError, load_sdd_config  # noqa: PLC0415

    try:
        primary = feature_launcher.resolve_primary_checkout(feature_launcher._invocation_dir())
        cap = load_sdd_config(primary).fix_max_workers
    except feature_launcher.LaunchError as exc:
        click.echo(f"launch: {exc}", err=True)
        ctx.exit(exc.exit_code)
    except SddConfigError as exc:
        click.echo(f"launch: {exc}", err=True)
        ctx.exit(2)
    live = feature_launcher.live_worker_sessions(primary)
    payload = {"live": live, "cap": cap, "available": max(cap - len(live), 0)}
    # FILL IN: as_json → click.echo(json.dumps(payload)); otherwise one human line per session plus
    #          "<available>/<cap> worker slot(s) free" — bounded by AC7 (add `import json` at the top: stdlib only)
```
**Why**: `json` is stdlib and keeps the module light; config errors are a CLI-boundary report, not a traceback.

### `packages/ai-parrot/tests/sdd/test_config.py` (MODIFY)
```python
# APPEND:
def test_fix_max_workers_default_and_bounds() -> None:
    """FEAT-965: default 3; values below 1 are rejected."""
    assert SddConfig().fix_max_workers == 3
    assert SddConfig(fix_max_workers=5).fix_max_workers == 5
    with pytest.raises(ValidationError):
        SddConfig(fix_max_workers=0)
```

### `packages/ai-parrot/tests/sdd/test_sdd_launch.py` (MODIFY)
```python
# APPEND (stub feature_launcher._run / shutil.which with monkeypatch, as the module's other tests do — no real tmux):
def test_live_worker_sessions_filters_repo_and_dead(tmp_path, monkeypatch) -> None: ...   # FILL IN — foreign-repo and dead-pane sessions excluded; no tmux -> []
def test_launch_workers_json_shape(tmp_path, monkeypatch) -> None: ...                    # FILL IN — live/cap/available, available never negative
```

### FILL IN checklist
- [ ] `live_worker_sessions` filter.
- [ ] `workers` output branches (+ `import json`).
- [ ] Two launch tests.

---

## Acceptance Criteria

- [ ] `sdd/config.json` accepts `fix_max_workers`; absent ⇒ 3; below 1 rejected (spec AC6).
- [ ] `parrot sdd launch workers --json` prints `live`, `cap`, `available` and never starts or stops anything (spec AC7).
- [ ] `parrot sdd launch --help` still lists `worker`, `brief`, `fix` (and now `workers`).
- [ ] `ruff check` clean on the three source files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_config.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch.py -q`
- `pytest tests/sdd/test_launch_worker.py -q`

---

## Test Specification

See the blueprint test blocks.

---

## Agent Instructions

1. Work in the feature worktree; never on `dev`. Run pytest with `PYTHONPATH=packages/ai-parrot/src`.
2. Mark `in-progress` in the per-spec index, implement from the blueprint, commit only the listed files, close with `parrot sdd task close TASK-6040 sdd-brief-worker-coder verified`, fill in the Completion Note.

---

## Completion Note

NOT MERGED (sdd-worker run, 2026-12-04). A reviewed delivery is kept on branch `rescue/FEAT-965-TASK-6040` (commit
684f414b5e, gpt-5.6-terra, attempt 3). In the sandbox: `test_config.py` 45 passed, 1 skipped; `test_sdd_launch.py` 117
passed; `test_launch_worker.py` 32 passed, 1 failed. The failure is environmental (`issue:2baf30373588`) and fails the
engine's task validation gate. The task is classified `complex`, so the orchestrator did not take it over. From a host
session: merge that branch, run the three validation commands, then close the task. One residual lint finding:
`test_sdd_launch.py:63` ASYNC221.
