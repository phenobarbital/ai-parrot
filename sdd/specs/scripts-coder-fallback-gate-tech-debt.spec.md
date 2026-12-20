---
type: feature
status: approved
base_branch: dev
projects: [ai-parrot]
tags: [sdd-worker, coder-gate, hooks, security]
docs:
  policy: none
---

# Feature Specification — Harden the sdd-worker coder fallback gate (Bash writes, command matcher, mark forgery)

**Feature ID**: FEAT-1064
**Status**: approved
**Date**: 2026-12-20
**Author**: agent:sdd-fix:9040ec96

## 1. Problem

The brief `worker-coder-fallback-gate` (PR #2398) added a PreToolUse gate and a PostToolUse mark for `sdd-worker`
sessions (`packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py`). The gate is active while the launcher
verified `parrot-sdd-coder` reachable (`PARROT_SDD_CODER_PREFLIGHT=reachable`). Until `coder_begin_execution` or
`coder_plan` answers in the session, it is meant to block the sequential fallback: editing code, closing tasks and
`lint apply`. The review of HOTFIX-worker-coder-fallback-gate-3 found that the gate can be bypassed
(issue:2f5250bd0ac7, major):

- (a) Only `Write`/`Edit`/`MultiEdit`/`NotebookEdit` targets are checked. Bash writes outside `sdd/`
  (`echo >`, `sed -i`, `tee`, `cp`, `git apply`, `python -c`) pass while the gate is active.
- (b) `_is_fallback_command` matches word sequences. It misses `bash -c 'parrot sdd task close X'`, `sh -c`, `eval`,
  `$P sdd task close`, `parrot --quiet sdd task close` and `python -m parrot.sdd.cli`.
- (c) The mark `.sdd-coder/fallback-gate/<session>.json` has no integrity check and is writable through Bash.
  `echo '{"state":"engine"}' > <mark>` lifts the gate.

Found while writing this spec (same functions, same failure class): `_evaluate` and `record_mark` derive the root from
the payload `cwd` through `git rev-parse --show-toplevel`. The session can write `sdd/`, so it can create a nested
repository there (`sdd/.git`), `cd` into it and move the root. Paths in the real worktree then count as "outside the
root" (allowed), and a mark written under `sdd/` becomes the moved root's mark. `native_claude_sandbox._frozen_roots`
documents the same hazard and pins the roots in `PARROT_SDD_SANDBOX_ROOTS`, which `launch_worker` sets for every
launched worker, native and legacy modes alike.

## 2. Scope and worktree

One worktree from `origin/dev`. Two modules, both in `coder_fallback_gate.py` and its test file, applied in order.

The gate stays inactive unless `PARROT_SDD_CODER_PREFLIGHT=reachable`. A valid engine mark still lifts the gate for the
whole session. The Edit-tool rules are unchanged apart from the root they use.

**Sandbox note for the implementer.** `coder_fallback_gate.py` is a native-sandbox control file
(`native_claude_sandbox._control_files`). The worker session therefore cannot write it in the feature worktree. Coder
seats can, because they work in pool sub-worktrees, and the engine merge lands their commits. If a step needs the
worker session itself to write this file (self-implementation, `parrot sdd lint apply`), stop and hand that step to
the host. Do not try to lift the sandbox.

Non-goals:
- The prompt text in `.claude/agents/sdd-worker.md` (and its `.agents/` and `_assets/` twins). It still says the gate
  refuses edits outside `sdd/` and the fallback-only commands. The deny reasons added here name what is allowed, so the
  prompt needs no change. The files are host-protected.
- The `Agent` tool. Before the engine answers, a native subagent could also edit code. The gate's frontmatter matcher does
  not cover `Agent`, and whether the parent agent's frontmatter hooks fire for a subagent's tool calls has not been
  verified. Tracked as a follow-up ledger issue, not built here.
- Moving the mark out of the worktree. In legacy mode `CLAUDE_CODE_SHELL_PREFIX` wraps hook commands in the same
  Bubblewrap policy as Bash, so no location is writable by the mark hook but not by Bash in every mode. The mark is
  protected instead by refusing every Bash write outside `sdd/` (M2), the Edit rule (outside `sdd/`), and a validated,
  no-follow read (M1).
- Workers not started by `parrot sdd launch worker` (the gate is inactive there, as today).

## 3. Module breakdown and interface skeletons

### M1 — Frozen project root and validated engine mark

issue:2f5250bd0ac7 (c), plus the root-steering hazard in §1

- `packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py`:
  - New module constant `ROOTS_ENV = "PARROT_SDD_SANDBOX_ROOTS"`. It mirrors `native_claude_sandbox.ROOTS_ENV`; do not
    import `native_claude_sandbox`, the hook must stay light. A test pins the two values equal.
  - New `project_root(payload, environ)`. Resolution order:
    1. The first part of `environ[ROOTS_ENV]`, when the value splits on `os.pathsep` into exactly three non-empty parts.
       Use it regardless of the payload `cwd`.
    2. `environ["CLAUDE_PROJECT_DIR"]`, when it names an existing directory.
    3. `worktree_root(payload cwd or os.getcwd())` (today's behaviour).

    The result is canonical (`os.path.realpath`).
  - `record_mark(payload, *, environ=None)`: `environ=None` means `os.environ`. It uses `project_root`, writes
    `"preflight"` from `environ`, and treats an existing mark as already recorded only when `_valid_mark` accepts it.
    An invalid existing mark is overwritten. `main()` passes `os.environ` in both modes.
  - `_evaluate(payload, environ)` uses `project_root(payload, environ)` for the mark and the Edit rule.
    `gate_decision` passes its `environ` through. Relative Edit targets still resolve against the payload `cwd`.
  - `_read_mark(path)` opens with `os.O_RDONLY | os.O_NOFOLLOW`. A symlink, a non-regular file, unreadable content or
    a non-object returns `None`.
  - New `_valid_mark(mark, session_id)`. True only when `mark["schema"] == 1`, `mark["session_id"] == session_id`,
    `mark["state"]` is `"engine"` or `"engine_fallback"` and `mark["tool"]` is in `ENGINE_TOOLS`. Only a valid mark lifts
    the gate.
  - The module docstring says the root is frozen and the mark is validated.
- `packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py`:
  - Add an autouse fixture that deletes `PARROT_SDD_SANDBOX_ROOTS` and `CLAUDE_PROJECT_DIR` from the environment.
    The tests run inside worker sessions where both are set; without the fixture, `record_mark` would write into the
    real worktree.
  - Add the M1 tests listed in §4. Existing tests keep passing unchanged.

```python
# packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py  (additions / changed signatures)
ROOTS_ENV = "PARROT_SDD_SANDBOX_ROOTS"  # mirrors native_claude_sandbox.ROOTS_ENV (root, git dir, primary)

def project_root(payload: Mapping[str, Any], environ: Mapping[str, str]) -> Path:
    """Return the canonical worktree root the gate and the mark use: frozen launcher root, then
    CLAUDE_PROJECT_DIR, then the git top-level of the payload cwd."""

def record_mark(payload: dict[str, Any], *, environ: Mapping[str, str] | None = None) -> Path | None: ...

def _valid_mark(mark: Mapping[str, Any], session_id: str) -> bool: ...

def _evaluate(payload: dict[str, Any], environ: Mapping[str, str]) -> dict[str, Any]: ...
```

### M2 — Fail-closed Bash allowlist while the gate is active

issue:2f5250bd0ac7 (a), (b), (c, Bash path)

- `packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py`: replace the Bash branch of `_evaluate` with
  `bash_violation(command, root=..., cwd=...)`, which returns `None` (allowed) or a short reason (denied). It runs only
  while the gate is active. A denial returns `_deny(f"coder fallback gate: {detail}. {ALLOWED_SUMMARY} {REASON}")`, where
  `ALLOWED_SUMMARY` is a module constant naming what may run before the engine answers. `_is_fallback_command`, the old
  `_segments`, `FALLBACK_COMMANDS`, `FALLBACK_SCRIPTS` and `_ASSIGNMENT_RE` are removed when nothing else uses them
  (`git grep` first). A `ValueError` from tokenising (unbalanced quotes) propagates, so `gate_decision` fails closed
  with its existing "could not verify" reason. Rules, in order (the first hit denies):
  1. **Raw backstop.** Remove `'`, `"` and `\` from the command and collapse whitespace runs to one space. Deny if the
     result contains any of `RAW_DENY_PATTERNS = ("sdd task close", "close_task.sh", "sdd lint apply", "parrot.sdd.cli",
     ".sdd-coder", "fallback-gate")`.
  2. **Opaque constructs.** Deny a newline or carriage return, a backtick, `$(`, `<(`, `>(` or `<<` (heredoc and here-string).
  3. **Tokens.** `shlex.shlex(command, posix=True, punctuation_chars=True)`, `whitespace_split = True`,
     `commenters = ""`. Deny any token that starts with `#`; comments are refused while the gate is active. Separators
     allowed: `;`, `&&`, `||`, `|`. Redirection operators: `>`, `>>`, `>|`, `&>`, `&>>`, `<`, `>&`, `<&`; each takes
     the next token as its target. A digit-only token right before a redirection operator is a file-descriptor number.
     Any other punctuation token (`&`, `|&`, `;;`, `;&`, `(`, `)`, `<>`, …) denies.
     **Unquoted globs (0.2).** A word with an unquoted `*`, `?` or `[` denies (a lone `[` is the `test` program):
     a file name planted under `sdd/` would otherwise become an argument (`find . -delet?`, `rg --pr*`).
  4. **Assignments.** Deny any `NAME=value` word in command position, whether leading or bare.
  5. **Program allowlist.** The first word must be a bare name (no `/`, `$`, `*`, `?`, `[`, `{`, `}`) from the list below.
     Anything else denies: `bash`, `sh`, `eval`, `exec`, `source`, `.`, `env`, `xargs`, `timeout`, `sed`, `awk`,
     `perl`, `tee`, `cp`, `mv`, `rm`, `mkdir`, `touch`, `ln`, `patch`, `pytest`, `uv`, `wikitoolkit` and so on.
     - `PRE_ENGINE_PROGRAMS` (any arguments): `printenv`, `sleep`, `echo`, `printf`, `true`, `false`, `test`, `[`,
       `pwd`, `basename`, `dirname`, `realpath`, `readlink`, `which`, `wc`, `cat`, `head`, `tail`, `ls`, `stat`,
       `cut`, `tr`, `diff`, `cmp`, `grep`, `jq`. (0.2) `printf` with a leading option other than `--` denies (`printf -v NAME` assigns a
       variable), and `test` / `[` with a `-v` or `-R` operand denies: a variable test evaluates an array subscript
       arithmetically, which runs a substitution stored in a variable.
     - `cd` with at most one argument.
     - `date` without `-s` / `--set…`; `sort` without `-o…` / `--output…` / `--compress-program…`. (0.2) `find`
       and `rg` are not allowed: their option checks were bypassed through globs.
     - `git`: before the subcommand, only `-C <path>` and `--no-pager` are allowed; any other option (`-c`, `--exec-path`,
       `--git-dir`, …) denies. The subcommand must be in `PRE_ENGINE_GIT = ("status", "log", "diff", "show", "rev-parse",
       "ls-files", "ls-tree", "blame", "describe", "merge-base", "rev-list", "show-ref", "for-each-ref", "cat-file")`,
       or be `branch --show-current` or `worktree list` (optionally `--porcelain`). An argument `--output`,
       `--output=…`, a short-option cluster containing `O`, or `--open-files-in-pager…` denies. (0.2) `grep` is no
       longer allowed (`-lO<cmd>` ran a command), and git starts in the payload cwd moved by each `-C`: that directory
       must be the root itself and the command must not contain `cd`, because a repository nested under `sdd/`
       brings its own `core.fsmonitor`.
     - `parrot`: the next three words must be one of `PRE_ENGINE_PARROT = (("sdd", "coder", "preflight"),
       ("sdd", "worktree", "root"), ("sdd", "lint", "check"))`. Nothing may sit between `parrot` and `sdd`.
       (0.2) Only from the root, in a command without `cd`.
     - `python` / `python3`: exactly `-c <code>`, where `<code>.strip()` is in `UUID_ONE_LINERS = ("import uuid;
       print(uuid.uuid4())", "import uuid;print(uuid.uuid4())")`. This is the execution-id command of the worker prompt.
       (0.2) Only from the root, in a command without `cd`: `python -c` imports from its cwd first.
  6. **Redirections.** `<` takes any target. `>&` / `<&` with a digit-only or `-` target duplicate a descriptor and are
     allowed. Every other redirection writes:
     - Allowed when the target is `/dev/null`, `/dev/stdout` or `/dev/stderr`.
     - Otherwise allowed only when the target contains none of `$`, `~`, `*`, `?`, `[`, `{`, `}`, the command has no
       `cd`, and `os.path.realpath(Path(cwd) / target)` lies under `os.path.realpath(root / "sdd")`. `cwd` is the payload
       cwd, and an absolute target is used as is.
     - Everything else denies.
  7. **Review of TASK-6695 (0.3).** Each of these was reproduced by the codex or Claude review of `670e78d0df`:
     - `parrot`: each `PRE_ENGINE_PARROT` command takes only its own flags, `PRE_ENGINE_PARROT_FLAGS` (preflight:
       `--json`, `--timeout`, `--worktree`; worktree root: `--root`; lint check: `--worktree`, `--base`, `--path`,
       `--deadline-s`), written out in full (argparse also takes `--work`). A value may not start with `-`, and a
       `--worktree` value must resolve to the root: `coder preflight --worktree <path>` starts the MCP server named in
       that checkout's `.mcp.json`.
     - A file-descriptor number is ASCII digits only: `"²".isdigit()` is true in Python, and bash wrote `>& ²` to a
       file named `²`.
     - An unquoted tilde (`~` at the start of a word, after `=` or after `:`) denies: `git -C ~+/..` is the root as
       text but its parent in bash.
     - `diff -l` / `--paginate` denies (it runs `pr`); `sort -T` / `--temporary-directory` denies (temporary
       files outside `sdd/`).
     - `git`: `--help` (starts the manual viewer), `--ext-diff` and `--textconv` (run configured commands) deny,
       GNU abbreviations included.
  8. **File tools (0.3).** While the gate is active, a Write/Edit/MultiEdit/NotebookEdit target that is git metadata or
     git configuration denies: a path at or through a `.git` entry, a `.gitconfig` file or anything under
     `.config/git/`, checked on the path as given and as resolved. A planted `commondir`, `core.fsmonitor` or
     `diff.external` would otherwise run through the allowed `git status` / `git diff`.
- `packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py`: add the M2 tests in §4. In `test_bash_allowed`, the case
  `"echo 'parrot sdd task close'"` moves to the denied cases; the raw backstop refuses it by design.

```python
# packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py  (additions)
RAW_DENY_PATTERNS: tuple[str, ...] = (...)
PRE_ENGINE_PROGRAMS: frozenset[str] = frozenset(...)
PRE_ENGINE_GIT: tuple[str, ...] = (...)
PRE_ENGINE_PARROT: tuple[tuple[str, str, str], ...] = (...)
UUID_ONE_LINERS: tuple[str, ...] = (...)
ALLOWED_SUMMARY: str = "..."

def bash_violation(command: str, *, root: Path, cwd: Path) -> str | None:
    """Return why the command may not run before the engine answered, or None when it may.

    Raises:
        ValueError: The command cannot be tokenised (unbalanced quotes); the caller fails closed.
    """
```

Depends on M1 (`project_root` supplies `root`).

### M3 — Monitor and Agent while the gate is active (0.2)

issue:0ec48d1391e6

The sdd-worker PreToolUse matcher was `Bash|Write|Edit|MultiEdit|NotebookEdit`, so a Monitor command (a shell
command) and an Agent call (a subagent whose own tool calls never reach this gate) ran unjudged before the engine
answered.

- `coder_fallback_gate.py`: `SHELL_TOOLS = ("Bash", "Monitor")`, so a Monitor `command` is judged by `bash_violation`
  (a `ws` Monitor carries no command and is allowed). `SUBAGENT_TOOLS = ("Agent",)` is denied until a valid engine
  mark exists.
- `.claude/agents/sdd-worker.md` and its packaged `_assets` copy (`check_asset_sync.py --write`): Monitor joins the
  guarded entry `matcher: "Bash|Monitor|Write|Edit|MultiEdit|NotebookEdit"` (worktree guard, then gate), as in the
  launcher's session settings (`native_claude_sandbox.py`), and a second PreToolUse entry `matcher: "Agent"` runs only
  the coder-gate hook line. Agent needs its own entry because the shared worktree guard treats every tool other than
  Bash and Monitor as a file tool and denies a call without `file_path`. (0.3: the 0.2 `Monitor|Agent` entry left
  Monitor commands without the guard.) A `ws` Monitor carries no command: the gate allows it, the guard denies it.

## 4. Test specification

Unit tests on `gate_decision` / `record_mark` with the existing `git_worktree` fixture (a `git init` temp dir) and
explicit `environ` mappings. No subprocess other than `git`; every test is hermetic and fast.

| Test | Module | Checks |
|---|---|---|
| roots env constant | M1 | `gate.ROOTS_ENV == native_claude_sandbox.ROOTS_ENV` |
| frozen root wins over cwd | M1 | with `PARROT_SDD_SANDBOX_ROOTS` naming the worktree, a payload `cwd` inside a nested `git init` under `sdd/` still denies an Edit to `<worktree>/packages/x.py`, and `record_mark` writes under the frozen root |
| CLAUDE_PROJECT_DIR fallback | M1 | without the roots env, `CLAUDE_PROJECT_DIR` is the root; a malformed roots value (two parts, empty part) falls through |
| forged mark ignored | M1 | `{"state": "engine"}` written by hand does not lift the gate; a full mark carrying another `session_id` does not either |
| symlinked mark ignored | M1 | a mark path that is a symlink to a valid mark does not lift the gate |
| invalid mark overwritten | M1 | `record_mark` replaces a forged existing mark with a valid one |
| Bash denied | M2 | `bash -c 'parrot sdd task close X'`, `sh -c 'echo x > packages/a.py'`, `eval "parrot sdd task close X"`, `P=parrot; $P sdd task close X`, `$P sdd task close X`, `parrot --quiet sdd task close X`, `python -m parrot.sdd.cli task close X`, `python3 -c 'open("packages/a.py", "w")'`, `echo x > packages/a.py`, `printf x >> packages/a.py`, `sed -i s/a/b/ packages/a.py`, `tee packages/a.py`, `cp /tmp/x packages/a.py`, `git apply /tmp/p.diff`, `git checkout -- packages/a.py`, `git -c core.pager=cat log`, `git log --output=packages/a.py`, `echo '{"state":"engine"}' > .sdd-coder/fallback-gate/s1.json`, `echo x > sdd/../packages/a.py`, `cd packages && echo x > a.py`, `echo x > $HOME/a`, a command with an embedded newline, a backtick or `$(…)` substitution, a heredoc, `sleep 1 & ls`, `( ls )`, `/usr/bin/cat x`, `sleep 15 # wait`, `env ls`, `find . -delete`, `sort -o packages/a.py x`, `rg --pre cat x`, `echo 'parrot sdd task close'` |
| Bash denied through a symlink | M2 | with `sdd/link` → `../packages`, `echo x > sdd/link/a.py` denies |
| Bash allowed | M2 | `printenv PARROT_SDD_CODER_PREFLIGHT`, `sleep 15`, `python3 -c 'import uuid; print(uuid.uuid4())'`, `cat /proc/sys/kernel/random/uuid`, `git status`, `git -C <root> log --oneline -5`, `git rev-parse --show-toplevel && git branch --show-current`, `ls -la sdd/tasks`, `grep -n x packages/a.py`, `jq .tasks sdd/tasks/index/x.json > /dev/null 2>&1`, `jq . sdd/tasks/index/x.json > sdd/tasks/index/x.json.tmp`, `cat x \| head -5`, `parrot sdd lint check`, `parrot sdd coder preflight --json` |
| deny reason | M2 | a denied Bash command's reason starts with `coder fallback gate:` and contains `ALLOWED_SUMMARY` |
| inactive and unlocked | M2 | with the gate inactive, or after a valid engine mark, every denied command above returns `{}` |
| unbalanced quote | M2 | still fails closed with "could not verify" (existing test, unchanged) |
| 0.2 bypasses | M2 | denied: C1-C6 of issue:2e87824c98f9 (`printf -v` / `test -v`, a `HOME` override, `git grep -lO…`, unquoted globs, `find`, `rg`), `git -C sdd/r status`, and `git` / `parrot` / `python3 -c` after `cd` or from a cwd under `sdd/`; allowed: quoted or escaped globs, `printf -- -v`, `git log HEAD~3`, `git -C <root>` from `sdd/` |
| 0.3 review bypasses | M2 | denied: `parrot sdd coder preflight --worktree <outside>` / `--work=` / `--json=1`, `lint check --worktree <outside>`, an unknown parrot flag, `>& ²`, `git -C ~+/.. status`, `cat ~/x`, `diff -l` / `--paginate`, `sort -T` / `--temporary-directory`, `git log --help`, `git diff --ext-diff`, `git log -p --textconv`; allowed: preflight / lint check with `--worktree <root>`, `worktree root --root <path>`, `>&2`, quoted `~`, `diff -u`, `sort -k2`, `git diff --no-ext-diff` |
| git metadata | M2 | a Write to a `.git/…/commondir`, a repository `.git/config`, a `.gitconfig`, `.config/git/config`, a nested `sdd/r/.git/config` or `<root>/.git` denies while active and returns `{}` inactive; a plain file outside the root is unaffected |
| Monitor and Agent | M3 | a Monitor `command` is judged like Bash, a `ws` Monitor is allowed, Agent is denied until a valid mark; the frontmatter puts Monitor in the guarded entry and gives `Agent` an entry with only the gate line (0.3) |

### Validation Contract

tests:
- packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py
- packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py
markers: none

### Validation Notes

Run from the worktree with `PYTHONPATH=packages/ai-parrot/src`. `test_worker_prompt_orchestrator.py` imports the gate
module (frontmatter matcher pin) and must stay green.

## 5. Acceptance criteria

- [ ] While the gate is active, no Bash command writes a file outside `<root>/sdd/` (except `/dev/null`, `/dev/stdout`, `/dev/stderr`): redirections, writer programs, interpreters and shell wrappers are refused (2f5250bd0ac7 a).
- [ ] `bash -c`, `sh -c`, `eval`, a variable program name, `parrot --quiet sdd task close` and `python -m parrot.sdd.cli` are refused while the gate is active (2f5250bd0ac7 b).
- [ ] A hand-written, wrong-session or symlinked mark does not lift the gate, and no Bash command can write the mark while the gate is active (2f5250bd0ac7 c).
- [ ] The root comes from `PARROT_SDD_SANDBOX_ROOTS` (then `CLAUDE_PROJECT_DIR`, then the cwd's git top-level) for both the gate and the mark; a nested repository under `sdd/` cannot move it.
- [ ] The commands the worker prompt runs before the engine answers still pass: `printenv PARROT_SDD_CODER_PREFLIGHT`, `sleep 15`, both UUID commands, read-only `git` and file reads.
- [ ] With `PARROT_SDD_CODER_PREFLIGHT` unset or not `reachable`, or after a valid engine mark, the gate returns `{}` for every tool call (unchanged).
- [ ] Every Bash denial names the offending construct and what is allowed before the engine answers.
- [ ] (0.2) The six bypasses of issue:2e87824c98f9 are refused, and git, parrot and python run only from the root in a command without `cd`.
- [ ] (0.2) While the gate is active, a Monitor command is judged like Bash and an Agent call is refused (issue:0ec48d1391e6).
- [ ] (0.3) The review bypasses of M2 rule 7 are refused, file tools cannot write git metadata or configuration while the gate is active, and Monitor commands get the worktree guard as well as the gate.
- [ ] No new dependency; no change to `native_claude_sandbox.py`, `installer.py` or `cli.py`. `.claude/agents/sdd-worker.md` and its packaged copy change only by the M3 matcher entries (0.3).

## 6. Codebase contract

Verified on origin/dev `768cdcad7d`:

- `packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py`: `MARK_DIR` (28), `ENGINE_TOOLS` (29),
  `EDIT_TOOLS` (34), `FALLBACK_COMMANDS` (36), `FALLBACK_SCRIPTS` (40), `_SESSION_RE` (41), `_ASSIGNMENT_RE` (42),
  `REASON` (43), `def worktree_root(cwd: str | Path) -> Path` (51), `def mark_path(root: Path, session_id: str) -> Path`
  (69), `def engine_outcome(tool_name: str, tool_response: Any) -> tuple[str, str] | None` (96),
  `def _read_mark(path: Path) -> dict[str, Any] | None` (115), `def record_mark(payload: dict[str, Any]) -> Path | None`
  (123, root from `worktree_root(payload cwd)` at 129, `os.environ.get(PREFLIGHT_ENV, "")` at 141),
  `def _deny(reason: str = REASON)` (159), `def _fail_closed(exc)` (169), `def _segments(command: str)` (173),
  `def _is_fallback_command(command: str) -> bool` (185), `def _edit_target(payload)` (198),
  `def _evaluate(payload: dict[str, Any]) -> dict[str, Any]` (205, root at 208, mark at 209, Edit branch 213, Bash
  branch 228), `def gate_decision(payload, *, environ: Mapping[str, str])` (235), `def main(argv=None)` (245).
- `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py`: `ROOTS_ENV = "PARROT_SDD_SANDBOX_ROOTS"` (45),
  `_frozen_roots` (283), `native_root_env` (300), set for every launched worker in `launch_worker`
  (`env.update(native_root_env(cwd))`, before the legacy/native branch).
- `packages/ai-parrot/src/parrot/sdd/scripts/coder_preflight.py`: `PREFLIGHT_ENV = "PARROT_SDD_CODER_PREFLIGHT"` (38).
- `packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py`: fixture `git_worktree`, helpers `_edit`, `_bash`,
  `_denied`, `test_bash_denied` / `test_bash_allowed` parametrized lists, `test_unbalanced_quote_fails_closed`.
- `packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py`: imports `coder_fallback_gate` and
  pins `ENGINE_TOOLS` in the frontmatter matcher.
- Does NOT exist: `project_root`, `bash_violation`, `_valid_mark`, `ROOTS_ENV` in `coder_fallback_gate`, any
  `environ` parameter on `record_mark` or `_evaluate`.

## 7. External dependencies and risks

No new packages. Risks:
- An allowlist can refuse a harmless command the worker runs before the engine answers. The cost is one denied call
  whose reason names the allowed set. The window ends at the first successful `coder_begin_execution`.
- `shlex` and bash can disagree on exotic syntax. Rules 1–4 refuse the constructs where they differ (substitutions,
  heredocs, newlines, comments, subshells, background jobs, assignments), and the raw backstop covers the fallback
  commands themselves.
- `CLAUDE_PROJECT_DIR` is only a fallback. Launched workers always carry `PARROT_SDD_SANDBOX_ROOTS`.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M2 | allowlist judged on the command text, not on the process | a function or alias named like an allowlisted program in the shell snapshot runs its own body | the gate moves into the sandbox wrapper itself |

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-20 | agent:sdd-fix:9040ec96 | From issue:2f5250bd0ac7 (/sdd-fix, `fixgroup:f0549a702a89`); adds the frozen-root fix found while writing it |
| 0.2 | 2026-12-20 | agent:sdd-fix:9040ec96 | issue:2e87824c98f9 (six allowlist bypasses found by the TASK-6694 review) and issue:0ec48d1391e6 (Monitor and Agent): unquoted globs, `printf` / `test` variable rules, git / parrot / python only from the root, `find` / `rg` / `git grep` dropped, M3 (TASK-6695) |
| 0.3 | 2026-12-20 | agent:sdd-fix:9040ec96 | Codex and Claude review of TASK-6695 (`670e78d0df`): M2 rules 7-8 (exact parrot flags, ASCII descriptor numbers, tilde, `diff -l`, `sort -T`, git `--help` / `--ext-diff` / `--textconv`, git metadata writes) and Monitor in the guarded M3 entry |
