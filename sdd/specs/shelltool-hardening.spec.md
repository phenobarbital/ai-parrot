---
# SDD flow type and base branch (FEAT-145).
# - type: feature  (default)  → base_branch: dev (or any non-main branch)
# - type: hotfix              → base_branch MUST be: main
type: feature
base_branch: dev
---

# Feature Specification: ShellTool Hardening — rtk Integration with Anti-Bypass Guard

**Feature ID**: FEAT-935
**Date**: 2026-07-27
**Author**: Jesus Lara (with Claude)
**Status**: approved (rev 0.3, 2026-12-02)
**Target version**: next minor
**Brainstorm**: `sdd/proposals/shelltool-hardening.brainstorm.md` (Recommended Option: B)

> **Origin**: capability `shell-rtk-integration` split out of
> `sdd/proposals/sandbox-hardening.brainstorm.md` by user decision
> (2026-07-27). The persistent REPL worker stays in that document; this
> spec covers **only** the `ShellTool` surface.

> **Rev 0.2 (2026-12-02)**: rtk is a requirement of the parrot environment
> (the SDD flow already runs it), so this feature provisions it through the
> parrot installer and `ShellTool` reuses it. The repo script
> `scripts/install-rtk.sh` is dropped: since the parrot installer (FEAT-633)
> nothing is copied into `scripts/`; helpers run from the parrot environment.

---

## 1. Motivation & Business Requirements

### Problem Statement

`ShellTool` (`packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py`)
executes development commands whose stdout is returned **verbatim** to the
LLM. Routine commands — `pytest`, `npm install`, builds, linters — produce
thousands of tokens of output of which the agent uses a fraction: the final
summary, the error lines, the exit code. That volume inflates context,
makes every turn more expensive, and buries the signal.

The ecosystem has already validated the solution: **RTK** (`rtk-ai/rtk`,
Apache-2.0, Rust) demonstrates 60–90% reductions on known development
command output, with a `tee` mechanism that preserves full output when the
command fails (prior analysis in
`sdd/proposals/brainstorm-tool-result-compression.md:37-67`). RTK is a
**binary crate**, not a linkable library: the correct integration is
invoking it as a command prefix (`rtk test pytest ...`), not via FFI.

**The security requirement that shapes everything**: `rtk <any-command>`
is a **universal execution wrapper**. The `ShellTool` sanitizer validates
the **base command** against an allowlist (`_check_command_access`,
`parrot/security/command_sanitizer.py:827-856`) — if `rtk` entered that
allowlist, the sanitizer would validate `rtk` and **never see what rtk is
about to execute**. A single prefix would nullify the entire allowlist,
including per-pipe-segment validation (`_check_pipe_segments`, `:858-885`).

The current code order is correct and is the basis of the solution:
`assert_command_safe()` validates the original command at `tool.py:146`
(command mode) and `:254` (plan mode), **before**
`_make_action_from_cmdobj` (`:167-198`) builds the action. Inserting the
prefix after validation guarantees the sanitizer always sees the real
command.

### Goals

- **G1 (S1)** — rtk is a hard dependency, on by default, no escape hatch:
  `ShellTool.__init__` fails if the `rtk` binary is unavailable. No flag
  disables wrapping. Never a silent passthrough.
- **G2 (S2)** — The failure surfaces at init, not on the first command:
  probe via the shared resolver `parrot.self_.rtk.resolve_rtk()` (managed
  → recorded → PATH, rev 0.2) + version check in the constructor.
- **G3 (S3)** — Minimum version verified at init: fail below the pinned
  minimum; **warn** (not fail) on newer untested versions.
- **G4 (S4)** — Known-command map only: commands present in a maintained
  `command → rtk subcommand` map are wrapped; everything else runs
  unwrapped. No universal `rtk proxy`.
- **G5 (S5, refined 2026-07-27)** — Debugging fidelity on failure: on
  exit ≠ 0 the agent receives rtk's failure output **plus the tee-file
  pointer** to the complete unfiltered output
  (`~/.local/share/rtk/tee/...`), which the agent can read on demand.
  *Rev 0.3 (verified against rtk 0.48.0)*: under a `sandbox_dir` policy
  the tee file is written inside the sandbox (`RTK_TEE_DIR`, §8) so the
  agent can read it; and when rtk drops all output of a failing command
  (seen with `rtk pytest` / `rtk ruff` on usage errors), `ShellTool` says
  so explicitly instead of returning an empty result.
- **G6 (S6)** — `rtk` is rejected as input: it never enters any default
  allowlist and the core sanitizer **denies** it explicitly as an
  agent/user-written command. Only the tool adds the prefix, after
  validation. No strip-and-revalidate.
- **G7 (S7)** — Prefix-pure rewrite: the transformation is strictly
  `cmd` → `<rtk> <subcmd> cmd`, where `<rtk>` is the absolute path the
  resolver returned (rev 0.2: a managed rtk is not on PATH). Never a
  rewrite that could reintroduce something the sanitizer rejected.
- **G8 (S8)** — Output contract intact: `_result_to_dict()`
  (`tool.py:200-212`) keeps its shape; wrapping is transparent except for
  added metadata (`rtk_wrapped`).
- **G9 (rev 0.2)** — rtk is provisioned by the parrot environment, never by
  a repo script, following the uv policy (brief `installer-uv-shadowing`):
  the `--global` bootstrap uses an in-range system rtk and records its path,
  otherwise it installs the pinned, checksum-verified release into
  `$PARROT_HOME/libexec/` (never on PATH; the user's own rtk is never
  modified); `parrot self add rtk` repairs or updates it with the same
  policy; `parrot self doctor` reports it. One shared resolver,
  `parrot.self_.rtk.resolve_rtk()`, answers "which rtk" for the runtime.

### Non-Goals (explicitly out of scope)

- The persistent REPL worker (`sandbox-hardening.brainstorm.md`) — zero
  shared files; parallel feature.
- rtk integration with `ClaudeAgentClient` (`rtk init` in the `claude`
  CLI sub-agent environment) — remains the independent follow-up
  `rtk-subprocess-filter` noted in
  `brainstorm-tool-result-compression.md:458`. **User decision: stays out.**
- Filtering arbitrary REPL output — RTK filters known development
  commands, not arbitrary stdout.
- Switching the SDD flow's own rtk consumers
  (`parrot/sdd/scripts/worktree_environment.py` `rtk_rewrite`,
  `shell_prefix.py`) from PATH lookup to the shared resolver — **owner
  decision 2026-12-02: they keep resolving `rtk` on PATH** (§8).
- Native Python reimplementation of per-command filtering was rejected in
  brainstorm (Option A — buys permanent parser maintenance upstream
  already does; builds on a frozen pipeline). A PATH shim directory was
  rejected too (Option C — invisible/magical, evadible via
  `CommandObject.env`). See `proposals/shelltool-hardening.brainstorm.md`.

---

## 2. Architectural Design

### Overview

Option B from the brainstorm: insert the rtk prefix in
`_make_action_from_cmdobj` (`tool.py:167-198`) — validation has already
run on the real command (`:146`, `:254`), and that method is where the
action type is decided. A maintained map `base command → rtk subcommand`
decides whether `RunCommand` receives `cmd` or `rtk <subcmd> cmd`. In
parallel, `rtk` is added to the core sanitizer's denied commands
(`parrot/security/command_sanitizer.py:170`) so no agent can write it
directly. The validate-then-prefix order already exists in the code — no
reordering needed (G7 comes almost free).

Key resolved behaviors (see §8 for the decision trail):

- **Hard dependency**: `__init__` resolves the binary once through
  `resolve_rtk()` (G1/G2, rev 0.2); absence
  or insufficient version → `RuntimeError` with actionable install
  instructions; newer-than-tested version → log warning, continue (G3).
  The probe result is cached on the instance.
- **Version pin decided at implementation time**: the implementing task
  installs the latest stable rtk at implementation start (v0.44.0 as of
  2026-07-26; releases land every few days), verifies the real CLI
  surface against it, and writes the exact pin into
  `parrot/self_/rtk.py` (`PINNED_RTK_VERSION`, `RTK_MIN_VERSION`,
  `RTK_MAX_VERSION`), both bootstrap scripts (with a SHA-256 per release
  asset) and the docs (rev 0.2; rtk 0.48.0 was on the owner's PATH on
  2026-12-02). The spec deliberately does not hardcode
  a number that would be stale by implementation day.
- **Failure output (G5, refined)**: rtk's tee saves the **full unfiltered
  output to a file** (`~/.local/share/rtk/tee/{ts}_{cmd}.log`, tee mode
  `failures` is the default) and prints a filtered summary plus a pointer
  line to stdout. Decision: keep rtk's output **as-is** (filtered +
  pointer). `ShellTool` does NOT parse or re-read the tee file; the agent
  reads it on demand (`cat` is in `_MODERATE_SAFE_DEFAULTS`). No parsing
  fragility, no double execution.
- **Rev 0.3 failure-path rules (verified against rtk 0.48.0, §8)**:
  - *Tee location*: under a `sandbox_dir` policy, wrapped commands run with
    `RTK_TEE_DIR=<sandbox_dir>/.rtk/tee`, forced over any agent-supplied
    `CommandObject.env` value; rtk then prints an absolute pointer inside
    the sandbox. Without `sandbox_dir`, rtk's default location is kept.
  - *rtk's own failure*: when the wrapped binary cannot be spawned, rtk
    exits 1 with `rtk: Failed to run <cmd>: …` (an unwrapped run exits
    127). `ShellTool` maps that case to exit code 127 and sets
    `rtk_error: true`, so it no longer looks like "tests failed".
  - *Lost output*: exit ≠ 0 with empty stdout/stderr and no tee pointer
    (rtk 0.48.0 does this for `pytest` / `ruff` usage errors) →
    `ShellTool` appends an explicit notice ("rtk discarded all output of
    this command; exit code N") and sets `rtk_output_lost: true`. No re-run.
- **Wrappability rules**: only `RunCommand` candidates without shell
  operators (no `|`, `;`, `&&`) are wrappable — a wrapped pipe would break
  the prefix-pure guarantee about which process receives what. `ExecFile`
  and `ListFiles` are never wrapped.
- **Telemetry (v1)**: per-result metadata `rtk_wrapped: bool` (+
  `rtk_original_cmd` when wrapped), and an aggregate savings helper
  `ShellTool.rtk_savings()` that invokes `rtk gain --format json` and
  returns the parsed report. Exact `rtk gain` flags verified against the
  pinned release at implementation time.

### Component Diagram

```
  agent → ShellTool._execute()
             │
             ├ _run_commands / _run_plan
             │     └ assert_command_safe(real_command)      ← sanitizer ALWAYS sees the real command
             │           └ deny: rtk                         ← guard G6 (core sanitizer)
             │
             └ _make_action_from_cmdobj(spec)
                   ├ base_cmd ∈ RTK_COMMAND_MAP and no shell operators?
                   │     yes → cmd = f"{rtk_path} <subcmd> " + cmd  ← single insertion point (G7)
                   │     no  → cmd unchanged
                   └ RunCommand(cmd, ...)                    ← /bin/sh -lc, unchanged

  ShellTool.__init__:
     resolve_rtk(): managed ($PARROT_HOME/libexec/rtk) → recorded (libexec/rtk-path) → PATH
     + rtk --version
        ├ missing            → RuntimeError w/ install instructions (G1/G2)
        ├ < RTK_MIN_VERSION  → RuntimeError (G3)
        └ > tested version   → log warning, continue (G3)

  On wrapped-command failure (exit ≠ 0):
     stdout = rtk filtered summary + "[full output: ~/.local/share/rtk/tee/....log]"
     agent reads the tee file on demand (G5)
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py` | modifies | Probe in `__init__` (`:50-64`); map + prefix in `_make_action_from_cmdobj` (`:167-198`) |
| `parrot/security/command_sanitizer.py` | modifies | `rtk` → `_DEFAULT_DENIED_COMMANDS` (`:170`) + tests |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py` | depends on | `BaseAction` executes the already-wrapped `cmd` via `/bin/sh -lc`; no changes expected |
| `packages/ai-parrot-tools/tests/shell_tool/` | extends | Tests for probe, map, guard, failure passthrough, plan mode |
| `packages/ai-parrot/src/parrot/self_/rtk.py` | new | Shared resolver + pins + managed install, mirroring `self_/uv.py` (rev 0.2) |
| `parrot/self_/cli.py`, `parrot/self_/components.py` | modifies | `parrot self add rtk` — built-in component handled before the toolkit-template lookup |
| `parrot/self_/doctor.py` | modifies | `_check_rtk()` next to `_check_uv()` |
| `scripts/install/install-parrot.sh`, `install-parrot.ps1`, `SHA256SUMS` | modifies | rtk step after the uv step, same policy; `SHA256SUMS` regenerated |
| Docker images / CI / deployment docs | extends | **Operational breaking change**: rtk becomes mandatory wherever `ShellTool` is used; hosts without `~/.parrot` (servers, Docker, CI) put rtk on PATH |
| `parrot/clients/claude_agent.py` (`ClaudeAgentClient`) | unchanged | Out of scope by user decision — remains follow-up `rtk-subprocess-filter` |
| `sandbox-hardening.brainstorm.md` (REPL worker) | unchanged | Zero shared files; parallel features |

**Breaking changes**: none in the Python API of `ShellTool`. One
deliberate operational one: **`ShellTool.__init__` fails without rtk
installed** (G1, no escape hatch). Announce in `CHANGELOG.md` and
`wiki/migration/feat-935-rtk.md` before merging.

### Data Models

```python
# parrot/self_/rtk.py (rev 0.2) — mirrors parrot/self_/uv.py
PINNED_RTK_VERSION: str  # exact pin written at implementation time (see §8)
RTK_MIN_VERSION: str     # lowest accepted version (inclusive)
RTK_MAX_VERSION: str     # first untested version (exclusive), like UV_MAX_VERSION
RTK_PATH_FILE: str = "rtk-path"   # recorded system rtk, under libexec_dir()
RtkSource = Literal["managed", "recorded", "path"]

class RtkResolution(BaseModel):
    path: Path               # absolute
    version: str | None
    source: RtkSource

# New module-level constant in shell_tool/tool.py

# Maintained map: base command → rtk subcommand prefix.
# Initial contents (user decision 2026-07-27). Exact rtk subcommand per
# entry MUST be verified against the pinned release at implementation time.
# Rev 0.3 — observed with rtk 0.48.0 (re-verify against the pin): rtk has a
# same-named subcommand for all six bases, so the prefix is just `<rtk> ` and
# the raw command follows unchanged (still prefix-pure). "" = same-named.
RTK_COMMAND_MAP: dict[str, str] = {
    "pytest": "",         # → <rtk> pytest ...   (dedicated `rtk pytest`; NOT `rtk test`)
    "ruff":   "",         # → <rtk> ruff ...     (`rtk lint` is ESLint — the 0.1 guess was wrong)
    "git":    "",         # → <rtk> git ...
    "cargo":  "",         # → <rtk> cargo ...
    "uv":     "",         # → <rtk> uv ...       (`rtk uv` = "uv run"; verify other uv subcommands)
    "npm":    "",         # → <rtk> npm run ...  ONLY: `rtk npm` covers `npm run`; `npm test` and
                          #   `npm install` have no rtk equivalent → wrap only `npm run …` or drop
}
# The value type may grow an optional first-argument restriction (npm → {"run"});
# unmapped or restricted-out commands run unwrapped.
```

```python
# Result metadata additions (inside ActionResult.metadata — dict, no schema change)
{
    "rtk_wrapped": bool,           # always present for RunCommand results
    "rtk_original_cmd": str,       # only when rtk_wrapped is True
    "rtk_error": bool,             # rev 0.3 — rtk could not spawn the wrapped binary (exit mapped to 127)
    "rtk_output_lost": bool,       # rev 0.3 — exit ≠ 0, no output, no tee pointer (notice appended)
}
```

### New Public Interfaces

```python
class ShellTool(SecureShellMixin, AbstractTool):
    def __init__(self, security_policy: Any = _NO_POLICY, **kwargs: Any) -> None:
        """Existing signature unchanged. Now raises RuntimeError when the
        rtk binary is missing or older than RTK_MIN_VERSION (G1/G2/G3)."""

    async def rtk_savings(self) -> Dict[str, Any]:
        """Return the parsed `rtk gain` JSON report (token-savings telemetry).

        Raises a clear error if the report cannot be produced; never
        interferes with command execution."""
```

```python
# parrot/self_/rtk.py (rev 0.2)
def resolve_rtk() -> RtkResolution | None:
    """managed → recorded → first PATH rtk outside $PARROT_HOME/{bin,libexec}; None when absent."""

def install_managed_rtk() -> list[str]:
    """`parrot self add rtk`: in-range system rtk → record its path, download nothing;
    otherwise download the pinned asset, verify its SHA-256, write-then-rename into
    libexec_dir(). Idempotent. Returns the log lines."""
```

```
parrot self add rtk     # repair / update (the --global bootstrap already provisions it)
parrot self doctor      # reports source, path, version and range of the resolved rtk
```

Internal (non-public) helpers, names indicative:

```python
def _probe_rtk(self) -> str: ...        # returns detected version; raises RuntimeError
def _wrap_with_rtk(self, raw: str) -> tuple[str, bool]: ...  # (possibly-prefixed cmd, wrapped?)
```

---

## 3. Module Breakdown

> Order is normative: Module 1 (guard) MUST merge before or together with
> Module 3 (prefix insertion), never after.

### Module 1: `sanitizer-rtk-guard` (core)
- **Path**: `packages/ai-parrot/src/parrot/security/command_sanitizer.py`
- **Responsibility**: add `"rtk"` to `_DEFAULT_DENIED_COMMANDS` (`:170`)
  with an inline comment referencing this spec (universal execution
  wrapper — allowlisting it would bypass the entire allowlist). Applies
  to all three levels (RESTRICTIVE/MODERATE/PERMISSIVE) and to every
  consumer of `CommandSanitizer`, not just `ShellTool`.
- **Depends on**: nothing.

### Module 2: rtk init probe (hard dependency)
- **Path**: `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py`
- **Responsibility**: `_probe_rtk()` called from `__init__` following the
  existing `set_security_policy()` configuration pattern (`:59-64`):
  `resolve_rtk()` + `rtk --version` parse; missing → `RuntimeError`
  whose message names `parrot self add rtk` (managed hosts) and "rtk
  ≥ `RTK_MIN_VERSION` on PATH" for servers/Docker/CI, pointing at
  `wiki/migration/feat-935-rtk.md`; `< RTK_MIN_VERSION` → `RuntimeError`;
  `≥ RTK_MAX_VERSION` → warning via `self.logger`. The resolved absolute
  path and version are cached on the instance. Imports the version
  constants from `parrot.self_.rtk` (rev 0.2: no longer defined here).
- **Depends on**: Module 5 (the resolver and the constants).

### Module 3: command map + prefix-pure insertion
- **Path**: `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py`
- **Responsibility**: `RTK_COMMAND_MAP` (initial entries: `pytest`, `npm`,
  `git`, `cargo`, `ruff`, `uv`); `_wrap_with_rtk()` consulted inside
  `_make_action_from_cmdobj` only for the `RunCommand` branch
  (`:197-198`), only when the command contains no shell operators
  (`|`, `;`, `&&`). The prefix is the resolver's absolute path (rev 0.2).
  Sets metadata `rtk_wrapped` / `rtk_original_cmd`. Rev 0.3 failure-path
  rules (§2 Overview): force `RTK_TEE_DIR` under `sandbox_dir`; map rtk's
  spawn failure to 127 + `rtk_error`; flag lost output with a notice +
  `rtk_output_lost`.
  Plan mode gets the same treatment for free (validation at `:254`
  precedes `_make_action_from_cmdobj`; note `:258` forces
  `action.type_name = step.type` — metadata must survive that).
- **Depends on**: Module 1 (guard must exist first), Module 2 (probe).

### Module 4: savings telemetry
- **Path**: `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py`
- **Responsibility**: `ShellTool.rtk_savings()` invoking
  `rtk gain --format json` (exact flags verified against pinned release)
  via the existing async subprocess machinery; parsed dict returned.
- **Depends on**: Module 2.

### Module 5: provisioning in the parrot environment & docs (rewritten in rev 0.2)
- **Paths**: `packages/ai-parrot/src/parrot/self_/rtk.py` (new),
  `packages/ai-parrot/src/parrot/self_/cli.py`,
  `packages/ai-parrot/src/parrot/self_/components.py`,
  `packages/ai-parrot/src/parrot/self_/doctor.py`,
  `scripts/install/install-parrot.sh`, `scripts/install/install-parrot.ps1`,
  `scripts/install/SHA256SUMS`, `wiki/migration/feat-935-rtk.md`,
  `CHANGELOG.md`.
- **Responsibility**:
  - `self_/rtk.py` mirrors `self_/uv.py`: pins and range (`RTK_MIN_VERSION`
    inclusive, `RTK_MAX_VERSION` exclusive — `uv.in_range()` hard-codes the
    uv bounds, so write an rtk range check and reuse `parse_version()`),
    managed binary at `libexec_dir()/rtk`, recorded system rtk in
    `libexec_dir()/rtk-path`, `resolve_rtk()` (managed → recorded → first
    PATH rtk outside `$PARROT_HOME/{bin,libexec}`), SHA-256 per release
    asset, `install_managed_rtk()`.
  - Bootstrap (`--global`): an rtk step after the uv step, with the uv
    policy and the same plan/consent messages: in-range system rtk → record
    its path, download nothing; otherwise download the pinned asset, verify
    it against the SHA-256 pinned in the script (fail closed on mismatch),
    install into `$PARROT_HOME/libexec/`, never on PATH, never touching the
    user's rtk. A platform with no published asset gets a notice and the
    install continues (`doctor` reports it). Re-runs are idempotent.
  - `parrot self add rtk`: built-in component handled before the
    toolkit-template lookup in `add()`; calls `install_managed_rtk()`. The
    CLI is synchronous: download with `aiohttp` under `asyncio.run()`
    (never `requests`/`httpx`), write-then-rename into libexec.
  - `parrot self doctor`: `_check_rtk()` reports source, path, version and
    whether it is in range; missing or out of range → `fix="parrot self
    add rtk"`.
  - Docs: `wiki/migration/feat-935-rtk.md` declares the operational
    breaking change, with Dockerfile/CI guidance (hosts without
    `~/.parrot` put the pinned rtk on PATH); `CHANGELOG.md` entry.
- **Depends on**: nothing. Its resolver lands first: Module 2 imports it.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_rtk_denied_all_levels` | 1 | `rtk ...` → `CommandSecurityError` under RESTRICTIVE, MODERATE, PERMISSIVE |
| `test_rtk_denied_with_path` | 1 | `/usr/local/bin/rtk ...` denied — `_extract_base_command` (`:770`) normalizes the path |
| `test_rtk_denied_as_pipe_segment` | 1 | `echo x \| rtk proxy cat` denied via `_check_pipe_segments` (`:858-885`) |
| `test_rtk_not_in_moderate_defaults` | 1 | `rtk` ∉ `_MODERATE_SAFE_DEFAULTS` and ∉ any default allowlist |
| `test_init_fails_without_rtk` | 2 | `resolve_rtk` mocked to `None` → `RuntimeError` naming `parrot self add rtk` and the PATH alternative |
| `test_init_fails_below_min_version` | 2 | mocked `rtk --version` below pin → `RuntimeError` |
| `test_init_warns_newer_version` | 2 | newer version → warning logged, init succeeds |
| `test_probe_cached` | 2 | probe subprocess runs once per instance |
| `test_mapped_command_wrapped` | 3 | `pytest -q` → action cmd `<resolved rtk path> test pytest -q`; `rtk_wrapped=True`, `rtk_original_cmd` set |
| `test_unmapped_command_unwrapped` | 3 | `echo hi` runs unchanged; `rtk_wrapped=False` |
| `test_pipe_never_wrapped` | 3 | `pytest \| tail` NOT wrapped even though base is mapped |
| `test_execfile_listfiles_never_wrapped` | 3 | `./run.sh`, `ls -la` never receive the prefix |
| `test_plan_mode_wrapped` | 3 | plan step `run_command` with mapped base gets wrapped; validation still on real command |
| `test_sanitizer_sees_real_command` | 3 | spy on `assert_command_safe`: receives the original, never the prefixed string |
| `test_result_contract_unchanged` | 3 | `_result_to_dict()` keys identical to today + metadata additions only |
| `test_tee_dir_forced_under_sandbox` | 3 | `sandbox_dir` policy → wrapped action env carries `RTK_TEE_DIR=<sandbox_dir>/.rtk/tee`; no `sandbox_dir` → not set |
| `test_agent_cannot_override_tee_dir` | 3 | `CommandObject.env={"RTK_TEE_DIR": "/elsewhere"}` under `sandbox_dir` → the forced value wins |
| `test_rtk_spawn_failure_maps_to_127` | 3 | wrapped exit 1 + `rtk: Failed to run …` → exit 127, `rtk_error=True`; a genuine exit 1 (tests failed) is untouched |
| `test_lost_output_flagged` | 3 | wrapped exit ≠ 0, empty output, no tee pointer → notice in stdout + `rtk_output_lost=True`; exit code unchanged; no re-run |
| `test_rtk_savings_parses_json` | 4 | mocked `rtk gain` output → parsed dict |
| `test_resolve_rtk_prefers_managed` | 5 | managed `libexec/rtk` in range wins over a PATH rtk |
| `test_resolve_rtk_recorded_then_path` | 5 | `rtk-path` record used before PATH; PATH lookup skips `$PARROT_HOME/{bin,libexec}` |
| `test_resolve_rtk_absent` | 5 | nothing found → `None` |
| `test_self_add_rtk_uses_system_rtk` | 5 | in-range PATH rtk → path recorded, no download |
| `test_self_add_rtk_idempotent` | 5 | second run downloads nothing (download mocked) |
| `test_self_add_rtk_checksum_mismatch` | 5 | wrong SHA-256 → error, nothing written to libexec |
| `test_doctor_reports_rtk` | 5 | missing / out of range → not ok with `fix="parrot self add rtk"`; in range → ok with source and path |
| `test_rtk_pins_match_bootstrap` | 5 | version + SHA-256 pins in `self_/rtk.py` equal those in `install-parrot.sh` and `.ps1` |

### Integration Tests

| Test | Description |
|---|---|
| `test_wrapped_failure_emits_tee_pointer` | (`skipif` rtk missing) failing wrapped command → exit code preserved, stdout contains the tee-file pointer line, tee file exists and holds full output |
| `test_wrapped_success_reduced_output` | (`skipif` rtk missing) successful `rtk test pytest` output smaller than raw run |
| `test_exit_code_passthrough` | (`skipif` rtk missing) wrapped command exit code equals unwrapped exit code (success and failure) |
| `test_usage_error_not_silent` | (`skipif` rtk missing) `pytest --bogus-flag` and `ruff check --bogus-flag` through `ShellTool` → exit code preserved and the agent gets rtk's error text or the `rtk_output_lost` notice — never an empty result |
| `test_pinned_rtk_keeps_usage_errors` | (`skipif` rtk missing) pin gate: the pinned rtk itself prints the usage error of `rtk pytest --bogus-flag` / `rtk ruff check --bogus-flag` (0.48.0 prints nothing). §8 says what to do if no release passes |
| `test_tee_pointer_inside_sandbox` | (`skipif` rtk missing) failing wrapped command under a `sandbox_dir` policy → the pointer is an absolute path inside `<sandbox_dir>/.rtk/tee` and `cat <pointer>` passes the sanitizer |
| `test_bootstrap_rtk_policy` | extends `packages/ai-parrot/tests/docs/test_install_posix.py` / `test_install_powershell.py`: in-range system rtk → recorded, no download; none → pinned rtk in `libexec`, not on PATH; re-run → no change |

### Test Data / Fixtures

```python
@pytest.fixture
def mock_rtk_probe(monkeypatch):
    """Make ShellTool() constructible on machines without rtk:
    patch resolve_rtk → RtkResolution(path=Path('/usr/bin/rtk'),
    version=RTK_MIN_VERSION, source='path') and the version subprocess →
    RTK_MIN_VERSION. Unit tests for Modules 1/3/4 use this; integration
    tests use the real binary behind pytest.mark.skipif."""
```

---

## 5. Acceptance Criteria

> This feature is complete when ALL of the following are true:

- [ ] `ShellTool()` on a machine without `rtk` raises `RuntimeError` at
      construction with actionable install instructions — `parrot self
      add rtk`, or rtk on PATH for hosts without `~/.parrot` (G1/G2 —
      never a silent passthrough, no disable flag exists).
- [ ] `rtk --version` below `RTK_MIN_VERSION` fails init; a newer version
      logs a warning and continues (G3).
- [ ] `PINNED_RTK_VERSION` / `RTK_MIN_VERSION` / `RTK_MAX_VERSION` in
      `parrot/self_/rtk.py` hold an exact tested release, written at
      implementation time. The `--global` bootstrap and `parrot self add
      rtk` provision it with the uv policy — in-range system rtk used and
      recorded; otherwise the pinned, SHA-256-verified asset in
      `$PARROT_HOME/libexec/`, never on PATH, the user's rtk never modified
      — idempotently, and the pins in Python and in both bootstrap scripts
      agree (G9).
- [ ] `parrot self doctor` reports the resolved rtk (source, path,
      version, in range) and points at `parrot self add rtk` when it is
      missing or out of range.
- [ ] Only commands whose base is in `RTK_COMMAND_MAP` (initial entries:
      `pytest`, `npm`, `git`, `cargo`, `ruff`, `uv`) and that contain no
      shell operators are wrapped; everything else runs byte-identical to
      today (G4). `ExecFile`/`ListFiles` are never wrapped.
- [ ] The sanitizer always validates the original command; the prefix is
      inserted only afterwards, in `_make_action_from_cmdobj`, as a pure
      prefix using the resolver's absolute path (G7). A spy test proves `assert_command_safe` never sees
      `rtk`-prefixed input.
- [ ] `rtk` (bare or path-qualified, standalone or as a pipe segment) is
      denied by the core sanitizer at all three security levels (G6), and
      `rtk` appears in no default allowlist.
- [ ] On wrapped-command failure the exit code is preserved and stdout
      carries rtk's failure summary plus the tee-file pointer to the full
      unfiltered output (G5, refined). ShellTool does not parse or inline
      the tee file.
- [ ] Under a `sandbox_dir` policy the tee file lands in
      `<sandbox_dir>/.rtk/tee` (forced `RTK_TEE_DIR`, not overridable by
      the agent) and the absolute pointer passes the sanitizer (rev 0.3).
- [ ] When rtk cannot spawn the wrapped binary, the result has exit code
      127 and `rtk_error: true` (rev 0.3).
- [ ] A wrapped failure that leaves no output and no tee pointer carries
      an explicit notice and `rtk_output_lost: true`; it is never returned
      empty and never re-run (rev 0.3).
- [ ] The pinned rtk passes `test_pinned_rtk_keeps_usage_errors`, or the
      owner has explicitly accepted pinning without it (§8, rev 0.3).
- [ ] `_result_to_dict()` output shape is unchanged except for the new
      metadata keys `rtk_wrapped` (+ `rtk_original_cmd` when wrapped, and
      `rtk_error` / `rtk_output_lost` when they apply — rev 0.3) (G8).
- [ ] `ShellTool.rtk_savings()` returns the parsed `rtk gain` JSON report.
- [ ] Plan mode (`_run_plan`) wraps mapped commands identically to
      command mode.
- [ ] With `security_policy=None` the G6 guard does not apply (documented
      pre-existing "everything allowed" mode) but the tool-side prefix
      still applies — covered by a test and a docs note.
- [ ] Migration doc (`wiki/migration/feat-935-rtk.md`) + `CHANGELOG.md` entry
      declare the operational breaking change with Dockerfile/CI guidance.
- [ ] All new and existing shell_tool, sanitizer, `self_` and bootstrap tests pass:
      `pytest packages/ai-parrot-tools/tests/shell_tool/ packages/ai-parrot/tests/self_/ packages/ai-parrot/tests/docs/test_install_posix.py packages/ai-parrot/tests/docs/test_install_powershell.py -v`
      plus the core sanitizer suite.
- [ ] No breaking changes to the Python API of `ShellTool`.

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor**
> This section is the single source of truth for what exists in the codebase.
> Implementation agents MUST NOT reference imports, attributes, or methods
> not listed here without first verifying they exist via `grep` or `read`.
>
> ✅ Re-verified against `dev` HEAD on 2026-07-27 (this session).
> ✅ Rev 0.2 (2026-12-02): no commits touched `shell_tool/` or
> `command_sanitizer.py` since 0.1; the `tool.py` anchors (`:50`, `:146`,
> `:167`, `:200`, `:215`, `:254`) and `command_sanitizer.py:170` still hold.
> New anchors for Module 5 are listed under "Parrot environment (rev 0.2)".
> ⚠️ Path correction inherited from the sandbox-hardening brainstorm: the
> `parrot/tools/shell/*` paths in that document do NOT exist. The real
> location is `packages/ai-parrot-tools/src/parrot_tools/shell_tool/`
> (satellite package, `parrot_tools` namespace).

### Verified Imports

```python
# Both verified 2026-07-27:
from parrot_tools.shell_tool.security import SecurityPolicy, SecureShellMixin
# security.py is a re-export shim (FEAT-252) over core:
from parrot.security.command_sanitizer import (   # security.py:17-25
    CommandSanitizer, SecurityPolicy, CommandSecurityError, CommandVerdict,
)
```

### Existing Class Signatures

```python
# packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py
class ShellTool(SecureShellMixin, AbstractTool):                     # :33
    name: str = "shell"                                              # :46
    args_schema = ShellToolArgs                                      # :48
    def __init__(self, security_policy: Any = _NO_POLICY, **kwargs): # :50
        # _NO_POLICY → SecurityPolicy.moderate(); explicit None → no sanitizer  # :60-64
        # ← INSERTION POINT for the rtk probe (Module 2)

    def _make_action_from_cmdobj(self, spec: CommandObject, ...) -> BaseAction:  # :167
        raw = spec.command.strip()                                   # :186
        # ← INSERTION POINT for the rtk prefix (Module 3); assert_command_safe
        #   already ran at :146 (command mode) / :254 (plan mode)
        # dispatch: ls→ListFiles | .sh|./|/→ExecFile | rest→RunCommand  # :193-198

    def _result_to_dict(self, r: ActionResult) -> Dict[str, Any]:    # :200-212
        # keys: type, cmd, work_dir, ok, exit_code, timed_out, duration,
        #       stdout, stderr, metadata  ← metadata is where rtk_wrapped goes
```

```python
# packages/ai-parrot-tools/src/parrot_tools/shell_tool/security.py
class SecureShellMixin:                                              # :45
    _sanitizer: Optional[CommandSanitizer] = None                    # :68  (None → ALL allowed)
    def set_security_policy(self, policy: SecurityPolicy) -> None:   # :70
    def validate_command(self, command: str) -> ValidationResult:    # :78  (None → ALLOWED)
    def assert_command_safe(self, command: str) -> None:             # :97  (NEEDS_REVIEW ⇒ denied)
```

```python
# packages/ai-parrot/src/parrot/security/command_sanitizer.py (core, FEAT-252)
class CommandVerdict(str, Enum):                                     # :49
class CommandSecurityError(Exception):                               # :140
_DEFAULT_DENIED_COMMANDS: Set[str] = { ... }                         # :170  ← guard G6 target
_MODERATE_SAFE_DEFAULTS: Set[str] = { ... }                          # :210  (rtk NOT present — verified;
                                                                     #  includes cat → agent can read tee files)
class SecurityPolicy:                                                # :327
    denied_commands: Set[str] = field(                               # :368
        default_factory=lambda: _DEFAULT_DENIED_COMMANDS.copy())
    @classmethod
    def moderate(cls, allowed_commands=None, sandbox_dir=None): ...  # :434 (merges _MODERATE_SAFE_DEFAULTS :452,
                                                                     #  denied=_DEFAULT_DENIED_COMMANDS.copy() :458)
class CommandSanitizer:                                              # :570
    def _extract_base_command(self, token: str) -> str: ...          # :770  (normalizes /usr/bin/rtk → rtk)
    def _check_command_access(self, base_cmd: str): ...              # :827-856  (per-level allowlist)
    def _check_pipe_segments(self, command: str): ...                # :858-885  (validates every pipe segment)
```

```python
# packages/ai-parrot-tools/src/parrot_tools/shell_tool/actions.py
class RunCommand(BaseAction):                                        # :10
    # argv = ["/bin/sh", "-lc", self.cmd]                            # :14  ← wrapped cmd runs here
class ExecFile(BaseAction):                                          # :17
    # argv = ["/bin/sh", self.cmd]                                   # :21  ← NEVER wrapped
class ListFiles(BaseAction):                                         # :24  ← NEVER wrapped
```

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| rtk probe (`_probe_rtk`) | `ShellTool.__init__` | called after `set_security_policy` pattern | `tool.py:59-64` |
| `RTK_COMMAND_MAP` lookup | `_make_action_from_cmdobj` | prefix on the `RunCommand` branch only | `tool.py:197-198` |
| guard G6 | `_DEFAULT_DENIED_COMMANDS` | new set entry `"rtk"` | `command_sanitizer.py:170` |
| `resolve_rtk()` | `_probe_rtk` | `from parrot.self_.rtk import resolve_rtk` (rev 0.2) | new module; pattern `self_/uv.py:143` |
| metadata `rtk_wrapped` | `ActionResult.metadata` | via `_result_to_dict` passthrough | `tool.py:211` |
| plan-mode wrapping | `_run_plan` → `_make_action_from_cmdobj` | validation precedes at `:254`; note `action.type_name` override at `:258` | `tool.py:246-258` |

### Key Attributes & Constants

- `ShellTool._sanitizer` → `Optional[CommandSanitizer]`; `None` means
  **everything allowed** (`security.py:68`, `tool.py:64`).
- `assert_command_safe()` invoked at `tool.py:146` (command mode) and
  `:254` (plan mode), **before** actions are built.
- `CommandObject.env` → per-command env (`tool.py:180-181`) — the reason
  Option C (PATH shim) was rejected as evadable.
- `_DEFAULT_DENIED_COMMANDS` currently spans destructive, privilege-
  escalation, network, interpreter, sysadmin, package-manager, and
  container categories (`command_sanitizer.py:170-206`) — `rtk` joins as
  a new "universal execution wrapper" entry.
- Existing test suites to anchor new tests:
  `packages/ai-parrot-tools/tests/shell_tool/` — includes
  `test_command_sanitizer.py`, `test_secure_shell_mixin.py`,
  `test_security_levels.py`, `test_shell_tool_security.py` (verified).

### Parrot environment (rev 0.2, verified 2026-12-02)

```python
# packages/ai-parrot/src/parrot/self_/uv.py — the pattern Module 5 mirrors
PINNED_UV_VERSION: str = "0.11.28"        # :19
UV_MIN_VERSION / UV_MAX_VERSION           # :20-21 (max exclusive)
LIBEXEC_DIR: str = "libexec"              # :22
UV_PATH_FILE: str = "uv-path"             # :23
class UvResolution(BaseModel)             # :29 — path, version, source
def libexec_dir() -> Path                 # :50
def parse_version(text) -> tuple[int, ...] | None   # :71
def in_range(version) -> bool             # :85 — hard-codes the uv bounds
def probe_version(path) -> str | None     # :95
def find_path_uv() -> Path | None         # :105 — skips $PARROT_HOME/{bin,libexec}
def read_recorded_uv() / record_system_uv(path)     # :115 / :125
def resolve_uv() -> UvResolution          # :143 — managed → recorded → PATH → legacy

# packages/ai-parrot/src/parrot/self_/cli.py
@click.group(name="self") def self_group()          # :17
def add(component: str, here: bool)                 # :30 — toolkit templates today
def doctor(sdd_scope: bool, runtime_only: bool)     # :61

# packages/ai-parrot/src/parrot/self_/components.py
RUNTIME_DIRS = ("bin", "libexec", "venv", "python") # :23
def install_component(name, *, venv, here=False)    # :194 — requires_pip + post_install

# packages/ai-parrot/src/parrot/self_/doctor.py
def _check_uv() -> DoctorCheck                      # :64
def check_bwrap_sandbox() -> list[DoctorCheck]      # :240 — external-binary check with fix=

# scripts/install/install-parrot.sh (install-parrot.ps1 has the same steps)
UV_VERSION="0.11.28"                                # :48
UV_MIN="0.11.28"; UV_MAX="0.12"                     # :49
uv_pinned_sha256()                                  # :251 — fail-closed pin
uv_in_range() / find_system_uv() / record_uv_path() # :288 / :292 / :313

# SDD consumers of rtk today (PATH lookup; stay untouched — owner decision, §8)
# packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:709  rtk_rewrite(); shutil.which("rtk") at :731
# packages/ai-parrot/src/parrot/sdd/scripts/shell_prefix.py:208-209      rtk_payload() when policy.rtk
```

### Does NOT Exist (Anti-Hallucination)

- *(rev 0.2 — no longer true)* `rtk` is now on the owner's PATH
  (`~/.local/bin/rtk`, 0.48.0, 2026-12-02), but CI and servers may lack
  it: unit tests MUST still mock the probe (see §4 fixture).
- ~~Any reference to `rtk` in `parrot_tools/shell_tool/` or
  `parrot/security/command_sanitizer.py`~~ — zero occurrences. *(rev 0.2)*
  The SDD sandbox code does run rtk now (see "Parrot environment" above);
  `parrot/self_/` has no rtk code.
- ~~`rtk` as a linkable library / `rtk::filter()`~~ — it is a **binary**
  crate (Clap `Commands` enum in `src/main.rs`).
- ~~`parrot/tools/shell/tool.py`~~ — path from the sandbox-hardening
  brainstorm; does not exist. Real:
  `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py`.
- ~~Any wrapping/output-filtering mechanism in `ShellTool` today~~ —
  built from scratch by this feature.
- ~~Verified rtk subcommand surface~~ — `rtk test/err/lint/proxy/gain`
  and per-command routing were confirmed only against the upstream README
  (web, 2026-07-27), NOT against a pinned binary. Implementation MUST
  verify the exact surface, `rtk gain` JSON flags, tee pointer format,
  and exit-code passthrough against the release it pins (§8).
- ~~`RTK_COMMAND_MAP`, `_probe_rtk`, `_wrap_with_rtk`, `rtk_savings`,
  `parrot/self_/rtk.py` (`PINNED_RTK_VERSION`, `RTK_MIN_VERSION`,
  `RTK_MAX_VERSION`, `RtkResolution`, `resolve_rtk`,
  `install_managed_rtk`), `_check_rtk`, the bootstrap rtk step,
  `wiki/migration/feat-935-rtk.md`~~ — all created by this feature.
- ~~`scripts/install-rtk.sh`~~ — dropped in rev 0.2: since the parrot
  installer (FEAT-633) nothing is copied into `scripts/`.
- ~~`docs/migration/`~~ — gone; documentation lives under `wiki/`
  (TASK-5172). Use `wiki/migration/`.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- Probe in `__init__` follows the existing configuration pattern of
  `set_security_policy()` at `tool.py:59-64` — fail loud at construction,
  cache on the instance.
- Logging via `self.logger` (never print); the newer-version warning goes
  through `self.logger.warning`.
- Keep the rewrite prefix-pure (G7): a single string concatenation
  `f"{shlex.quote(rtk_path)} {subcmd} {raw}"` — only the resolver's path
  is quoted; `raw` is never re-quoted or reordered.
- Provisioning mirrors `parrot/self_/uv.py` and the bootstrap's uv step
  (brief `installer-uv-shadowing`): bounded range, private `libexec`,
  recorded system binary, the user's binary never touched (rev 0.2).
- Google-style docstrings + strict type hints on every new function.
- The guard entry in `_DEFAULT_DENIED_COMMANDS` carries an inline comment
  referencing this spec (mirrors how FEAT-252 documents category intent).

### Known Risks / Gotchas

- **rtk CLI surface churns every few days** (v0.44.0 on 2026-07-26; RCs
  daily). Mitigation: exact pin (`parrot/self_/rtk.py`) + parrot-managed
  provisioning +
  warn-don't-fail on newer versions; the command map and gain flags are
  verified against the pin, not against "latest".
- **Tee-file readability** *(resolved in rev 0.3, §8)*: under a
  `sandbox_dir` policy the absolute tee path is denied, and the `~/…`
  pointer rtk prints by default only passed because of a sanitizer hole
  (`issue:6f200c0c9ee8`) — hence the forced `RTK_TEE_DIR` inside the
  sandbox. RESTRICTIVE has no `cat` at all: the pointer stays visible but
  unreadable to the agent — documented, not worked around.
- **rtk drops usage errors** *(rev 0.3)*: `rtk pytest` / `rtk ruff` 0.48.0
  exit with the right code but print nothing and write no tee file on a
  usage error (`--bogus-flag`); `git` and `uv` keep the message. Covered
  by the lost-output notice and the pin gate (§8). File the upstream
  issue in `rtk-ai/rtk` and link it from the migration doc.
- **Exit-code passthrough** *(verified against 0.48.0 in rev 0.3)*: 0, 1,
  4 and 128 pass through unchanged; rtk's own spawn failure exits 1 with
  `rtk: Failed to run …` and is mapped to 127 (§8). Re-verify against the
  pin; `test_exit_code_passthrough` covers it.
- **`security_policy=None` instances**: no sanitizer → guard G6 does not
  apply there (pre-existing "everything allowed" mode, documented). The
  tool-side prefix still applies.
- **Plan mode forces `action.type_name = step.type`** (`tool.py:258`) —
  make sure wrapping metadata survives that override.
- **Never wrap commands containing shell operators** even when the base
  command is mapped — `/bin/sh -lc` would give rtk only the first
  pipeline stage's semantics, breaking the prefix-pure guarantee.
- **Concurrent edits to `command_sanitizer.py`**: it is core and shared —
  check for other in-flight features touching it before merging Module 1.
- **(rev 0.2) A managed rtk is invisible to the SDD flow**: `rtk rewrite`
  (`worktree_environment.py:709`) prints commands that call `rtk` by bare
  name, and the managed binary lives in `libexec`, off PATH. By owner
  decision (§8) the SDD flow keeps using the rtk on PATH; on a host whose
  only rtk is the managed one, the SDD hook runs commands unrewritten (its
  existing fallback).
- **(rev 0.2) Platform assets**: verify which platforms the pinned release
  publishes (Linux x86_64/aarch64, macOS, Windows) and pin a SHA-256 for
  each; a platform without an asset gets a bootstrap notice, not a failure.
- **(rev 0.2) Shared bootstrap files**: `install-parrot.sh`/`.ps1` changes
  regenerate `scripts/install/SHA256SUMS`, and the existing installer
  tests (`tests/docs/test_install_posix.py`, `test_install_powershell.py`)
  must stay green.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `rtk` (binary, `rtk-ai/rtk`) | exact pin written at implementation time (v0.44.0 was latest on 2026-07-26; 0.48.0 on the owner's PATH on 2026-12-02) | per-command output filtering, tee-on-failure, gain telemetry. Apache-2.0, Rust binary crate — NOT a Python dependency; provisioned by the parrot environment (bootstrap + `parrot self add rtk`), or put on PATH on hosts without `~/.parrot` |
| `aiohttp` | existing dependency | `parrot self add rtk` download |
| `shutil.which` | stdlib | PATH fallback in `resolve_rtk()` |

---

## 8. Open Questions

> Decision trail. Resolved items are settled — do not re-open during
> implementation.

- [x] What happens if rtk is not installed? — *Resolved in brainstorm*:
      **Hard dependency: `ShellTool.__init__` fails with an explicit
      error. On by default, no escape hatch. Never silent passthrough.**
- [x] When does the missing-rtk failure surface? — *Resolved in
      brainstorm*: **At init (probe `shutil.which` + version), not on the
      first command.**
- [x] rtk version policy? — *Resolved in brainstorm*: **Tested minimum
      enforced at init; warning (not failure) on newer versions; the
      documented install pins the tested release.**
- [x] Which commands get wrapped and how? — *Resolved in brainstorm*:
      **Maintained command→rtk-subcommand map; unmapped commands run
      unwrapped. No universal `rtk proxy`.**
- [x] Output on wrapped-command failure? — *Resolved in brainstorm, refined
      2026-07-27 (spec session) against rtk's real tee behavior*: full
      output goes to a tee **file**, not stdout. **Decision: keep rtk's
      failure output as-is (filtered summary + tee-file pointer);
      ShellTool does not parse or inline the tee file; the agent reads it
      on demand.** Rejected alternatives: tool inlines tee file (parsing
      fragility), re-run unwrapped (double execution of side effects).
- [x] How is `rtk` neutralized as an allowlist bypass? — *Resolved in
      brainstorm*: **Direct denial in the core sanitizer; only the tool
      adds the prefix, after validation; prefix-pure rewrite. No
      strip-and-revalidate.**
- [x] Is `ClaudeAgentClient` rtk integration included? — *Resolved in
      brainstorm*: **No — remains the independent follow-up
      `rtk-subprocess-filter`.**
- [x] Pin the minimum rtk release? — *Resolved 2026-07-27 (spec session)*:
      **Pinned at implementation time**: the implementing task installs
      the latest stable at implementation start, verifies the CLI surface
      (subcommands, `rtk gain --format json` flags, tee pointer format,
      exit-code passthrough), and writes the exact pin into
      `parrot/self_/rtk.py` + both bootstrap scripts (SHA-256 per asset)
      + docs *(location revised in rev 0.2)*.
- [x] Initial command→subcommand map contents? — *Resolved 2026-07-27
      (spec session)*: **`pytest`, `npm`, `git`, `cargo`, `ruff`, `uv`** —
      exact rtk subcommand per entry verified against the pinned release.
- [x] Provisioning deliverables? — *Resolved 2026-07-27 (spec session)*:
      ~~`scripts/install-rtk.sh` + migration doc + CHANGELOG entry~~.
      *Revised 2026-12-02 (rev 0.2, owner)*: **no repo script — the
      parrot environment provisions rtk: the `--global` bootstrap (uv
      policy), `parrot self add rtk` to repair/update, a `parrot self
      doctor` check; migration doc in `wiki/migration/` +
      `CHANGELOG.md`, all in v1.** Reason: rtk is already a requirement of
      the SDD flow; `ShellTool` only reuses it. Nothing is copied into
      `scripts/` since the parrot installer (FEAT-633).
- [x] Savings telemetry in v1? — *Resolved 2026-07-27 (spec session)*:
      **Yes — `rtk_wrapped`/`rtk_original_cmd` result metadata plus
      `ShellTool.rtk_savings()` (`rtk gain` JSON) in v1.**
- [x] Tee-file readability under `sandbox_dir`-confined policies? —
      *Resolved 2026-12-02 (rev 0.3), verified against rtk 0.48.0*:
      MODERATE + `sandbox_dir` denies `cat <absolute tee path>`; the
      `~/.local/share/rtk/tee/…` pointer rtk prints by default passed only
      through a sanitizer hole (unexpanded `~`, filed as
      `issue:6f200c0c9ee8`); RESTRICTIVE has no `cat`. `RTK_TEE_DIR` moves
      the tee file and makes the pointer absolute. **Decision: under a
      `sandbox_dir` policy `ShellTool` forces
      `RTK_TEE_DIR=<sandbox_dir>/.rtk/tee` on wrapped commands, overriding
      any agent-supplied value; without `sandbox_dir` rtk's default stays.
      RESTRICTIVE: pointer visible, file unreadable — documented.**
- [x] rtk's exit-code semantics? — *Resolved 2026-12-02 (rev 0.3, owner),
      verified against rtk 0.48.0*: exit codes pass through (0/1/4/128
      identical to the unwrapped run). rtk's own spawn failure (wrapped
      binary missing) exits 1 with `rtk: Failed to run <cmd>: …`, where an
      unwrapped run exits 127. **Decision: map that case to 127 and set
      `rtk_error: true`.**
- [x] *(new in rev 0.3)* rtk discards all output of some failures — what
      does `ShellTool` do? — *Resolved 2026-12-02 (owner, option 1)*:
      `rtk pytest` / `rtk ruff` 0.48.0 exit 4 / 2 on a usage error but
      print nothing and write no tee file. **Decision: detect exit ≠ 0 +
      empty output + no tee pointer → explicit notice + `rtk_output_lost:
      true`, no re-run; file the upstream issue; pin gate
      `test_pinned_rtk_keeps_usage_errors`. If no rtk release passes the
      gate at implementation time, STOP and escalate to the owner — do not
      pin silently.** Rejected: re-run unwrapped (double execution),
      dropping `pytest` / `ruff` from the map (loses most of the savings).
- [x] *(rev 0.2)* Should the SDD flow's rtk consumers
      (`worktree_environment.rtk_rewrite`, `shell_prefix`) switch to
      `resolve_rtk()`? — *Resolved 2026-12-02 (rev 0.3, owner)*: **No.
      They keep resolving `rtk` on PATH.** The resolver serves the parrot
      runtime (`ShellTool`); a host whose only rtk is the managed one runs
      SDD commands unrewritten (the hook's existing fallback).
- [x] *(rev 0.3)* rtk 0.48.0 command surface vs the 0.1 map — *Observed
      2026-12-02, re-verify against the pin*: same-named subcommands
      `rtk pytest`, `rtk ruff`, `rtk git`, `rtk cargo`, `rtk uv` (uv run);
      `rtk lint` is ESLint (the 0.1 `ruff → lint` guess was wrong);
      `rtk npm` covers only `npm run …`. Folded into §2 Data Models.

---

## Worktree Strategy

- **Default isolation unit**: per-spec — one worktree, sequential tasks.
- **Ordering constraint (normative)**: Module 1 (sanitizer guard) merges
  before or together with Module 3 (prefix insertion), never after.
- **Ordering (rev 0.2)**: Module 5's resolver (`parrot/self_/rtk.py`,
  with the pin) lands before Module 2, which imports it. The bootstrap,
  `parrot self add rtk`, doctor and docs parts of Module 5 can proceed in
  parallel with Modules 1, 3 and 4.
- **Worktree note (rev 0.2)**: the surface grew from two source files to
  `shell_tool/tool.py`, `command_sanitizer.py`, four `parrot/self_/` files
  and both bootstrap scripts — use the normal per-spec worktree.
- **Cross-feature dependencies**: none blocking. Watch
  `packages/ai-parrot/src/parrot/security/command_sanitizer.py` for
  concurrent in-flight edits (core, shared since FEAT-252), and
  `scripts/install/` + `parrot/self_/` for installer work (rev 0.2), and
  the fix for `issue:6f200c0c9ee8` (same file, `_check_path_sandbox`) —
  land it before Module 1 or coordinate (rev 0.3). Fully
  independent of the REPL sandbox worker and the frozen ToolResult
  compression pipeline.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-07-27 | Jesus Lara (with Claude) | Initial draft from shelltool-hardening brainstorm (Option B) + spec-session resolutions (tee behavior, version pin policy, command map, v1 scope) |
| 0.2 | 2026-12-02 | Jesus Lara (with Claude) | rtk provisioning moved into the parrot environment (owner decision): `--global` bootstrap with the uv policy + `parrot self add rtk` + doctor check, shared `resolve_rtk()`; prefix uses the resolved absolute path; `scripts/install-rtk.sh` dropped; migration doc moved to `wiki/migration/`; Codebase Contract re-verified; SDD-consumer wiring left as a non-blocking open question |
| 0.3 | 2026-12-02 | Jesus Lara (with Claude) | §8 closed against rtk 0.48.0: forced `RTK_TEE_DIR` under `sandbox_dir`; rtk spawn failure → 127 + `rtk_error`; lost-output notice + `rtk_output_lost` + pin gate (escalate if no release passes); SDD consumers keep the rtk on PATH (owner); 0.48.0 command surface folded into the map; sanitizer `~` bypass filed as `issue:cb0be93c74eb` (re-filed as critical `issue:6f200c0c9ee8`) |
| 0.3.1 | 2026-12-02 | Jesus Lara (with Claude) | Feature ID reassigned FEAT-380 → FEAT-935 (ledger reservation `e614453f92`): FEAT-380 is already carried by `sandbox-hardening` and `tool-result-compression` (PR #1062, branch `feat-FEAT-380-tool-result-compression`), so this spec could not own its own index, branch or worktree. Migration doc path renamed to `wiki/migration/feat-935-rtk.md`. No tasks, index, branch or worktree existed under the old number. |
