# TASK-6695: Close the pre-engine allowlist bypasses and gate Monitor and Agent

**Feature**: FEAT-1064 — Harden the sdd-worker coder fallback gate (Bash writes, command matcher, mark forgery)
**Spec**: `sdd/specs/scripts-coder-fallback-gate-tech-debt.spec.md` (§3 M2 rules marked 0.2 and 0.3, §3 M3)
**Status**: done
**Priority**: critical
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6694
**Assigned-to**: host session (agent:sdd-fix:9040ec96)
**Discovered-from**: `issue:2e87824c98f9`
**Discovered-from**: `issue:0ec48d1391e6`

---

## Context

The post-close review of TASK-6694 reproduced six commands that `bash_violation` allowed and that changed files
outside `<root>/sdd/` with real bash (issue:2e87824c98f9, critical). Spec acceptance criterion 1 was not met. A
second finding (issue:0ec48d1391e6) is that the sdd-worker PreToolUse matcher never shows Monitor or Agent calls to the
gate.

| Case | Command | Why it ran |
|---|---|---|
| C1 | `printf -v x 'a[\x24(…)]'; test -v 'b[x]'` | `test -v` evaluates the subscript arithmetically and expands the stored `$(…)` |
| C2 | `printf -v HOME %s <root>/sdd; git status` | git reads `$HOME/.gitconfig` (`core.fsmonitor`) from `sdd/` |
| C3 | `git grep --no-index -lO'cmd' …` | only `startswith('-O')` was checked |
| C4 | `> sdd/uuid.py`, `cd sdd`, `python3 -c 'import uuid; …'` | `python -c` imports from its cwd first |
| C5 | `> sdd/-delete`, `cd sdd`, `find ../packages -delet?` | an unquoted glob became the `-delete` option |
| C6 | `> sdd/--pre=sh`, `cd sdd`, `rg --pr* x run.sh` | an unquoted glob became `--pre=sh` |

The coder attempt budget of TASK-6694 is exhausted, and `coder_fallback_gate.py` and `.claude/agents/` are
native-sandbox control files, so this task is implemented from the host.

---

## Scope

- `bash_violation`: deny a word with an unquoted `*`, `?` or `[` (a lone `[` stays allowed). `_scan_quotes` masks
  quoted or escaped glob characters, so the shape shows only live globs.
- `_program_violation`: `printf` with a leading option other than `--` denies; `test` / `[` with `-v` or `-R`
  denies; `find` and `rg` are no longer allowed; `parrot` and the `python -c` one-liner run only from the root
  in a command without `cd`.
- `_git_violation`: drop `grep` from `PRE_ENGINE_GIT`; detect `O` anywhere in a short-option cluster; track `-C`
  from the payload cwd, and require that directory to be the root and the command to have no `cd`.
- `_evaluate`: `SHELL_TOOLS = ("Bash", "Monitor")` (a Monitor `command` goes through `bash_violation`) and
  `SUBAGENT_TOOLS = ("Agent",)` (denied until a valid engine mark).
- `.claude/agents/sdd-worker.md`: Monitor joins the guarded `Bash|Monitor|Write|Edit|MultiEdit|NotebookEdit` entry, and a
  second PreToolUse entry `matcher: "Agent"` runs only the coder-gate line (review fix: the first `Monitor|Agent` entry
  left Monitor without the guard); `scripts/sdd/check_asset_sync.py --write` refreshes the packaged copy.
- Review fixes (spec 0.3, M2 rules 7-8): exact parrot flags with `--worktree` pinned to the root, ASCII-only
  descriptor numbers, unquoted tilde, `diff -l`, `sort -T`, git `--help` / `--ext-diff` / `--textconv`, and no
  file-tool writes to git metadata or configuration while the gate is active.
- Spec 0.2 (§3 M2 marked rules, §3 M3, §4 row, §5 criteria, revision history).
- Tests for every case above, and the frontmatter pin in `test_worker_prompt_orchestrator.py`.

**NOT in scope**:
- The Edit-tool rules (edits outside the root stay allowed; `.git/config` and hooks are already read-only under the
  native sandbox, `_denied_write_paths`).
- The shared worktree guard (`worktree_environment.hook_response`) and its matcher.
- `sdd-coder.md` and the codex / google twins.

---

## Files to Create / Modify

| File | Action |
|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py` | MODIFY |
| `packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py` | MODIFY |
| `packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py` | MODIFY |
| `.claude/agents/sdd-worker.md` | MODIFY |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md` | MODIFY (asset sync) |
| `sdd/specs/scripts-coder-fallback-gate-tech-debt.spec.md` | MODIFY (0.2) |

---

## Codebase Contract

Verified on the feature branch at `9e8cca4c21`:

- `coder_fallback_gate.py`: `bash_violation(command, *, root, cwd)`, `_program_violation(argv)`,
  `_git_violation(args)`, `_scan_quotes(command)`, `_short_has(arg, letter)`, `_long_prefix(arg, option)`,
  `_evaluate(payload, environ)`, `PRE_ENGINE_GIT` (with `"grep"`), `_FIND_ACTIONS`, `ALLOWED_SUMMARY`, `REASON`.
- `worktree_environment.hook_response`: `if payload["tool_name"] in {"Bash", "Monitor"}`, else a file tool that
  raises `ValueError("File tool requires a path")` without `file_path` / `notebook_path`.
- `installer._rendered_payload`: replaces every occurrence of `CODER_GATE_HOOK_LINE` (`bytes.replace`).
- `native_claude_sandbox._agent_hook_commands(path)`: every `command:` of the `hooks:` block, in file order.
- `native_claude_sandbox._denied_write_paths`: `git_dir / "config"`, `git_dir / "hooks"`, `config.worktree`.
- Does NOT exist: `SHELL_TOOLS`, `SUBAGENT_TOOLS`, `_outside_root`, `_GLOB_CHARS`, `_VARIABLE_TESTS`.

---

## Acceptance Criteria

- [x] C1-C6 and their neighbours are denied while the gate is active (`DENIED_BASH`), and each new case fails on the
  pre-fix gate.
- [x] git, parrot and python are denied from a cwd under `sdd/` and after `cd`; `git -C <root>` from `sdd/` is allowed.
- [x] A Monitor command is judged like Bash; a `ws` Monitor is allowed; Agent is denied until a valid engine mark.
- [x] The worker prompt's pre-engine commands still pass (`ALLOWED_BASH` unchanged plus quoted-glob cases).
- [x] `sdd-worker.md` puts Monitor in the guarded entry and gives `Agent` an entry with only the gate line;
  `check_asset_sync.py --check` passes.
- [x] (0.3) Every command of the codex and Claude review of `670e78d0df` is denied, and a file-tool write to git
  metadata or configuration is denied while the gate is active.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py -q`

Run from the worktree with `PYTHONPATH=packages/ai-parrot/src`. The packaged agent copy is checked by
`python3 -I scripts/sdd/check_asset_sync.py --check` (acceptance criterion 5).

---

## Test Specification

| Test | Assert |
|---|---|
| `test_pre_engine_bash_denied` (20 new cases) | C1-C6, `printf -vx`, `test -v`, `[ -v ]`, `[ ! -R ]`, `git grep`, `git log -pOcat`, `find`, `rg`, unquoted globs, `git -C sdd/r`, git / python / parrot after `cd` |
| `test_bash_allowed` (7 new cases) | quoted and escaped globs, `[ -d sdd ]`, `printf '%s\n' -v`, `printf -- -v`, `git log HEAD~3`, `cd sdd` |
| `test_tools_run_only_from_the_root` | git / python / parrot from `sdd/` denied, from the root allowed, `git -C <root>` from `sdd/` allowed |
| `test_glob_deny_reason` | the reason names the unquoted glob |
| `test_monitor_command_judged_like_bash` | denied write, allowed `sleep 15`, allowed `ws`, inactive `{}` |
| `test_agent_waits_for_the_engine` | denied while active, `{}` inactive and after a valid mark |
| `test_worker_frontmatter_wires_the_coder_fallback_gate` | hook lines `[guard, gate, gate, mark]`; Monitor sits in the guarded entry, the `Agent` entry holds only the gate line |
| `test_bash_denied` / `test_bash_allowed` (0.3 cases) | the review commands of spec §4 "0.3 review bypasses" |
| `test_edit_git_metadata_denied` | Writes to git metadata or configuration deny while active, `{}` inactive; a plain outside file is unaffected |
| `test_parrot_flags_cover_every_pre_engine_command` | `PRE_ENGINE_PARROT_FLAGS` has an entry for every `PRE_ENGINE_PARROT` command |

---

## Completion Note

Implemented from the host session (agent:sdd-fix:9040ec96), 2026-12-20.

**Commits**
- `670e78d0df`: the C1-C6 bypasses of issue:2e87824c98f9 (unquoted globs, `printf -v` / `test -v` / `-R`,
  `find` / `rg` / `git grep` dropped, `O` in any git short cluster, git / parrot / `python -c` only from the root
  without `cd`) and issue:0ec48d1391e6 (`SHELL_TOOLS` / `SUBAGENT_TOOLS`, first frontmatter entry).
- `643c315ae7`: the review fixes (spec 0.3, M2 rules 7-8).
- `5be13fcc6a`: Monitor moved into the guarded frontmatter entry; `Agent` keeps its own gate-only entry. The
  frontmatter of `.claude/agents/sdd-worker.md` is over the size an auto-mode edit may change, so the user applied
  the two matcher lines by hand; `check_asset_sync.py --write` refreshed the packaged copy.
- `08d6da8448`: spec 0.3 and this task's scope.

**Validation**: `test_coder_fallback_gate.py` + `test_worker_prompt_orchestrator.py`: 289 passed.
`check_asset_sync.py --check` clean, `parrot sdd task graph` clean, `parrot sdd lint apply` changed nothing.

**Adversarial review of `670e78d0df`** (codex and a Claude subagent, same neutral brief; claims spot-checked
against real bash / diff / git before acting):
- CONFIRM (fixed in `643c315ae7`): `>& ²` wrote a file named `²` (verified); `git -C ~+/.. status` ran in the
  parent (verified `~+` expansion); `diff -l` runs `pr` (verified); `sort -T` / `--temporary-directory`;
  `git --help` starts `man`; `git diff --ext-diff` / `--textconv` run configured commands;
  `parrot sdd coder preflight --worktree <other checkout>` started the planted `.mcp.json` server (reproduced by
  the reviewer); file-tool writes to git metadata (`commondir`, `core.fsmonitor`, `diff.external`).
- CONFIRM (fixed in `5be13fcc6a`): Monitor skipped the worktree guard (both reviewers).
- REJECT: "`git status` writes the index" (codex): the worker prompt needs `git status` before the engine
  answers, and the stat refresh writes git's own cache, whose content the caller cannot choose.
- REJECT: "`sort` is not on the allowlist, its checks are dead code" (Claude): wrong, `sort -k2 sdd/x` is in
  `ALLOWED_BASH` and passes.
- REJECT: `SendMessage` / `TaskStop` unmatched (Claude, open question): neither writes a file or runs a program,
  and with Agent refused until the engine answers there is no subagent to message.

**Remaining limit** (spec §7 Known Shortcuts): the allowlist judges the command text; a shell function or alias named
like an allowlisted program would run its own body.
