# TASK-6060: google_coding preflight, unattended environment and agy-native sdd-coder prompt

**Feature**: FEAT-966 — Antigravity Agent as an sdd-coder Seat & Live E2E Verification
**Spec**: `sdd/specs/antigravity-agent-sdd-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 4, first half (G2, G7, AC-4, AC-7). `GoogleCodingDispatcher` spawns `agy --dangerously-skip-permissions`
without checking that the managed permission hook is installed **in the attempt checkout**, without refusing the
community snap, without `PARROT_SDD_AGY_UNATTENDED=1`, and with the Claude-worded `sdd-coder` prompt. This task
closes those four gaps. Usage and terminal telemetry are TASK-6061 (same file, runs after this one).

---

## Scope

**Ladder**: R7 (M4 part 1) · reuses `require_official_agy` (`feature_launcher.py:368`), `_require_agy_hooks` (`:1125`), `agy_environment` (`:1069`) · est. 55 LOC

- Add `GoogleCodingDispatcher._preflight_agy(cwd, profile)` and call it in `dispatch()` before `_materialize_json_schema`.
- Build the child environment in `_create_process` with `agy_environment({**os.environ, **env}, unattended=True)`.
- Add the keyword-only `host` parameter to `load_subagent_definition`; `_build_agy_prompt` passes `host="google"`
  when `profile.subagent == "sdd-coder"`.
- Create `test_antigravity_review_guards.py` with the preflight tests; adapt `test_google_coding_dispatcher.py`
  so its dispatch tests run against a checkout that has the hook (they must not bypass the preflight).

**NOT in scope**: `set_event_registry_resolver`, `_emit_usage_event`, `_emit_attempt_telemetry`, codec wiring
(TASK-6061). The roster's snap refusal (TASK-6068). Any change to `feature_launcher.py` — its helpers are
imported unchanged (spec §1 Non-Goals). The live-gate guard tests (TASK-6062 appends them to the guards file).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py` | MODIFY | `_preflight_agy`, call site, unattended env, prompt host |
| `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py` | MODIFY | `host` keyword on `load_subagent_definition` |
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py` | CREATE | Preflight tests |
| `packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py` | MODIFY | Hook-bearing checkout for dispatch tests; env + prompt tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.flows.dev_loop.dispatchers._shared import DispatchExecutionError   # already imported in google_coding.py:33-43
from parrot.flows.dev_loop.models import GoogleCodingDispatchProfile           # already imported in google_coding.py:46-53
# LAZY — inside the method bodies only (keeps the module import light):
from parrot.flows.dev_loop.feature_launcher import (                           # feature_launcher.py
    LaunchError, require_official_agy, _require_agy_hooks, agy_environment,    # :368, :1125, :1069
)
```

### Existing Signatures to Use
```python
# dispatchers/google_coding.py
class GoogleCodingDispatcher:                                                  # :264
    self.resolved_bin: str          # shutil.which(agy_bin) or agy_bin (:291-292)
    async def dispatch(self, *, brief, profile, output_model, run_id, node_id, cwd, session_host=None, labels=None) -> T  # :338
        # inside `async with self._semaphore:` → `try:` → first statement:
        #     schema_path = self._materialize_json_schema(output_model, cwd)     (:398)
        # the process is created at :415 with env={"PARROT_EXPERIENCE_SESSION": attempt_uid}
    def _build_agy_prompt(self, profile, brief, output_model, *, cwd: str = "") -> str   # :548 — body = load_subagent_definition(profile.subagent)
    async def _create_process(self, command, cwd, env=None) -> Any                        # :629
        # today: extra["env"] = {**os.environ, **env} only when env is not None

# feature_launcher.py
def require_official_agy(agy: Path) -> None            # raises LaunchError(2, msg naming OFFICIAL_AGY_INSTALL)  :368
def _require_agy_hooks(checkout: Path) -> None         # raises LaunchError(2, msg naming the checkout + remedy) :1125
def agy_environment(base_env, *, unattended: bool) -> dict[str, str]  # unattended → PARROT_SDD_AGY_UNATTENDED=1 + Bubblewrap backend :1069
class LaunchError(Exception): exit_code               # message via str(exc)

# _subagent_defs.py
def load_subagent_definition(name: str) -> str:        # :91 — validates name in _VALID_NAMES (:49);
    # core-only → files("parrot.flows.dev_loop")/"_subagent_data"/f"{name}.md";
    # else → files("parrot.sdd")/"_assets"/"claude"/"agents"/f"{name}.md"; returns _strip_frontmatter(text)

# Antigravity prompt asset (YAML frontmatter present):
#   packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md

# installer constants used by _require_agy_hooks (parrot/sdd/installer.py):
#   AGY_HOOKS_PATH = Path(".agents/hooks.json") :669; AGY_HOOK_NAME = "parrot-sdd-permissions" :670
#   _AGY_MATCHER = "run_command|write_file|edit_file" :671; _AGY_LAUNCHER = "scripts/sdd/agy_hook.sh" :674
#   launcher form = the hook command contains "scripts/sdd/agy_hook.sh" AND <checkout>/scripts/sdd/agy_hook.sh is a file

# tests/flows/dev_loop/test_google_coding_dispatcher.py
#   autouse `_patch_worktree_base` (:62) sets WORKTREE_BASE_PATH=tmp_path; `brief` (:71) → worktree_path=tmp_path;
#   dispatch tests pass cwd=brief.worktree_path; `test_concurrent_schemas_use_distinct_dirs` asserts tmp_path is EMPTY (:639)
```

### Does NOT Exist
- ~~`GoogleCodingDispatcher._preflight_agy`~~ — added by this task
- ~~`PARROT_SDD_AGY_UNATTENDED` handling in `google_coding.py`~~ — only in `feature_launcher.py` today
- ~~`load_subagent_definition(name, host=...)`~~ — added by this task
- ~~an `agy_checkout` fixture in `conftest.py`~~ — do NOT add one there (shared conftest); define it in the test files

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py#GoogleCodingDispatcher.dispatch",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py#GoogleCodingDispatcher._create_process",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py#GoogleCodingDispatcher._build_agy_prompt",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py#load_subagent_definition",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#require_official_agy",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#_require_agy_hooks",
    "sym:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py#agy_environment"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Fail closed **before any process starts** (AC-4). The check runs against `cwd`, never the main checkout: a valid
  hook elsewhere does not satisfy it.
- Order: (1) `require_official_agy(Path(self.resolved_bin))` always; (2) `_require_agy_hooks(Path(cwd))` when
  `profile.dangerously_skip_permissions`. `LaunchError` → `DispatchExecutionError(f"{exc}")` raised `from exc`
  (the message already names the checkout and the remedy). Publish a `dispatch.failed` event first, like the
  existing `FileNotFoundError` branch does.
- `agy_environment` also strips Claude-native sandbox markers and forces Bubblewrap: that is the intended unattended
  environment (docs/sdd/AGY.md §4). `PARROT_EXPERIENCE_SESSION` must still reach the child — assert it in the test.
- `host="claude"` default keeps every existing caller byte-identical (AC: no breaking change).

---

## Implementation Blueprint

### Steps (in order)
1. Add `host` to `load_subagent_definition` — *why*: the prompt switch needs it and it is independent.
2. Add `_preflight_agy` and call it as the first statement of the `try:` that today starts with
   `schema_path = self._materialize_json_schema(...)` — *why*: nothing (schema dir, process) may exist on refusal.
3. Change `_create_process` env handling — *why*: AC-7; every spawn path goes through it.
4. Pass `host="google"` in `_build_agy_prompt` for `sdd-coder`.
5. Tests: create the guards file; in `test_google_coding_dispatcher.py` add an `agy_checkout` fixture and make
   `brief` depend on it, so every dispatch test's `cwd` carries the hook; leave
   `test_concurrent_schemas_use_distinct_dirs` (asserts an empty `tmp_path`) untouched.

### `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def load_subagent_definition(name: str) -> str:' _subagent_defs.py)
# REPLACE the signature line (verified: _subagent_defs.py:91) and extend the body
def load_subagent_definition(name: str, *, host: Literal["claude", "google"] = "claude") -> str:
    # docstring: add `host` to Args — "'google' reads the packaged Antigravity prompt
    #   parrot/sdd/_assets/agents/agents/<name>/agent.md; FileNotFoundError when that host has no prompt."
    ...  # existing _VALID_NAMES check unchanged
    if host == "google":
        target = files("parrot.sdd") / "_assets" / "agents" / "agents" / name / "agent.md"
        if not target.is_file():
            raise FileNotFoundError(f"no Antigravity prompt is packaged for subagent {name!r}")
        return _strip_frontmatter(target.read_text(encoding="utf-8"))
    # FILL IN: keep the existing claude-host branches exactly as they are
```
Add `Literal` to the module's `typing` import.

### `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    async def _create_process(' dispatchers/google_coding.py)
# INSERT — new method directly above `    async def _create_process(` (verified: google_coding.py:629)
    def _preflight_agy(self, cwd: str, profile: GoogleCodingDispatchProfile) -> None:
        """Fail closed BEFORE any agy process starts (FEAT-966 AC-4).

        Order: (1) ``require_official_agy`` on the resolved binary — always; (2) ``_require_agy_hooks(cwd)`` when
        ``profile.dangerously_skip_permissions``. A valid hook in the main checkout does not satisfy this for a
        different ``cwd``.

        Raises:
            DispatchExecutionError: carrying the launcher's message (checkout path + remedy).
        """
        from pathlib import Path  # noqa: PLC0415

        from parrot.flows.dev_loop.feature_launcher import (  # noqa: PLC0415 — keep the import lazy
            LaunchError,
            _require_agy_hooks,
            require_official_agy,
        )

        try:
            require_official_agy(Path(self.resolved_bin))
            if profile.dangerously_skip_permissions:
                _require_agy_hooks(Path(cwd))
        except LaunchError as exc:
            raise DispatchExecutionError(str(exc)) from exc

# REPLACE inside _create_process — the two lines
#         if env is not None:
#             extra["env"] = {**os.environ, **env}
# with
        from parrot.flows.dev_loop.feature_launcher import agy_environment  # noqa: PLC0415

        extra["env"] = agy_environment({**os.environ, **(env or {})}, unattended=True)

# occurrences: 1 — the first statement of the try: inside `async with self._semaphore:` in dispatch()
#   (`                schema_path = self._materialize_json_schema(output_model, cwd)`, google_coding.py:398)
# INSERT above it:
                try:
                    self._preflight_agy(cwd, profile)
                except DispatchExecutionError as exc:
                    # FILL IN: await self._publish_event(stream_key, kind="dispatch.failed", ...) with
                    #   error_class "AgyPreflightError" and error_message str(exc), then re-raise — bounded by AC-4
                    raise

# in _build_agy_prompt (google_coding.py:548) REPLACE
#         body = load_subagent_definition(profile.subagent)
# with
        host = "google" if profile.subagent == "sdd-coder" else "claude"
        body = load_subagent_definition(profile.subagent, host=host)
```
**Why**: all four changes are fixed by the spec M4 skeleton; `feature_launcher` stays a lazy import.

### `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py` (CREATE)
```python
"""FEAT-966 guards: agy preflight (this task); live opt-in guards are appended by TASK-6062."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from parrot.flows.dev_loop import DispatchExecutionError, GoogleCodingDispatchProfile, GoogleCodingDispatcher


def _install_hook(root: Path, *, matcher: str = "run_command|write_file|edit_file", script: bool = True) -> None:
    """Write the managed agy hook in launcher form under ``root``."""
    hooks = {"parrot-sdd-permissions": {"PreToolUse": [{"matcher": matcher, "hooks": [
        {"type": "command", "command": "sh scripts/sdd/agy_hook.sh"}]}]}}
    (root / ".agents").mkdir(parents=True, exist_ok=True)
    (root / ".agents" / "hooks.json").write_text(json.dumps(hooks), encoding="utf-8")
    if script:
        (root / "scripts" / "sdd").mkdir(parents=True, exist_ok=True)
        (root / "scripts" / "sdd" / "agy_hook.sh").write_text("#!/bin/sh\n", encoding="utf-8")


def test_preflight_missing_hook_no_process(tmp_path: Path, monkeypatch) -> None:
    """Absent hook in cwd -> DispatchExecutionError, _create_process never called."""
    # FILL IN: build a GoogleCodingDispatcher, patch _create_process to record calls, call _preflight_agy (and,
    #   for one case, dispatch()) with cwd=tmp_path -> raises; no call recorded


def test_preflight_stale_hook_no_process(tmp_path: Path) -> None: ...          # FILL IN: matcher="run_command"
def test_preflight_unrunnable_hook_no_process(tmp_path: Path) -> None: ...     # FILL IN: script=False
def test_main_checkout_hook_does_not_mask_attempt(tmp_path: Path) -> None: ...  # FILL IN: valid hook in tmp_path/"main", none in tmp_path/"attempt"
def test_preflight_refuses_snap(tmp_path: Path) -> None: ...                   # FILL IN: resolved_bin under a path whose text wrapper says "snap run"; message names the official install
```

### `packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py` (MODIFY)
```python
# AFTER the autouse `_patch_worktree_base` fixture (verified: test_google_coding_dispatcher.py:62)
@pytest.fixture
def agy_checkout(_patch_worktree_base: Path) -> Path:
    """tmp_path with .agents/hooks.json + scripts/sdd/agy_hook.sh in the 'launcher' form."""
    # FILL IN: same content as _install_hook in test_antigravity_review_guards.py (copy, do not import a test module)
    return _patch_worktree_base

# CHANGE the `brief` fixture signature to `def brief(agy_checkout) -> ResearchOutput:` and use
#   worktree_path=str(agy_checkout) — every dispatch test then runs against a hook-bearing cwd.
# FILL IN: check test_schema_file_is_inside_cwd_and_cleaned_up (:579-599, it passes its own cwd) and give that
#   cwd the hook too; do NOT patch _preflight_agy away anywhere (spec §7 Known Risks)

def test_unattended_env_set(dispatcher, monkeypatch, tmp_path) -> None: ...
    # FILL IN: capture kwargs of asyncio.create_subprocess_exec via _create_process(env={"PARROT_EXPERIENCE_SESSION": "x"});
    #   env["PARROT_SDD_AGY_UNATTENDED"] == "1" and env["PARROT_EXPERIENCE_SESSION"] == "x"

def test_sdd_coder_prompt_is_agy_native(dispatcher, brief) -> None: ...
    # FILL IN: _build_agy_prompt(GoogleCodingDispatchProfile(subagent="sdd-coder"), brief, DevelopmentOutput)
    #   contains the body of load_subagent_definition("sdd-coder", host="google") and differs from the claude body
```

### FILL IN checklist
- [ ] `dispatch()` preflight failure event — bounded by AC-4
- [ ] `_subagent_defs.py` — claude branches unchanged
- [ ] five guard tests, `agy_checkout`, `brief` change, two dispatcher tests — bounded by AC-4, AC-7

---

## Acceptance Criteria

- [ ] AC-4: no `agy` process starts when the hook in the attempt checkout is absent, stale or unrunnable, or when
      `agy` is the snap; the error names the checkout and the remedy
- [ ] AC-7: the child environment carries `PARROT_SDD_AGY_UNATTENDED=1`; the `sdd-coder` prompt is the Antigravity one
- [ ] Every existing test in `test_google_coding_dispatcher.py` passes without bypassing the preflight
- [ ] `load_subagent_definition(name)` (no `host`) is unchanged for every existing caller
- [ ] `ruff check` clean

---

## Validation Commands

- `pytest packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py -q`

---

## Test Specification

See the blueprint: five preflight tests in the guards file; `test_unattended_env_set` and
`test_sdd_coder_prompt_is_agy_native` in `test_google_coding_dispatcher.py`.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug antigravity-agent-sdd-coder --feature-id FEAT-966`).
2. Verify the Codebase Contract before writing code.
3. Implement from the blueprint, complete every `# FILL IN:`, never change a fixed signature or path.
4. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`; commit only the listed files.
5. Close with `parrot sdd task close TASK-6060 antigravity-agent-sdd-coder verified` and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6060
- Feature: antigravity-agent-sdd-coder
- Implementation SHA: e40a9cbb564af7626e041bbc20f8b6b589fbb3ff
- Closed at (UTC): 2026-12-04T20:49:46+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 2 (attempt 1 on gpt-5.6-luna failed output validation) · Duration: 821.0s · Tokens: n/a |
