---
type: feature
base_branch: dev
projects: [core]
tags: [security, shell-tool]
docs:
  policy: none
---

# Feature Specification: Sandbox Escapes — CommandSanitizer Path Checks (`~`, Glued Paths, Globs, Redirections) and ShellTool `work_dir` / `env`

**Feature ID**: FEAT-939
**Date**: 2026-12-02
**Author**: Jesus Lara (with Claude)
**Status**: approved

---

## 1. Motivation & Business Requirements

### Problem Statement

Resolve `issue:6f200c0c9ee8` (critical vulnerability, re-filed from `issue:cb0be93c74eb`).

With a `sandbox_dir` policy, `CommandSanitizer._check_path_sandbox`
(`packages/ai-parrot/src/parrot/security/command_sanitizer.py:935`) lets any path argument that
starts with `~` escape the sandbox. ShellTool runs commands through `/bin/sh -lc`
(`parrot_tools/shell_tool/actions.py:14`), and the shell expands a leading `~` to the service
user's home before the command runs. The sanitizer never expands it:

- `~/.bashrc` is not absolute, so it is resolved as `<sandbox>/~/.bashrc`, which lies inside the
  sandbox, and the check passes.
- A bare `~` or `~user` token has no `/`, so the `if "/" not in token ...: continue` guard skips it.

Re-verified on `dev` (`021ec3ff57`, 2026-12-02, validation only, nothing executed) —
`CommandSanitizer(SecurityPolicy.<level>(sandbox_dir=<dir>)).validate(cmd)` returns `ALLOWED` at
both MODERATE and PERMISSIVE for `cat ~/.bashrc`, `cat ~/.ssh/known_hosts`, `cat ~`, `ls ~`,
`cp ~/x ./`, `cat ~root/x`, `cat ~nosuchuser/x` and `cat ~+/x`. Controls (`cat /opt/x`,
`cat ../../.bashrc`) are denied. RESTRICTIVE is not affected in practice (`cat` is not in its
allowlist), but the code path is shared.

`sandbox_dir` is the confinement boundary for agent-driven shell commands: a prompt-injected agent
can read or copy anything the service user can read under its home (SSH keys, cloud credentials,
`.env` files) despite the configured policy.

#### Rev 0.2 — ShellTool `work_dir` and `env` (`issue:3620bd888c1c`)

Resolve `issue:3620bd888c1c` (critical vulnerability, found while fixing the issue above). ShellTool
validates only the command string. Two LLM-facing arguments change what that string means at run
time and are never checked against `sandbox_dir`:

1. **`work_dir`** — `ShellToolArgs.work_dir`, `CommandObject.work_dir` and `PlanStep.work_dir`.
   `ShellTool._execute` defaults it to `os.getcwd()` (`tool.py:87,98`), and a per-command or
   per-step value overrides it unchecked (`tool.py:178,232`). The sanitizer resolves relative tokens
   against `sandbox_dir` and skips bare names, but the subprocess runs in `work_dir`
   (`models.py:192,275`), so `work_dir=<anywhere>` + `cat secret.txt` reads any file.
2. **`env`** — `ShellToolArgs.env` / `CommandObject.env` / `PlanStep.env`, merged over
   `os.environ` for the subprocess (`models.py:181-182`). `RunCommand` runs `/bin/sh -lc`, a login
   shell that sources `$HOME/.profile`, and `ListFiles` resolves `ls` through `PATH`.

Re-verified on the FEAT-939 branch (`2ab58668e8`, 2026-12-02, process `HOME` pinned to a temp dir,
harmless scratch files only), at MODERATE and PERMISSIVE with `sandbox_dir=<tmp>/srv/work`:

- `work_dir=<tmp>/outside` + `cat secret.txt` (tool-level, per-command and plan-step) → runs and
  prints the file outside the sandbox.
- `env={"HOME": <sandbox>}` + `echo hi`, with a `.profile` planted in the sandbox → prints
  `PROFILE-RAN`: the login shell ran code the sanitizer never saw. A plan `write_file` step can plant
  that file, so this is a full sanitizer bypass, not only a `~` redirect.
- `env={"PATH": "<sandbox>/bin:..."}` + `ls` → runs a planted `<sandbox>/bin/ls`, defeating the
  command allowlist.

MODERATE also allows `python3`, `pip`, `node`, `npm` and `git`, whose `PYTHONPATH`, `NODE_OPTIONS`,
`GIT_CONFIG_*` and `XDG_CONFIG_HOME` hooks load code the same way.

#### Rev 0.3 — glued paths, globs, redirections and bare symlinks (`issue:0cbd4c82688f`, `issue:5ecad43d6fe7`, `issue:7f05aaf6b531`, `issue:303def078376`)

The user folded these into FEAT-939 instead of a new feature: all three are gaps in
`_check_path_sandbox` and PR #2230 was still open. Layer 5 only checked whole `shlex` tokens that
looked like paths, so the shell could reach paths it never saw:

1. **Glued paths** (`issue:0cbd4c82688f`). Tokens starting with `-` were skipped (`sort -o/abs`,
   `grep -f/abs`, `grep -rf/abs`). `key=/abs` resolved as one relative name (`cat x=/abs`,
   `--file=/abs`). A bare `..` was skipped. Under PERMISSIVE, `$HOME/x` and `${HOME}/x` resolved as the
   literal `<sandbox>/$HOME/x`.
2. **Globs** (`issue:5ecad43d6fe7`). `/bin/sh` (dash) lets a component that starts with `.` match `.`
   and `..`, so `./.[.]/x`, `.?/x` and `.*` climb out of the sandbox while the literal path stays inside.
   Any glob can also match a symlink that leaves the sandbox.
3. **Redirections** (`issue:7f05aaf6b531`, filed while fixing 1). `shlex` does not split on `<` / `>`,
   so `echo x >/abs`, `echo x>/abs`, `echo x >~/.profile` and `cat </abs` reached Layer 5 as one token
   resolved inside the sandbox. MODERATE allows output redirection, and the login shell sources
   `~/.profile`, so this plants code that runs on the next ShellTool call.
4. **Bare-name symlinks** (`issue:303def078376`, folded in after the review of the first
   implementation). A word without `/` that does not start with `.` or `~` was never resolved, so a
   symlink in the working directory that leaves the sandbox (`cat link`, `cp -t linkdir x`,
   `cd linkdir` at PERMISSIVE) was followed. `git clone`, `tar x` and `cp -r` import such links.

Re-verified on `fb7ae348fe` (validation only, nothing executed). With `sandbox_dir`, every form above
is ALLOWED at MODERATE and PERMISSIVE. The one exception is `$HOME`, which MODERATE holds for review.

The review of the first rev 0.3 implementation (codex and a Claude subagent) also found that its glob
expansion (`glob.iglob`) was unbounded: `*/` × 10 over three symlinks looping back into the sandbox
took 1.5 s and grew exponentially, and `*/` × 1000 raised `RecursionError`. It also scanned a
here-document body as arguments, so `cat <<'EOF'` with a literal `$HOME` in the body was denied.

### Goals

- A path argument that starts with `~` is checked against `sandbox_dir` as the path the shell will
  actually use (`os.path.expanduser`), whether or not it contains a `/`.
- A `~` form the sanitizer cannot resolve (unknown `~user`, and the `~+` / `~-` / `~N` forms only
  some shells expand) is **denied**, never skipped.
- A `~/...` path that expands inside the sandbox (the sandbox lives under the home directory) is
  still allowed.
- `CommandSanitizer.validate_path()` gets the same behaviour for free (it calls
  `_check_path_sandbox`).
- Regression tests at MODERATE and PERMISSIVE.

Rev 0.2 (`issue:3620bd888c1c`), all only when the policy sets `sandbox_dir`:

- ShellTool's working directory defaults to `sandbox_dir`, not `os.getcwd()`.
- Every `work_dir` (tool-level, per-command, per-plan-step) is resolved and must land inside
  `sandbox_dir`. A relative tool-level value is relative to `sandbox_dir`, and a relative per-command
  or per-step value to the tool-level directory. A violation raises `CommandSecurityError` before
  anything runs. The subprocess gets the resolved absolute path, so the check and the run use the
  same directory.
- `CommandSanitizer.validate(command, cwd=...)` resolves relative path arguments against the real
  working directory, and denies a `cwd` outside the sandbox.
- LLM-supplied `env` keys must be in an allowlist (locale, terminal and color flags, `CI`, and Python
  output-only flags). Any other key (`HOME`, `PATH`, `LD_*`, `BASH_ENV`, `GIT_*`, ...) raises
  `CommandSecurityError`. Deployers extend the list on a `SecureShellMixin` subclass.
- Without `sandbox_dir`, `work_dir` and `env` behave exactly as today.
- Regression tests at MODERATE and PERMISSIVE.

Rev 0.3 (`issue:0cbd4c82688f`, `issue:5ecad43d6fe7`, `issue:7f05aaf6b531`, `issue:303def078376`),
all only when the policy sets `sandbox_dir`:

- Layer 5 reads the command with `/bin/sh` word rules (`_shell_words`). Quotes and escapes are
  removed, words split on unquoted `| & ; < > ( )`, and every redirection target is checked as a path.
  `2>&1` and `/dev/null` stay allowed.
- Values glued to a short flag (after a run of option letters) and values after any `=` are checked
  when they look like paths. A value made only of `/` is a separator (`cut -d/`), not a path. Bare `.`
  and `..` are checked.
- Fail closed where the shell picks the path: deny a word with a `$` or backtick expansion, bash brace
  expansion, an unquoted bracket glob, or a glob component that starts with `.`. Expand any other
  unquoted `*` / `?` glob under the base directory and check every match. Quoted patterns
  (`grep '.*err'`, `awk '{print $1}'`) are literal and stay allowed.
- Globs expand one path component at a time, without recursion, under a budget of 10,000 directory
  entries shared by every glob of one command. A command that needs more gets a reason and is not
  allowed (NEEDS_REVIEW), so validation stays bounded.
- A bare name (whole word, after a run of option letters, or after `=`) that is a symlink in the
  working directory is resolved and checked. A bare name that does not exist is not a path.
- A here-document body is stdin, not arguments, but it is skipped only when every shell ends it at the
  same line and keeps it literal: a quoted, plain delimiter (`<<'EOF'`, `<<-"END"`), no `((` in the
  command and no comment on the `<<` line. Any other body (unquoted, `$'…'` or CRLF delimiters, a
  `<<` in a comment or in bash arithmetic) is checked like ordinary words, which fails closed. `$[`
  (bash arithmetic) counts as an expansion. A NUL byte is refused, never raised.
- A `#` that starts a word begins a comment that ends at the newline. A command holding `#` is read
  twice, with comments kept as words and with them dropped the way `/bin/sh` drops them, and the
  words of both readings are checked: a quote or backslash inside a comment cannot hide the next
  line, and a `#` the shell reads literally (`${a:- #}`, `<(true)#x`) still has its line checked.
  The reading that drops comments starts one at every word-initial `#`, also right after a
  subshell's `)` (`(cat f)#it's`).
- An unquoted backslash-newline is removed before words are split, as the shell removes it: it does
  not open or quote a word (`cat f \<newline>#it's` is a comment), and it is also removed inside an
  operator (`(\<newline>(` is arithmetic, `<<\<newline>-` is `<<-`) and after `$`
  (`$\<newline>HOME` is an expansion).
- Relative candidates resolve against the rev 0.2 `base` (the command's working directory), while
  containment is still checked against the sandbox root.
- Regression tests at MODERATE and PERMISSIVE.

### Non-Goals (explicitly out of scope)

- Rev 0.1 and 0.2 left out paths glued to flags, `key=` values, bare `..`, `$HOME` and dot-globs.
  Rev 0.3 folds them in (see above).
- Rev 0.3: which flags take an argument. A value glued to a flag is checked as written, so a rare
  separator that looks like a path (`sed -es/a/b/`) can be denied. Write it as a separate argument.
- Rev 0.3 left out, and rev 0.5 folds in (Modules 4–9): command-list ordering
  (`issue:679a24dbdb4f`), environment assignments in the command string (`issue:cb66794dbfa5`),
  launchers and interpreters (`issue:d0afd898c480`), `sed`/`awk` program text (`issue:41eebc05bb80`),
  directory changes inside the command (`issue:289c322ea84c`), and the first-command-only Layers 3/4
  they all rely on (`issue:41a3a446883b`).
- Rev 0.5: OS-level containment (bubblewrap, namespaces). `sandbox_dir` stays an argument check, and
  Module 6 documents that it is not a containment boundary while an interpreter is allowed.
- Rev 0.5: programs that run commands through their own options or config (`git -c` aliases and
  pager, repo-local `.git/config` hooks, `tar --to-command` / `-I`, `zip -TT`,
  `sort --compress-program`), builtins that run a string or set variables (`trap`, `alias`, `read`,
  `printf -v`), and launchers outside Module 6's table (`taskset`, `chrt`, `prlimit`, `watch`,
  `script`) — filed as `issue:16bd7cc9020d`. `-C` / `--directory` options of programs other than
  `env`, `git`, `make` and `tar` stay out too. Rev 0.6 folds `issue:16bd7cc9020d` in (Module 15).
- Rev 0.6: routes into a repository's `.git` that name no `.git` word (`cp -r d/. .`, `tar -x` or
  `unzip` members, symlinks, bare repositories found from `work_dir`) and ShellTool git hardening —
  re-filed as `issue:a06075fae131`. `wget --use-askpass` and `-e use_askpass=` — filed as
  `issue:11d7e1d85efa`. Subcommand-specific git options beyond Module 15's table, launched forms of
  the pattern-word skip (`timeout 5 sed '/re/d' f` is still path-checked), and `awk -F/`.
- Rev 0.7 folds in `issue:11d7e1d85efa` (Module 16), `issue:855b5230e161` (Module 17) and, from
  `issue:a06075fae131`, git's environment hardening and the built-in subcommand allowlist under a
  `sandbox_dir` (Module 18). Still out, re-filed when TASK-5912 closes: the repository-config routes the
  hardening cannot override (`diff.external` on a plain `git diff`, `filter`/`diff`/`merge` drivers and
  `textconv` selected by `.gitattributes` or `info/attributes`, `core.worktree` outside the sandbox). Also out: a config file the agent writes
  without a `sandbox_dir` (`~/.wgetrc`), `PATH` assignments without a `sandbox_dir`, and OS-level
  containment.
- Rev 0.8 folds in `issue:96ae06853ba1` (Module 19) and `issue:27b2917b3493` (Module 20). Still out: a
  writer outside ShellTool (another tool, another process) that changes a `.git` between the preflight and
  git's own read of its config; a program that puts itself in the background (a daemon) and writes a
  `.git` later; a program other than git that runs git (the preflight runs only for a line whose
  programs include git); at PERMISSIVE, programs that run commands and are not in
  `_SANDBOX_PERMISSIVE_DENIED` (a denylist is never complete). OS-level containment stays out.
- Rev 0.3 accepts these over-denials under a `sandbox_dir` (fail closed): any unquoted `$NAME`
  (`echo $HOME`), bracket globs (`ls [a-z]*`) and brace expansion (`echo {a,b}`). Without a
  `sandbox_dir` they are unchanged.
- `env` and `work_dir` without a `sandbox_dir`: unchanged. Without a sandbox the policy does not
  confine file writes, so an env allowlist would break callers without closing anything. Rev 0.7 adds
  a denylist at every level, not an allowlist: assignments to the variables that make a program run a
  command (Module 17).
- Any change to RESTRICTIVE's allowlist or the dangerous-pattern table. Rev 0.5 changes `SecurityPolicy`
  only in `moderate()` under a `sandbox_dir` (Module 6). Rev 0.6 changes `restrictive()` only when the
  caller passes no `command_rules`: it carries the default rules of the allowed commands (Module 11). Rev 0.8
  changes `permissive()` only under a `sandbox_dir` (Module 19).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:9a3631c85163a1951b75f276aebdc3e3a817e9dad0fd412f8276942519e0231e evaluation_digest=sha256:fcce224d100842cc51c6df00c01168bedf572ed7655de0bb8038d5125cbd2ccc rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

One change inside `CommandSanitizer._check_path_sandbox` (Layer 5). Before the "does this token
look like a path?" guard, a token that starts with `~` is expanded with `os.path.expanduser`:

1. **Expansion succeeds** (`~`, `~/x`, `~root/x`): the expanded string is absolute, so it goes
   through the existing absolute-path branch (`Path(...).resolve()` + `relative_to(sandbox)`). Inside
   the sandbox → allowed; outside → the existing `resolves outside sandbox` reason at risk `0.8`
   (DENIED). The reason names both the original token and its expansion.
2. **Expansion leaves the token unchanged** (it still starts with `~`: unknown user, `~+`, `~-`,
   `~N`): the sanitizer cannot know what the shell will do, so it appends
   `cannot expand home-relative path '<token>'` at risk `0.8` (DENIED) and moves on.

Tokens that do not start with `~` follow the current code path unchanged.

**Fail-closed choices** (recorded here, no ADR):

- `shlex.split` removes quotes, so `cat '~/x'` (which the shell would *not* expand) is checked the
  same way as `cat ~/x`. A quoted literal `~` path is rare; denying it when it points outside the
  sandbox is the safe side.
- Some actions run without a shell (ShellTool's `ListFiles` executes `ls` argv directly), where `~`
  stays literal. The sanitizer is shared by all callers and cannot tell them apart, so it assumes
  the shell's expansion.
- Expansion uses the sanitizer process's `HOME` (or the password database when `HOME` is unset),
  which is the environment ShellTool's subprocess inherits. Rev 0.2 makes that hold under a sandbox
  by refusing an LLM-supplied `HOME`.

### Overview — rev 0.2 (ShellTool `work_dir` / `env`)

Three pieces, all inert without `sandbox_dir`:

1. **Sanitizer knows the working directory.** `CommandSanitizer.validate(command, cwd=None)` gains an
   optional `cwd`. In Layer 5, a relative `cwd` is joined to the sandbox, then resolved. If it falls
   outside the sandbox, the command is denied (`working directory ... resolves outside sandbox`,
   risk `0.8`). Otherwise `_check_path_sandbox(tokens, base=<cwd>)` resolves relative path arguments
   against it instead of the sandbox root. Callers that pass no `cwd` get today's behaviour.
2. **`SecureShellMixin` confines `work_dir` and `env`** (`parrot_tools/shell_tool/security.py`):
   - `confine_work_dir(work_dir, base=None)` returns the directory the subprocess must use.
     Without a sandbox, the tool-level `work_dir` (`base is None`) is resolved against the process
     cwd, and a per-command or per-step one is `work_dir or base or os.getcwd()`. With one, it
     joins a relative value to `base`, or to the sandbox when `base` is `None`, checks the result
     with `validate_path`, and returns the resolved absolute path or raises `CommandSecurityError`.
     `validate_path` also applies the dangerous-path patterns, so a `work_dir` containing `../` is
     denied, as a `../` argument already is.
   - `assert_env_safe(env)` raises `CommandSecurityError` listing every key that is neither in
     `allowed_env_keys` nor starts with an `allowed_env_prefixes` entry. Both are class attributes,
     so a deployer extends them on a subclass. It also refuses an allowed key whose value
     `env_value_allowed(key, value)` rejects: by default a value containing `/` or equal to `..`
     (`TZ` instead refuses an absolute path or a `..` component). A subclass overrides that method
     for an added key that must carry a path or URL.
   - The sandbox root is the sanitizer's `sandbox_root`, resolved once when it is built.
   - `validate_command` / `assert_command_safe` forward a new optional `cwd` to the sanitizer.
3. **ShellTool uses them at every entry point.**
   - `_execute` replaces `work_dir or os.getcwd()` with `confine_work_dir(work_dir)`.
   - `_make_action_from_cmdobj` resolves the per-command `work_dir` against the base, merges and
     checks `env`, and validates the command with `cwd=<resolved work_dir>`, all before it builds the
     action. It now owns the validation, so the separate `assert_command_safe` calls in
     `_run_commands` and `_run_plan` go away. In command mode every action is still built (and so
     validated) before the first one runs.
   - `_run_plan` checks every step's `work_dir` and `env` overrides before the first step runs,
     then confines each again when the step is reached, for every step type, so file steps get it
     too. Command strings are still validated step by step.
   - `ShellToolArgs`, `CommandObject` and `PlanStep` expand a leading `~` in `work_dir` and do not
     resolve it. Otherwise the schema would resolve a relative `work_dir` against the process cwd
     before ShellTool sees it. A `~` whose home cannot be determined is a validation error.

**Default env allowlist** (`SecureShellMixin.allowed_env_keys`): `LANG`, `LANGUAGE`, `LC_ALL`, `TZ`,
`TERM`, `COLUMNS`, `LINES`, `NO_COLOR`, `FORCE_COLOR`, `CLICOLOR`, `CLICOLOR_FORCE`, `CI`,
`PYTHONUNBUFFERED`, `PYTHONDONTWRITEBYTECODE`, `PYTHONIOENCODING`, `PYTHONUTF8`, `PYTHONHASHSEED`;
prefix `LC_`. None of them makes a program load code or read config from a caller-chosen path.
`PYTHONWARNINGS` is left out because a warning category names a module to import.

**Choices recorded here (no ADR):**

- An allowlist, not a denylist: the keys that hijack execution form an open set (`LD_*`, `DYLD_*`,
  `GIT_CONFIG_*`, `XDG_CONFIG_HOME`, `CURL_HOME`, `NODE_OPTIONS`, `PYTHONPATH`, `BASH_ENV`, ...).
- A rejected key fails the whole call; it is not silently dropped, so the agent sees why.
- Tool-owned variables a later feature injects (FEAT-935 plans `RTK_TEE_DIR`) are set after the
  allowlist check and are not agent input.

### Overview — rev 0.5 (every command, launchers, assignments, `cd`, `sed`/`awk`, command lists)

Decisions taken with the user on 2026-12-02 (`/sdd-fix issue:289c322ea84c`): fold the whole group into
FEAT-939; fix interpreters in the sanitizer (no OS containment); deny directory changes rather than
track them; deny the risky `sed`/`awk` program parts with checks that work on GNU and BSD tools.

1. **Every simple command passes Layers 3 and 4** (Module 4). `_shell_words` records the simple command
   each word belongs to: a control operator (`;`, `&`, `|`, `&&`, `||`, `(`, `)`) or an unquoted newline
   starts the next one; redirections do not. A new Layer 4b runs the access list and the command rule on
   each command, after leading reserved words (`!`, `{`, `if`, `then`, `do`, …) and `NAME=value`
   assignments. A command name that holds an expansion or an unquoted `* ? [ {` is denied. For command
   splitting, the body of an unquoted plain here-document is skipped like a quoted one; a body this
   reading cannot delimit (a `((` or a comment on the `<<` line, a delimiter that is not plain) denies
   the line. Layer 5 is unchanged. Applies at every level, with or without a `sandbox_dir`.
2. **Assignments** (Module 5, `sandbox_dir` only). A leading `NAME=value`, an `env NAME=value` operand
   and a `NAME=value` argument of `export`/`readonly`/`declare`/`typeset`/`local` are allowed only when
   the sanitizer's `env_assignment_allowed(key, value)` hook says so. `SecureShellMixin` sets the hook to
   its `allowed_env_keys` / `allowed_env_prefixes` / `env_value_allowed`; a bare `CommandSanitizer`
   denies every assignment. A value that holds an expansion is denied.
3. **Launchers and interpreters** (Module 6). `env`, `timeout`, `nice`, `nohup`, `stdbuf`, `time`,
   `setsid`, `ionice`, `flock`, `command` and `builtin` are parsed with a fixed option table and the
   command they launch is checked like any other (recursively, at every level). An unknown option, a
   launched command given as a string (`env -S`, `flock -c`) or nesting deeper than 8 is denied.
   Under a `sandbox_dir`: `SecurityPolicy.moderate()` leaves `python`, `python3`, `pip`, `node` and
   `npm` out of its defaults unless the caller lists them in `allowed_commands`; a command name that
   names a file inside the sandbox (`./x`, `sub/x`, an absolute path below the sandbox) is denied;
   `RunCommand` runs `/bin/sh -c` (not `-lc`) and every action runs with `HOME=/nonexistent`.
4. **Directory changes** (Module 7, `sandbox_dir` only). `cd`, `pushd` and `popd` are denied in a line
   with more than one simple command; `env -C`/`--chdir`, `git -C` (before the subcommand),
   `make -C`/`--directory` and `tar -C`/`--directory` are denied.
5. **`sed` / `awk` program text** (Module 8, `sandbox_dir` only). The `sed` script (`-e`, `--expression`
   or the first operand) is parsed; the commands `e r R w W`, the `s///e` and `s///w` flags, an
   unrecognised command and `-f`/`--file` are denied. The script is read twice, as GNU and as BSD
   `sed` split an `s` command around `[…]`, and a problem in either reading denies. In an `awk`
   program, output redirection and pipes in `print`/`printf`, `|&`, `@include`/`@load` and the
   `-f`/`-E`/`-i`/`-l`/`-e` options are denied (the default rule already denies `system()` and
   `getline`).
6. **Command lists** (Module 9, `sandbox_dir` only). `ShellTool._run_commands` still builds and checks
   every action before any runs, then checks each one again just before it runs, against the
   filesystem an earlier command may have changed; a parallel list runs sequentially under a sandbox.

### Overview — rev 0.6 (programs that run commands or read name lists, `source`, pattern words)

Folded in by `/sdd-fix issue:5182993c8f59` (2026-12-02), which claimed its group: `issue:5182993c8f59`,
`issue:16bd7cc9020d`, `issue:bdef9404cd5a`, `issue:5a16bd2cd057`, `issue:7cde092900f9`, plus
`issue:ecec1c099eb7` (sed, same class as awk, filed and claimed by that session). Decisions taken
with the user: fold into FEAT-939 / PR #2230; for git, close the routes the word checks can see and
re-file the rest (`issue:a06075fae131`); include the sed `e` command.

The rule rev 0.6 follows: an option or program text that **runs a command** the sanitizer cannot see
is refused **at every level**, with or without a `sandbox_dir`, because it gets past the allowlist and
the denylist alike. Reading or writing a **file** the words do not name is refused **only under a
`sandbox_dir`**, since without one the policy does not confine files.

1. **`source` and `.`** (Module 10) join `_DEFAULT_DENIED_COMMANDS`, so Layer 4b refuses every
   quoting form (`"source" x.sh`, `'.' x.sh`, `\. x.sh`), which the raw-string Layer 2 pattern misses.
2. **awk at every level; RESTRICTIVE carries the default rules** (Module 11). The awk reader's
   command checks (`system`, `getline`, any `|` but `||`, `|&`, `@`, after joining continuations) and
   its option checks (`-f`, `-e`, `-E`, `-i`, `-l` and their long forms load code) run at every level;
   the file checks (`>`/`>>` in `print`, `ARGV`, the file-writing `-d`/`-o`/`-p`) stay sandbox-only.
   `SecurityPolicy.restrictive()` with no `command_rules` now carries the default rule of each command
   it allows, with `risk_base` 0 so an allowed command keeps its ALLOWED verdict (`find -exec`, `rm -rf`,
   `curl file://`, `python3 -c 'import os'` are refused once the command is allowlisted).
3. **sed at every level** (Module 12). The `e` command, the `s///e` flag, `-f`/`--file` and the options
   on which GNU and BSD sed disagree are refused at every level; `r R w W` and `s///w` stay sandbox-only
   (their file name runs to the end of the line and is skipped without a sandbox).
4. **Pattern words skip Layer 5** (Module 13, `sandbox_dir` only). A `sed` script or `awk` program
   that the reader accepted, and a `grep`/`egrep`/`fgrep` pattern operand, are not path-checked, so
   `sed '/re/d' f`, `awk '/x/ {print}' f` and `grep -E '/api/' f` run. The skip applies only to a word
   of a simple command that Layer 4b read with the same words; `grep` skips nothing when an option is
   unknown or comes after the first operand.
5. **Name lists** (Module 14, `sandbox_dir` only). Options that take file names from a file or stdin
   are refused: `sort`/`wc`/`du --files0-from`, `tar -T`/`--files-from` (and `-P`/`--absolute-names`),
   `zip -@`/`--names-stdin`, `file -f`/`--files-from`, `md5sum`/`sha*sum`/`b2sum`/`cksum -c`/`--check`,
   `find -files0-from`, `rsync --files-from`, `git --pathspec-from-file` and `--stdin-paths`, a tar
   `@archive` and zip `@list` word, and outright `cpio`, `pax` and `7z`/`7za`/`7zr` (7z also adds paths
   glued to its switches, `-i!PATH`, which Layer 5 cannot see). GNU getopt abbreviations of the long
   forms count.
6. **Options that run commands, git config, builtins** (Module 15). At every level: `git -c` outside a
   few safe keys, `--config-env`, `--exec-path=…`, `git config` writes, `rebase -x/--exec`,
   `bisect run`, `submodule foreach`, `grep -O`, `archive --exec`, `--upload-pack`, `clone -u`,
   `push --receive-pack/--exec`, `init`/`clone --template`, `clone -c/--config`, and the
   `filter-branch`, `difftool`, `mergetool`, `send-email`, `instaweb`, `web--browse` subcommands;
   `tar --to-command`, `-I`/`--use-compress-program`, `--checkpoint-action`, `-F`/`--info-script`,
   `--new-volume-script`, `--rsh-command`, `--rmt-command`; `zip -TT`/`--unzip-command`;
   `sort --compress-program`. `_DEFAULT_DENIED_COMMANDS` gains the builtins and launchers that run a
   string or a command the sanitizer does not read (`trap`, `alias`, `watch`, `script`, `taskset`,
   `chrt`, `prlimit`, …). Under a `sandbox_dir`: a word that resolves into a `.git` directory, `git
   --git-dir`, a global `--bare`, bare or separate repositories (`--bare`, `--mirror`,
   `--separate-git-dir`), a working directory inside a sandbox `.git`, and the variable setters
   `read`, `mapfile`/`readarray`, `getopts`, `printf -v`, `let`, `for` and `select` in a line with
   another command are refused. The same settings passed as environment variables without a
   `sandbox_dir` (`env GIT_PAGER=x git log`) are `issue:855b5230e161`. Rev 0.7 folds it in (Module 17).

### Overview — rev 0.7 (wget askpass, variables that run commands, git hardening under a sandbox)

Folded in by `/sdd-fix issue:855b5230e161` (2026-12-02, actor `agent:sdd-fix:8334684d`), which claimed its
planner group: `issue:11d7e1d85efa`, `issue:a06075fae131` and `issue:855b5230e161`. Decisions taken with the
user: fold into FEAT-939 / PR #2230 as rev 0.7; for `issue:a06075fae131`, harden git's environment under a
`sandbox_dir` and re-file what the hardening cannot reach.

Rev 0.7 keeps the rev 0.6 rule: what runs a command is refused at every level; what matters only because a
sandbox confines files stays sandbox-only.

1. **wget** (Module 16, every level). `--use-askpass` (down to the abbreviation `--use-`) and `--config`
   (down to `--conf`) are refused, and so is an `-e`/`--execute` wgetrc command named `use_askpass`
   (wgetrc names ignore case, `-` and `_`), glued or as the next word, in any short-option cluster, also
   after a `--` value. `-e robots=off` stays allowed.
2. **Variables that make a program run a command** (Module 17, every level). Refused when the name is in
   `_EXEC_VARIABLES` or starts with `GIT_` (except the author/committer identity and dates and
   `GIT_TERMINAL_PROMPT`), `LD_`, `DYLD_`, `LESS` or `BASH_FUNC_`:
   - an assignment in the command string: leading (`GIT_PAGER=x git log`), standalone
     (`LESSOPEN='|x %s'; less f`: a variable already exported, as distros export `LESSOPEN`, passes the
     new value on), an `env` operand, or an argument of `export`/`readonly`/`declare`/`typeset`/`local`
     (the target of `declare -n REF=NAME` too); bash's `NAME+=value` and `NAME[i]=value` count;
   - the variable a builtin sets: `read`, `mapfile`/`readarray`, `getopts`, `let`, `for`, `select`,
     `printf -v`.
   The list is never complete. Under a `sandbox_dir` the env allowlist still applies first.
3. **git under a `sandbox_dir`** (Module 18).
   - Sanitizer: the subcommand must be in `_GIT_SANDBOX_SUBCOMMANDS`, git's built-in commands, which a
     repository config cannot shadow with an alias. So `git <alias>`, `help`/`--help` (help viewers come
     from config), `submodule` (`submodule.<name>.update=!cmd`), `maintenance`, `for-each-repo`, `hook`,
     `merge-index`, `archive` (`tar.<format>.command`), `interpret-trailers` and `commit --trailer`
     (`trailer.<token>.cmd`), `--ext-diff` (`diff.external`, a `.gitattributes` diff driver), transport
     plumbing and external commands (`git lfs`) are refused. `env -i`/`-`/
     `--ignore-environment` and `env -u` of `HOME` or a `GIT_*` variable are refused, since they drop the
     hardening below.
   - ShellTool: every command run under a `sandbox_dir` gets `sandbox_git_environment()`:
     `GIT_CONFIG_NOSYSTEM=1`, `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_PAGER=cat`, `GIT_EDITOR` and
     `GIT_SEQUENCE_EDITOR` `true`, an empty `GIT_ASKPASS`, `GIT_TERMINAL_PROMPT=0`, `GIT_SSH_COMMAND=ssh`,
     and through `GIT_CONFIG_COUNT` (command-line precedence, above any repository config):
     `core.hooksPath=/dev/null`, `core.fsmonitor=false`, `core.pager=cat`, `core.editor=true`,
     `sequence.editor=true`, `core.sshCommand=ssh`, `core.alternateRefsCommand=true` (runs on a fetch into a
     repository with alternates), `safe.bareRepository=explicit`, an empty `credential.helper` (resets the
     list), `log.showSignature=false`,
     `commit.gpgSign=false`, `tag.gpgSign=false`, `gpg.program=gpg`, `gpg.ssh.program=ssh-keygen`,
     `gpg.x509.program=gpgsm`, `protocol.ext.allow=never`, `protocol.file.allow=never` (a repository's
     `remote.<name>.uploadpack` runs on a local-path fetch) and `protocol.git.allow=never`
     (`core.gitProxy`). Checked with git 2.43 on a scratch repository: a hook, `core.fsmonitor`,
     bare-repository discovery, `remote.<name>.uploadpack`, `core.alternateRefsCommand`, an `archive`
     format command and a `--trailer` command run without it and not with it (the last two through the
     sanitizer). Not pinned: `diff.external`. On git 2.43 an empty value makes git run a program named ''
     on every `git diff` with changes (exit 128); `git diff --no-ext-diff` would close it, but the user
     decided (2026-12-02) that a plain `git diff` stays allowed under a `sandbox_dir`, so the route is
     re-filed.
   - Out, re-filed: `diff.external` on a plain `git diff`, `filter.<driver>.clean`/`smudge`/`process`,
     `diff.<driver>.command`/`textconv` and `merge.<driver>.driver` selected by `.gitattributes` or
     `info/attributes`, and `core.worktree` pointing outside the sandbox. They need OS containment (a
     read-only `.git`).
   - Over-denials accepted under a `sandbox_dir`: `git help`, `--help`, `submodule`, `lfs`, local-path and
     `git://` remotes; `git commit` without `-m` fails instead of opening an editor; `/etc/gitconfig` is
     not read.

### Overview — rev 0.8 (PERMISSIVE under a sandbox, git's repository config checked before git runs)

Folded in by `/sdd-fix issue:27b2917b3493` (2026-12-03, actor `agent:sdd-fix:821158fb`), which claimed its
planner group: `issue:27b2917b3493` and `issue:96ae06853ba1`. Decisions taken with the user (2026-12-03):
fold into FEAT-939 / PR #2230 as rev 0.8; for `issue:27b2917b3493`, check the repository's config right
before each command that runs git (no OS containment); for `issue:96ae06853ba1`, tighten PERMISSIVE under a
`sandbox_dir` with a longer denylist.

1. **PERMISSIVE under a `sandbox_dir`** (Module 19). Checked on `f5fe016825`: PERMISSIVE with a
   `sandbox_dir` allowed `node -e '…execSync(…)'`, `python3 x.py`, `make`, and the issue's `rg --pre`,
   `fd -x`, `man -P`, `ag`/`ack --pager` and `vim -c`; through ShellTool a bare `x.sh` passed the check as a
   program name and ran as a script (`ExecFile` runs `/bin/sh x.sh`).
   - `SecurityPolicy.permissive(sandbox_dir=...)` adds `_SANDBOX_PERMISSIVE_DENIED` to the denied
     commands, a custom `denied_commands` set included: the Python and JavaScript interpreters and package
     runners (`python`, `python2`, `python2.7`, `python3`, `python3.0`–`python3.19`, `pypy`, `pypy3`, `pip`,
     `pip2`, `pip3`, `pip3.0`–`pip3.19`, `pipx`, `uv`, `uvx`, `node`, `nodejs`, `npm`, `npx`, `pnpm`, `yarn`,
     `deno`, `bun`), build runners (`make`, `gmake`, `cmake`, `ninja`) and the issue's programs (`rg`, `fd`,
     `fdfind`, `man`, `ag`, `ack`, `ack-grep`, the vi family, `ed`). A caller that needs one of them under a
     sandbox builds its `SecurityPolicy` itself.
   - At every level (the rev 0.6 rule), options that run a command: `rg --pre` and `--hostname-bin`,
     `fd`/`fdfind` `-x`/`-X`/`--exec`/`--exec-batch`, `man -P`/`--pager`, `-H`/`--html` and
     `-C`/`--config-file` (a man-db config names the programs man runs), `ag --pager`,
     `ack`/`ack-grep --pager`. The vi family (`vi`, `vim`, `nvim`, `ex`, `view`, `vimdiff`, `rvim`,
     `rview`, `gvim`, `gview`, `evim`, `eview`, `gvimdiff`, `vim.basic`, `vim.tiny`, `vim.nox`, `vim.gtk3`)
     and `ed` are refused outright: they read editor commands, `!cmd` included, from their arguments and
     their input. `RIPGREP_CONFIG_PATH`, `ACK_OPTIONS`, `ACKRC`, `ACK_PAGER`, `ACK_PAGER_COLOR`,
     `MANROFFOPT`, `GROFF_BIN_PATH` and `GROFF_COMMAND_PREFIX` join `_EXEC_VARIABLES`.
   - ShellTool: under a `sandbox_dir` a command is never built as `ExecFile`. `x.sh` runs as
     `/bin/sh -c x.sh` (a `PATH` lookup) and `/usr/bin/git log` runs as written.
2. **git's repository config, checked right before git runs** (Module 20). Checked with git 2.43: every
   route of `issue:27b2917b3493` needs a key in the repository's config (`.gitattributes` only names a
   driver), and `git config --list --show-scope --includes -z` reads it without running anything.
   - ShellTool, under a `sandbox_dir`, for a command whose programs include `git` (`command_programs`,
     launchers looked through): right before it runs, with the command's own environment and `LC_ALL=C`,
     `git rev-parse --absolute-git-dir --show-toplevel` must report a git directory and a work tree inside
     the sandbox (this catches `core.worktree`, a `.git` file or symlink to another repository, and a
     parent repository found above the sandbox; "not a git repository" passes), and
     `git config --list --show-scope --includes -z` must hold, outside the `command` scope (the executor's
     own pins), none of `diff.external`, `diff.<driver>.command`/`textconv`,
     `filter.<driver>.clean`/`smudge`/`process`, `merge.<driver>.driver`, or a `submodule.<name>.update`
     starting with `!` (`git pull --recurse-submodules` runs it). Any other failure of either command, or
     a timeout (`GIT_PREFLIGHT_TIMEOUT`, 10 s), refuses the command too (`CommandSecurityError`).
   - ShellTool runs one action at a time per sandbox root (an `asyncio.Lock` per event loop and resolved
     root, taken in `BaseAction.run`), so no other ShellTool action writes between the check and git.
   - Sanitizer, under a `sandbox_dir`: a line that runs git may hold, besides git, only
     `_GIT_LINE_COMPANIONS` (output filters that write only files named on the line: `cat`, `head`,
     `tail`, `grep`, `wc`, `sort`, `sed`, `awk`, `tee`, `jq`, ...), so `tar -xf a.tar | git diff` and
     `cp -r d/. . && git status` are refused. A background `&` (any `&` that is not part of `&&` or of a
     `>&`/`<&` duplication; `/bin/sh` reads `&>` as `&` then `>`) and `setsid` are refused on every line:
     the process would outlive the lock.
   - Over-denials accepted under a `sandbox_dir`: every git command in a repository whose config sets a
     driver (a `git lfs install --local` repository, a textconv for images), git on a line with other
     programs (`git log | less`), background jobs and `setsid`.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `CommandSanitizer.validate` (Layer 5) | modified | new optional `cwd`; passes `base=<cwd>` to `_check_path_sandbox` |
| `CommandSanitizer.validate_path` | unchanged caller | calls `_check_path_sandbox(["__path_check__", path])` (no `cwd`: it gets absolute paths) |
| `parrot_tools.shell_tool.security.SecureShellMixin` | modified | `cwd` forwarding, `confine_work_dir`, `assert_env_safe`, env allowlist attributes |
| `parrot_tools.shell_tool.tool.ShellTool` | modified | `_execute`, `_run_commands`, `_make_action_from_cmdobj`, `_run_plan` |
| `parrot_tools.shell_tool.models.ShellToolArgs` | modified | `work_dir` validator no longer resolves; field descriptions mention the sandbox |
| `parrot_tools.shell_tool.actions` file actions | unchanged | still call `_check_path(work_dir / target)`; `work_dir` is now absolute under a sandbox |
| `parrot_tools.shell_tool.models.BaseAction._run_subprocess` | modified | under a `sandbox_dir`, adds `sandbox_git_environment()` after `HOME` (rev 0.7) |
| `parrot.security.command_sanitizer.SecurityPolicy.permissive` | modified | under a `sandbox_dir`, adds `_SANDBOX_PERMISSIVE_DENIED` (rev 0.8) |
| `parrot_tools.shell_tool.models.BaseAction.run` | modified | under a `sandbox_dir`, one action at a time per sandbox root (rev 0.8) |
| `parrot_tools.shell_tool.actions.RunCommand._run_impl` | modified | under a `sandbox_dir`, the git repository preflight before a command that runs git (rev 0.8) |
| `parrot_tools.shell_tool.tool.ShellTool._make_action_from_cmdobj` | modified | under a `sandbox_dir`, never builds `ExecFile` (rev 0.8) |

### New Public Interfaces

- `CommandSanitizer.validate(command: str, cwd: Optional[str] = None) -> ValidationResult`
- `SecureShellMixin.validate_command(command, cwd=None)` / `assert_command_safe(command, cwd=None)`
- `SecureShellMixin.confine_work_dir(work_dir: Optional[str], base: Optional[str] = None) -> str`
- `SecureShellMixin.assert_env_safe(env: Optional[Dict[str, str]]) -> None`
- `SecureShellMixin.env_value_allowed(key: str, value: object) -> bool`
- `CommandSanitizer.sandbox_root -> Optional[Path]`
- `SecureShellMixin.allowed_env_keys: frozenset[str]`, `allowed_env_prefixes: Tuple[str, ...]`
- `parrot.security.command_sanitizer.sandbox_git_environment() -> Dict[str, str]` (rev 0.7)
- `parrot.security.command_sanitizer.command_programs(command: str) -> FrozenSet[str]` (rev 0.8)
- `parrot.security.command_sanitizer.git_config_problem(listing: bytes) -> Optional[str]` (rev 0.8)
- `parrot_tools.shell_tool.models.GIT_PREFLIGHT_TIMEOUT` (rev 0.8)

Verdicts change only under a `sandbox_dir` policy: for tokens that start with `~` (rev 0.1), and for
ShellTool calls whose `work_dir` or `env` leave the sandbox (rev 0.2).

---

## 3. Module Breakdown

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1: `~` expansion in the sandbox check + regression tests | no | — | Single small security fix, implemented directly in the `/sdd-fix` SDD lane |
| M2: ShellTool `work_dir` / `env` confinement + sanitizer `cwd` + regression tests | no | — | Security fix spanning core and tools; implemented directly in the `/sdd-fix` SDD lane |
| M3: shell-word sandbox check (glued paths, globs, redirections) + regression tests | no | — | Security fix in one function; implemented directly in the `/sdd-fix` SDD lane |
| M4–M9: rev 0.5 sanitizer and ShellTool fixes + regression tests | no | — | Security fixes on one shared code path; implemented directly in the `/sdd-fix` SDD lane |
| M16–M18: rev 0.7 wget, exec variables, git hardening + regression tests | no | — | Security fixes on the same shared code path; implemented directly in the `/sdd-fix` SDD lane |
| M19–M20: rev 0.8 PERMISSIVE code runners, git repository preflight + regression tests | no | — | Security fixes on the same shared code path; implemented directly in the `/sdd-fix` SDD lane |

### Module 1: `~` expansion in `_check_path_sandbox`

- **Path**: `packages/ai-parrot/src/parrot/security/command_sanitizer.py` (MODIFY),
  `packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py` (CREATE)
- **Responsibility**: expand a leading `~` before the sandbox check, deny unresolvable `~` forms,
  and lock the behaviour in with tests.
- **Depends on**: nothing new (`os` and `Path` are already imported at
  `command_sanitizer.py:27,32`).
- **Interface Skeleton** (body of the existing loop; signature unchanged):
  ```python
  # packages/ai-parrot/src/parrot/security/command_sanitizer.py  (modifies :958-975)
  def _check_path_sandbox(self, tokens: List[str]) -> Tuple[List[str], float]:
      ...
      for token in tokens[1:]:
          ...  # flags / URLs / "." / ".." skips unchanged
          path_token = token
          if token.startswith("~"):
              path_token = os.path.expanduser(token)
              if path_token.startswith("~"):
                  reasons.append(f"cannot expand home-relative path '{token}'")
                  risk = max(risk, 0.8)
                  continue
          elif "/" not in token and not token.startswith(".."):
              continue
          ...  # existing resolve / relative_to block, operating on path_token
  ```

### Module 2: ShellTool `work_dir` / `env` confinement (rev 0.2)

- **Path**: `packages/ai-parrot/src/parrot/security/command_sanitizer.py` (MODIFY),
  `packages/ai-parrot-tools/src/parrot_tools/shell_tool/security.py` (MODIFY),
  `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py` (MODIFY),
  `packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py` (MODIFY),
  `packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py` (CREATE)
- **Responsibility**: confine the subprocess working directory and environment to what the sandbox
  check assumes, and lock it in with tests.
- **Depends on**: Module 1 (same branch; `_check_path_sandbox` keeps its `~` handling).
- **Interface Skeleton**:
  ```python
  # command_sanitizer.py
  def validate(self, command: str, cwd: Optional[str] = None) -> ValidationResult: ...
  def _sandbox_cwd(self, cwd: Optional[str]) -> Tuple[Path, List[str]]: ...  # (base, reasons)
  def _check_path_sandbox(self, tokens: List[str], base: Optional[Path] = None) -> Tuple[List[str], float]: ...

  # shell_tool/security.py
  class SecureShellMixin:
      allowed_env_keys: frozenset = frozenset({...})
      allowed_env_prefixes: Tuple[str, ...] = ("LC_",)
      def validate_command(self, command: str, cwd: Optional[str] = None) -> ValidationResult: ...
      def assert_command_safe(self, command: str, cwd: Optional[str] = None) -> None: ...
      def confine_work_dir(self, work_dir: Optional[str], base: Optional[str] = None) -> str: ...
      def assert_env_safe(self, env: Optional[Dict[str, str]]) -> None: ...
  ```

### Module 3: shell-word sandbox check (rev 0.3)

- **Path**: `packages/ai-parrot/src/parrot/security/command_sanitizer.py` (MODIFY),
  `packages/ai-parrot/tests/test_command_sanitizer_core.py` (MODIFY)
- **Responsibility**: give Layer 5 the paths the shell words name (redirection targets, glued values,
  bare `..`, glob matches, bare-name symlinks in the working directory), deny what it cannot
  predict, and keep validation bounded (no recursion, a directory-entry budget for globs).
- **Depends on**: Module 2 (keeps its `cwd` / `base` parameter).
- **Interface Skeleton**:
  ```python
  @dataclass(frozen=True)
  class _ShellWord:  # text, per-char unquoted mask, expands, is_path
      @classmethod
      def literal_path(cls, path: str) -> "_ShellWord": ...
  def _shell_words(command: str) -> List[_ShellWord]: ...
  def _sandbox_argument_words(command: str) -> List[_ShellWord]: ...  # all words but the command name
  def _heredoc_bodies(command: str, start: int, pending: List[Tuple[str, bool, bool]]) -> Tuple[int, List[_ShellWord]]: ...
  def _path_candidates(word: _ShellWord, base: Optional[Path] = None) -> List[int]: ...  # + bare symlinks in base
  def _expand_glob(pattern: str, base: Path, budget: _ScanBudget) -> Optional[List[str]]: ...  # None = budget spent
  def _check_path_sandbox(self, words: List[_ShellWord], base: Optional[Path] = None) -> Tuple[List[str], float]: ...
  ```

---

### Module 4: every simple command passes Layers 3 and 4 (rev 0.5, TASK-5897)

- **Path**: `command_sanitizer.py`, `test_command_sanitizer_core.py` (MODIFY)
- **Responsibility**: split the line into simple commands and run the access list and the command rule
  on each; deny command names the sanitizer cannot read; deny lines whose here-documents it cannot
  delimit. Resolves `issue:41a3a446883b`.
- **Interface Skeleton**:
  ```python
  @dataclass(frozen=True)
  class _ShellWord:  # + command: int = field(default=0, compare=False)
  def _shell_words(command: str, skip_comments: bool = False, for_commands: bool = False) -> List[_ShellWord]: ...
  def _simple_commands(command: str) -> List[List[_ShellWord]]: ...  # raises _UnclearCommandLine
  def _split_command_words(words: List[_ShellWord]) -> Tuple[List[_ShellWord], List[_ShellWord]]: ...
  def _check_simple_commands(self, command: str) -> Tuple[List[str], float]: ...  # Layer 4b
  def _check_simple_command(self, words: List[_ShellWord]) -> Tuple[List[str], float]: ...
  ```

### Module 5: assignments in the command string (rev 0.5, TASK-5898)

- **Path**: `command_sanitizer.py`, `shell_tool/security.py`, `test_command_sanitizer_core.py`,
  `test_secure_shell_mixin.py` (MODIFY)
- **Responsibility**: under a `sandbox_dir`, deny `NAME=value` assignments (leading, `env` operands,
  `export`-style arguments) whose key or value the `env_assignment_allowed` hook refuses. Resolves
  `issue:cb66794dbfa5`.
- **Interface Skeleton**:
  ```python
  class CommandSanitizer:
      def __init__(self, policy: SecurityPolicy, env_assignment_allowed: Optional[Callable[[str, str], bool]] = None): ...
  class SecureShellMixin:
      def env_assignment_allowed(self, key: str, value: str) -> bool: ...  # allowlist + env_value_allowed
  ```

### Module 6: launchers and interpreters (rev 0.5, TASK-5899)

- **Path**: `command_sanitizer.py`, `shell_tool/actions.py`, `shell_tool/models.py`, `shell_tool/tool.py`
  (docstring), `test_command_sanitizer_core.py`, `test_shell_tool_confinement.py` (MODIFY)
- **Responsibility**: check the command a launcher runs; drop interpreters from the sandboxed MODERATE
  defaults; deny programs inside the sandbox; non-login shell and `HOME=/nonexistent` under a sandbox;
  document that `sandbox_dir` is an argument check. Resolves `issue:d0afd898c480`.
- **Interface Skeleton**:
  ```python
  @dataclass(frozen=True)
  class _Launcher: ...  # flags, value_options, operands, code_options, chdir_options, lookup_options, assignments
  _LAUNCHERS: Dict[str, _Launcher]
  _SANDBOX_INTERPRETERS: FrozenSet[str]  # python, python3, pip, node, npm
  def _launched_command(name: str, launcher: _Launcher, args: List[_ShellWord]) -> _LaunchedCommand: ...
  SANDBOX_HOME = "/nonexistent"  # parrot_tools.shell_tool.models
  ```

### Module 7: directory changes (rev 0.5, TASK-5900)

- **Path**: `command_sanitizer.py`, `test_command_sanitizer_core.py` (MODIFY)
- **Responsibility**: under a `sandbox_dir`, deny `cd`/`pushd`/`popd` when the line holds another
  command, and the `-C`/`--chdir`/`--directory` forms of `env`, `git`, `make` and `tar`. Resolves
  `issue:289c322ea84c`.

### Module 8: `sed` / `awk` program text (rev 0.5, TASK-5901)

- **Path**: `command_sanitizer.py`, `test_command_sanitizer_core.py` (MODIFY)
- **Responsibility**: under a `sandbox_dir`, parse `sed` scripts and `awk` programs and deny the parts
  that run commands or open files. Resolves `issue:41eebc05bb80`.
- **Interface Skeleton**:
  ```python
  def _sed_script_problem(script: str, brackets: bool) -> Optional[str]: ...
  def _awk_program_problem(program: str) -> Optional[str]: ...
  ```

### Module 9: command lists checked just before each command runs (rev 0.5, TASK-5902)

- **Path**: `shell_tool/tool.py`, `test_shell_tool_confinement.py` (MODIFY)
- **Responsibility**: under a `sandbox_dir`, re-check each command of a command list right before it
  runs and run a parallel list sequentially. Resolves `issue:679a24dbdb4f`.

### Module 10: `source` and `.` denylisted (rev 0.6, TASK-5903)

- **Path**: `command_sanitizer.py`, `test_command_sanitizer_core.py` (MODIFY)
- **Responsibility**: add `source` and `.` to `_DEFAULT_DENIED_COMMANDS`. Resolves `issue:5a16bd2cd057`.

### Module 11: awk at every level; RESTRICTIVE carries the default rules (rev 0.6, TASK-5904)

- **Path**: `command_sanitizer.py`, `test_command_sanitizer_core.py` (MODIFY)
- **Responsibility**: run the awk reader's command and code-loading checks at every level, keep its
  file checks sandbox-only; `restrictive()` carries the default rules of its allowed commands.
  Resolves `issue:bdef9404cd5a`.
- **Interface Skeleton**:
  ```python
  def _awk_program_problem(program: str, brackets: str = "", files: bool = True) -> Optional[str]: ...
  def _awk_problem(args: List["_ShellWord"], files: bool = True) -> Optional[str]: ...
  ```

### Module 12: sed at every level (rev 0.6, TASK-5905)

- **Path**: `command_sanitizer.py`, `test_command_sanitizer_core.py` (MODIFY)
- **Responsibility**: run the sed reader's command checks at every level, keep its file checks
  sandbox-only. Resolves `issue:ecec1c099eb7`.
- **Interface Skeleton**:
  ```python
  def _sed_script_problem(script: str, brackets: str, files: bool = True) -> Optional[str]: ...
  def _sed_problem(args: List["_ShellWord"], files: bool = True) -> Optional[str]: ...
  ```

### Module 13: pattern words skip the path check (rev 0.6, TASK-5906)

- **Path**: `command_sanitizer.py`, `test_command_sanitizer_core.py` (MODIFY)
- **Responsibility**: Layer 5 leaves out the sed script, awk program and grep pattern words of the
  simple commands Layer 4b read. Resolves `issue:7cde092900f9`.
- **Interface Skeleton**:
  ```python
  def _pattern_words(name: str, args: List["_ShellWord"]) -> List["_ShellWord"]: ...
  ```

### Module 14: name lists (rev 0.6, TASK-5907)

- **Path**: `command_sanitizer.py`, `test_command_sanitizer_core.py` (MODIFY)
- **Responsibility**: under a `sandbox_dir`, refuse the options that take file names from a file or
  stdin. Resolves `issue:5182993c8f59`.
- **Interface Skeleton**:
  ```python
  def _name_list_problem(name: str, args: List[str]) -> Optional[str]: ...
  ```

### Module 15: options that run commands, git config, builtins (rev 0.6, TASK-5908)

- **Path**: `command_sanitizer.py`, `test_command_sanitizer_core.py` (MODIFY)
- **Responsibility**: refuse exec-capable options and git config writes at every level, the builtins
  and launchers that run a string, and under a `sandbox_dir` `.git` words, `--git-dir`, bare
  repositories and variable setters next to another command. Resolves `issue:16bd7cc9020d`; the
  routes it cannot see are `issue:a06075fae131`.
- **Interface Skeleton**:
  ```python
  def _exec_option_problem(name: str, args: List[str]) -> Optional[str]: ...
  def _git_repository_problem(args: List[str]) -> Optional[str]: ...  # sandbox only
  ```

### Module 16: wget options that run a program (rev 0.7, TASK-5910)

- **Path**: `command_sanitizer.py` (MODIFY), `tests/security/test_command_sanitizer_exec_env.py` (CREATE)
- **Responsibility**: at every level, refuse `wget --use-askpass`, `--config` and an `-e`/`--execute`
  wgetrc command named `use_askpass`. Resolves `issue:11d7e1d85efa`.
- **Interface Skeleton**:
  ```python
  def _wget_exec_problem(args: List[str]) -> Optional[str]: ...
  ```

### Module 17: variables that make a program run a command (rev 0.7, TASK-5911)

- **Path**: `command_sanitizer.py`, `tests/security/test_command_sanitizer_exec_env.py` (MODIFY)
- **Responsibility**: at every level, refuse assignments and builtin-set variables named by
  `_EXEC_VARIABLES` / `_EXEC_VARIABLE_PREFIXES`. Resolves `issue:855b5230e161`.
- **Interface Skeleton**:
  ```python
  def _is_exec_variable(name: str) -> bool: ...
  def _exec_variable_problem(name: str, args: List[str]) -> Optional[str]: ...  # declarations and setters
  ```

### Module 18: git hardening under a `sandbox_dir` (rev 0.7, TASK-5912)

- **Path**: `command_sanitizer.py`, `tests/security/test_command_sanitizer_exec_env.py`,
  `parrot_tools/shell_tool/models.py`, `tests/shell_tool/test_shell_tool_confinement.py` (MODIFY)
- **Responsibility**: under a `sandbox_dir`, allow only `_GIT_SANDBOX_SUBCOMMANDS`, refuse `env -i` and
  `env -u` of the hardened variables, and run every ShellTool command with `sandbox_git_environment()`.
  Resolves the hardening part of `issue:a06075fae131`; the rest is re-filed.
- **Interface Skeleton**:
  ```python
  def sandbox_git_environment() -> Dict[str, str]: ...
  def _git_sandbox_subcommand_problem(args: List[str]) -> Optional[str]: ...
  ```

### Module 19: PERMISSIVE under a `sandbox_dir`; options that run commands (rev 0.8, TASK-5933)

- **Path**: `command_sanitizer.py`, `parrot_tools/shell_tool/tool.py` (MODIFY),
  `tests/security/test_command_sanitizer_code_runners.py` (CREATE),
  `tests/shell_tool/test_shell_tool_confinement.py` (MODIFY)
- **Responsibility**: under a `sandbox_dir`, `permissive()` denies `_SANDBOX_PERMISSIVE_DENIED`; at every
  level, refuse the `rg`/`fd`/`man`/`ag`/`ack` options that run a command, the vi family and `ed`, and the
  variables that set those options; ShellTool builds no `ExecFile` under a `sandbox_dir`. Resolves
  `issue:96ae06853ba1`.
- **Interface Skeleton**:
  ```python
  _SANDBOX_PERMISSIVE_DENIED: FrozenSet[str]
  _EXEC_OPTIONS: Dict[str, _OptionTable]  # + rg, fd, fdfind, man, ag, ack, ack-grep, the vi family, ed
  ```

### Module 20: git's repository config checked before git runs (rev 0.8, TASK-5934)

- **Path**: `command_sanitizer.py`, `parrot_tools/shell_tool/models.py`, `parrot_tools/shell_tool/actions.py`
  (MODIFY), `tests/security/test_command_sanitizer_git_preflight.py` (CREATE),
  `tests/shell_tool/test_shell_tool_confinement.py` (MODIFY)
- **Responsibility**: under a `sandbox_dir`, refuse git lines with programs outside `_GIT_LINE_COMPANIONS`,
  a background `&` and `setsid`; ShellTool runs one action at a time per sandbox and, before a command that
  runs git, refuses a repository outside the sandbox or a config that sets a driver. Resolves
  `issue:27b2917b3493`.
- **Interface Skeleton**:
  ```python
  def command_programs(command: str) -> FrozenSet[str]: ...
  def git_config_problem(listing: bytes) -> Optional[str]: ...
  _GIT_LINE_COMPANIONS: FrozenSet[str]
  GIT_PREFLIGHT_TIMEOUT = 10  # parrot_tools.shell_tool.models
  async def _git_preflight_problem(self) -> Optional[str]: ...  # BaseAction
  ```

- **Rev 0.9 (review)**: git runs child git processes inside every populated nested repository (a submodule,
  or any directory a gitlink names that holds a `.git`), and they read that repository's own config:
  plain `git status`, `git diff` and `git commit -a` run a nested repository's `filter.<d>.clean`, and
  `git diff --submodule=diff` its `diff.external`. The check therefore also runs in every directory of the
  work tree that holds a `.git` entry (`_nested_repositories`; `.git` directories are not entered, a
  symbolic link to a directory is checked but not entered), refuses a directory it cannot read, and
  refuses a work tree with more than `GIT_PREFLIGHT_MAX_ENTRIES` entries or `GIT_PREFLIGHT_MAX_REPOSITORIES`
  nested repositories. The environment pins already reach those child processes (git keeps
  `GIT_CONFIG_COUNT` for submodules): a nested `core.fsmonitor` does not run.

### Module 21: more code runners under PERMISSIVE with a `sandbox_dir` (rev 0.9, TASK-5935)

- **Path**: `command_sanitizer.py` (MODIFY), `tests/security/test_command_sanitizer_code_runners.py`,
  `tests/shell_tool/test_shell_tool_confinement.py` (MODIFY)
- **Responsibility**: `_SANDBOX_PERMISSIVE_DENIED` gains the code runners the rev 0.8 list missed:
  interpreters and REPLs (`tclsh`, `wish`, versioned `lua`/`luajit`, `julia`, `R`, `Rscript`, `guile`,
  `racket`, `pwsh`, `java`, `jshell`, `groovy`, `scala`, `kotlin`, `erl`, `escript`, `elixir`, `iex`,
  `ghci`, `runghc`, `runhaskell`, `ocaml`, `swipl`, `emacs`, `m4`); clients with a shell escape
  (`sqlite3`, `psql`, `mysql`, `mariadb`, `ftp`, `lftp`, `mail`, `mailx`, `pg`); toolchains and build or
  package runners (`cargo`, `rustc`, `go`, `gcc`, `cc`, `c++`, `g++`, `clang`, `clang++` and their
  versioned names, `javac`, `mvn`, `gradle`, `sbt`, `ant`, `rake`, `just`, `bundle`, `gem`, `composer`,
  `dotnet`, `swift`, `meson`, `scons`, `bazel`); launchers that run their argument as a program
  (`setarch` and its aliases, `fakeroot`, `dbus-run-session`, `dbus-launch`, `valgrind`, `faketime`,
  `xvfb-run`, `catchsegv`, `proot`, `firejail`, `bwrap`, `nsenter`, `runuser`, `chroot`, `capsh`); and
  terminal multiplexers, whose server outlives the action (`tmux`, `screen`, `byobu`, `dtach`, `abduco`).
  Verified on `30fc6b19e8`: `setarch x86_64 sh -c …`, `fakeroot sh -c …` and `dbus-run-session sh -c …`
  write outside the sandbox through ShellTool. Resolves the rest of `issue:96ae06853ba1`. A denylist is
  never complete; this is not OS containment.
- **Interface Skeleton**:
  ```python
  _SANDBOX_PERMISSIVE_DENIED: FrozenSet[str]  # + the names above
  ```

### Module 22: `less` in secure mode (rev 0.9, TASK-5936)

- **Path**: `command_sanitizer.py`, `parrot_tools/shell_tool/models.py` (MODIFY),
  `tests/security/test_command_sanitizer_code_runners.py`, `tests/shell_tool/test_shell_tool_confinement.py`
  (MODIFY)
- **Responsibility**: ShellTool feeds `stdin` lines to the command's PTY, so `less f` with
  `stdin: ["!cmd"]` runs `cmd` (verified on `30fc6b19e8`, at MODERATE, where `less` is a default, and at
  PERMISSIVE, with a `sandbox_dir`); `less` also offers `|` and `v`. Every action with a sanitizer runs with
  `secure_pager_environment()` (`LESSSECURE=1`: no shell, pipe, editor, log files or `LESSOPEN`), after the
  caller's variables, at every level; `env -u LESSSECURE` is refused at every level (assigning or
  `unset`ting it is refused already). `env -i` keeps its rev 0.7 verdict: refused under a `sandbox_dir`,
  allowed without one. Without a `sandbox_dir` `env -i` drops `LESSSECURE`, but also `SHELL` (assigning
  `SHELL` is refused since rev 0.7), and `less` did not run `!cmd` that way in testing (`env -i less f`,
  with `TERM=xterm`, with an extra Enter first): not re-filed.
  Resolves `issue:6bfbae368128`.
- **Interface Skeleton**:
  ```python
  _SECURE_PAGER_VARIABLES: Dict[str, str] = {"LESSSECURE": "1"}
  def secure_pager_environment() -> Dict[str, str]: ...
  ```

---

## 4. Test Specification

### Unit Tests

All in `packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py`, parametrized over
`SecurityPolicy.moderate` and `SecurityPolicy.permissive`. `HOME` is pinned with
`monkeypatch.setenv("HOME", <tmp home>)` and the sandbox is `<tmp home>/work`, so the tests never
depend on the real home directory.

| Test | Description |
|---|---|
| `test_tilde_paths_outside_sandbox_denied` | `cat ~/.bashrc`, `cat ~/.ssh/known_hosts`, `cat ~`, `ls ~`, `cp ~/x ./` → DENIED with a `resolves outside sandbox` reason |
| `test_tilde_other_user_home_denied` | `cat ~root/x` → DENIED (expands to root's home, outside the sandbox) |
| `test_unresolvable_tilde_forms_denied` | `cat ~nosuchuser-feat939/x`, `cat ~+/x`, `cat ~-/x` → DENIED with `cannot expand home-relative path` |
| `test_tilde_path_inside_sandbox_allowed` | `cat ~/work/notes.txt` → no sandbox reason, verdict ALLOWED |
| `test_validate_path_expands_tilde` | `validate_path("~/.ssh/id_rsa")` → DENIED; `validate_path("~/work/a.txt")` → ALLOWED |
| `test_non_tilde_tokens_unchanged` | `cat ./ok.txt` and `cat notes.txt` stay ALLOWED; `cat /opt/x` stays DENIED |

Rev 0.2 — all in `packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py`,
parametrized over MODERATE and PERMISSIVE where a level applies. The process `HOME` is pinned to a
temp dir (`monkeypatch.setenv`), so `/bin/sh -lc` never sources the real `~/.profile`. The sandbox is
`<tmp>/srv/work`, with secrets planted outside it.

| Test | Description |
|---|---|
| `test_default_work_dir_is_sandbox` | no `work_dir` → `pwd` prints the sandbox |
| `test_work_dir_outside_sandbox_denied` | tool-level, per-command and plan-step `work_dir=<outside>` + `cat secret.txt` → `CommandSecurityError`, secret never printed |
| `test_plan_file_step_work_dir_outside_denied` | plan `read_file` step with `work_dir=<outside>` → `CommandSecurityError` |
| `test_relative_work_dir_is_sandbox_relative` | `work_dir="sub"` (through `execute()`, i.e. the schema) → `pwd` prints `<sandbox>/sub` |
| `test_relative_per_command_work_dir_uses_tool_level_base` | tool-level `<sandbox>/a`, per-command `"b"` → runs in `<sandbox>/a/b` |
| `test_work_dir_symlink_out_of_sandbox_denied` | `<sandbox>/out -> <outside>` as `work_dir` → denied |
| `test_work_dir_dotdot_denied` | `work_dir="sub/../../outside"` → denied |
| `test_env_hijack_keys_denied` | `HOME`, `PATH`, `LD_PRELOAD`, `BASH_ENV`, `ENV`, `PYTHONPATH`, `GIT_CONFIG_COUNT`, `XDG_CONFIG_HOME` (tool-level and per-command) → denied, nothing runs (a planted `.profile` never prints) |
| `test_env_allowlisted_keys_pass` | `LANG=C`, `LC_ALL=C`, `CI=1`, `NO_COLOR=1` → command runs and sees the values |
| `test_env_allowlist_extensible_by_subclass` | subclass adds `MY_FLAG` → allowed |
| `test_no_sandbox_behaviour_unchanged` | `SecurityPolicy.moderate()` with no sandbox: `work_dir=<outside>` and `env={"MY_FLAG": "1"}` still run |
| `test_sanitizer_cwd_outside_sandbox_denied` | `CommandSanitizer.validate("cat notes.txt", cwd=<outside>)` → DENIED |
| `test_sanitizer_resolves_relative_tokens_against_cwd` | `<sandbox>/sub/link -> <outside>`; `validate("cat link/secret.txt", cwd=<sandbox>/sub)` → DENIED; same token with no `cwd` and no `<sandbox>/link` → ALLOWED |

Rev 0.3 — all in `packages/ai-parrot/tests/test_command_sanitizer_core.py` (already in the
contract), parametrized over MODERATE and PERMISSIVE with the sandbox at `<tmp home>/work`.

| Test | Description |
|---|---|
| `TestSandboxGluedPaths::test_denied` | `sort -o/opt/out`, `grep -f/abs`, `grep --file=/abs`, `grep -rf/abs`, `cat x=/abs`, `sort -o~/.profile`, `cp x of=~/.profile`, `sort -o..`, `ls ..`, `grep -r t ..` → DENIED |
| `TestSandboxGluedPaths::test_inside_allowed` | glued values inside the sandbox, `cut -d/`, `sort -t/`, `ls .`, `--since=2.weeks`, `--url=https://…` → ALLOWED |
| `TestSandboxGluedPaths::test_parent_dir_inside_sandbox_from_subdir` | `ls ..` with `cwd=<sandbox>/sub` → ALLOWED |
| `TestSandboxGluedPaths::test_validate_path_parent_dir` | `validate_path("..")` → DENIED |
| `TestSandboxShellExpansion` | `$HOME/x`, `${HOME}/x`, `ls $HOME`, `"$HOME"` → DENIED; quoted or escaped `$` → ALLOWED |
| `TestSandboxGlobs` | `./.[.]/x`, `.?/x`, `.*`, `~/work/.[.]/.bashrc`, `sub/.*/x`, a bracket glob, brace expansion, and `l*/secret.txt` through a symlink out → DENIED; globs inside and quoted patterns → ALLOWED |
| `TestSandboxRedirections` | `>/abs`, `x>/abs`, `>~/.profile`, `>>../log`, `</abs`, `tee>/abs` after a pipe, a leading `>/abs` → DENIED; `>out.txt`, `2>/dev/null`, `2> /dev/null`, `2>&1` → ALLOWED |
| `TestSandboxBareSymlinks` | `cat evil`, `cat -- evil`, `head -n1 evil`, `sort -oevil`, `cp x evil`, `cp -t evildir x`, `ls evildir`, `grep --file=evil`, `cd evildir` → DENIED; a link inside, `echo hello` → ALLOWED; the link is looked up in `cwd`, not the sandbox root |
| `TestSandboxGlobBudget` | `*/` × 12 over three looping symlinks → not ALLOWED, within seconds, reason names the entry budget; `*/` × 1000 → returns a verdict |
| `TestSandboxHereDocuments` | `<<'EOF'`, `<<"EOF"` and `<<-\END` bodies naming `/opt/y` → ALLOWED; a quoted `$HOME` body (PERMISSIVE) → ALLOWED; unquoted `$(…)` / backtick bodies, with or without a command → DENIED; a redirect or a path outside the body → DENIED; at PERMISSIVE an unquoted body, a `<<` in a comment or in `(( ))`, a CRLF or `$'…'` delimiter and a backslash-joined terminator all leave the following `cat /opt/y` checked → DENIED; `$[1<<2]` → DENIED |
| `TestSandboxGlobBudget::test_nul_byte_denied_without_raising` | `cat ~a\x00b/x`, `cat ~root\x00/x`, `ls a\x00b/*` → not ALLOWED, no exception (`issue:9a24af5f15a8`) |
| `TestSandboxComments` | a `'` or `"` inside a comment (also after `;`, or on the first line) and a backslash ending a comment leave the next line's `/opt/y` checked → DENIED at MODERATE and PERMISSIVE; `${a:- #}; cat /opt/y` and `cat <(true)#x /opt/y` → DENIED; `cat f # say "hi"` → ALLOWED; at PERMISSIVE a quoted comment right after a subshell's `)` (`(cat f)#it's`, `cat f;(true)#it's`) leaves the next line checked → DENIED |
| `TestSandboxLineContinuation` | `cat f \<newline>#it's`, `echo \<newline>#it's` and `cat <<\<newline>-'E'` (body ending at `\tE`) leave the next line's `/opt/y` checked → DENIED at MODERATE and PERMISSIVE; at PERMISSIVE `cat f; \<newline>#x "` and `(\<newline>(x<<"E"))` → DENIED; `cat $\<newline>HOME/x` → DENIED (shell expansion); `cat f \<newline>  g` → ALLOWED |
| `TestNoSandboxUnchanged` | without `sandbox_dir` the same commands stay ALLOWED (PERMISSIVE) |

### Rev 0.5 tests

Each issue's repro becomes DENIED at MODERATE and PERMISSIVE (with a `sandbox_dir` where the module
says so) in `test_command_sanitizer_core.py`; the ShellTool cases (non-login shell and `HOME`,
command-list re-check) go in `test_shell_tool_confinement.py`. Every deny case must fail on
`305dfe0c67`. ALLOWED controls: pipes, `2>/dev/null`, multi-line scripts, here-documents (quoted and
unquoted), `timeout 5 ls`, `env` listing, `sed -n 's/a/b/p'`, `awk '{print $1}'`, `awk '$1 > 5'`,
`git log -C`, `tar xf a.tar`, `cd sub` alone, and the interpreters when the caller lists them.

### Rev 0.6 tests

All in `test_command_sanitizer_core.py`. Every repro of the six issues becomes DENIED at the levels
its module names, at RESTRICTIVE with the program allowlisted where the check applies at every level,
and each deny case fails on `308da65722` (the FEAT-939 tip before rev 0.6). ALLOWED controls:
`sed '/re/d' f`, `sed '/start/,/end/{/x/d}' f`, `awk '/x/ {print}' f`, `grep -E '/api/' f`,
`grep -e /api/ f` under a `sandbox_dir`; `sed '1r x' f`, `awk '{print > "o"}' f` without one;
`sort f`, `tar -cf out.tar f`, `zip -q out.zip f`, `sha256sum f`, `git -c user.name=x commit -m m`,
`git config --get user.name`, `git log`, `read x` alone, `printf '%s' x`, `./x.sh` without a sandbox,
and `python3 x.py` / `rm f` at RESTRICTIVE when allowlisted. Without a `sandbox_dir`, the name-list,
`.git` and variable-setter checks change nothing.

### Rev 0.7 tests

The sanitizer cases go in a new file, `packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py`,
kept apart from `test_command_sanitizer_core.py`, which TASK-5909 edits in parallel. `TestSandboxGitHardening`
in `test_shell_tool_confinement.py` plants a hook, `core.fsmonitor` and a
`remote.<name>.uploadpack` command in a sandbox repository and asserts that none of them runs through
ShellTool. Every deny case fails on `6fdf16340d` (the FEAT-939 tip before rev 0.7). ALLOWED controls:
`wget -q URL`, `wget -e robots=off -r URL`, `wget --no-config URL`, `wget --user=a URL`; without a
`sandbox_dir`, `env LC_ALL=C sort f`, `GIT_AUTHOR_NAME=x git commit -m m`,
`env GIT_TERMINAL_PROMPT=0 git ls-remote origin`, `export FOO=bar`, `read x`, `printf '%s' x`,
`for f in a b; do echo x; done`; under a `sandbox_dir`, `git status`, `git log`, `git diff`,
`git commit -m m`, `git --version`, `git log -h`, `env -u LC_ALL git log`. Without a `sandbox_dir`,
`git x`, `git help log` and `env -i git log` keep their verdict.

### Rev 0.8 tests

`packages/ai-parrot/tests/security/test_command_sanitizer_code_runners.py` (TASK-5933) and
`packages/ai-parrot/tests/security/test_command_sanitizer_git_preflight.py` (TASK-5934) hold the sanitizer
cases; `test_shell_tool_confinement.py` gains `TestSandboxExecFile` (TASK-5933) and
`TestSandboxGitPreflight` / `TestSandboxActionLock` (TASK-5934). `TestSandboxGitPreflight` writes a
repository config directly (what `tar -x` of a crafted archive does) and asserts that git does not run:
`diff.external`, a `filter` clean driver, a `diff` textconv, a `merge` driver, a driver in an included
file, `core.worktree` outside the sandbox, a `.git` file pointing outside, a parent repository above the
sandbox. Mutation check: with the preflight patched out, the planted `diff.external` runs. Every deny case
fails on `f5fe016825` (the FEAT-939 tip before rev 0.8). ALLOWED controls: under a `sandbox_dir`,
`git status`, `git diff`, `git log | head -5`, `git add f && git commit -m m`, `a && b`, `cmd 2>&1`,
`cmd >&2`; through ShellTool `git init` outside a repository and `git status`, `git diff`, `git add`,
`git commit -m m` in a clean one; at PERMISSIVE without a `sandbox_dir`, `python3 x.py`, `node -v`, `make`,
`rg foo`; with the program allowlisted, `rg --pre-glob '*.gz' foo`, `fd -e py`, `fd -tx`, `man ls`,
`ag --nopager foo`.

### Rev 0.9 tests

`TestSandboxGitPreflight` (TASK-5934, rev 0.9) gains nested repositories built on the host: a nested
repository whose config sets a `filter` clean driver (`git status`, `git diff`, `git commit -am m` in the
outer repository), `diff.external` (`git diff --submodule=diff`), a repository two levels deep, a nested
`.git` file pointing outside the sandbox, a symbolic link to a repository outside the sandbox, a directory
mode `0o111` above a nested repository, and more nested repositories than `GIT_PREFLIGHT_MAX_REPOSITORIES`:
each is refused and the planted program does not run; with `_nested_repositories` patched to return `[]` the
nested clean filter runs (mutation check); a clean nested repository stays ALLOWED. `test_command_sanitizer_code_runners.py`
gains `TestPermissiveSandboxMoreRunners` (every Module 21 name DENIED at PERMISSIVE with a `sandbox_dir`,
ALLOWED without one) and `TestLessSecureMode` (`env -u LESSSECURE …` DENIED at every level;
`secure_pager_environment()`); `test_shell_tool_confinement.py` gains `TestSandboxLaunchers` (`setarch`,
`fakeroot`, `dbus-run-session` refused through ShellTool, nothing written outside) and `TestLessSecureMode`
(`less f` with `pty` and `stdin: ["!touch …"]` does not run the command at MODERATE with and without a
`sandbox_dir` and at PERMISSIVE with one; with `secure_pager_environment` patched to `{}` it runs: mutation
check). Every deny case fails on `30fc6b19e8`.

### Validation Contract

tests:
- packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py
- packages/ai-parrot/tests/security/test_command_sanitizer_exec_env.py
- packages/ai-parrot/tests/security/test_command_sanitizer_code_runners.py
- packages/ai-parrot/tests/security/test_command_sanitizer_git_preflight.py
- packages/ai-parrot/tests/test_command_sanitizer_core.py
- packages/ai-parrot-tools/tests/shell_tool/test_sandbox.py
- packages/ai-parrot-tools/tests/shell_tool/test_command_sanitizer.py
- packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py
- packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_security.py
- packages/ai-parrot-tools/tests/shell_tool/test_secure_shell_mixin.py
markers: none

## 5. Acceptance Criteria

- [ ] Every command in the issue's repro list (`cat ~/.bashrc`, `cat ~/.ssh/known_hosts`, `cat ~`,
      `ls ~`, `cp ~/x ./`, `cat ~root/x`) is DENIED at MODERATE and PERMISSIVE with a `sandbox_dir`.
- [ ] Unresolvable `~` forms are DENIED, not skipped.
- [ ] `~/<path inside the sandbox>` is still ALLOWED when the sandbox lives under `HOME`.
- [ ] All four files of the Validation Contract pass with `PYTHONPATH` pointing at the worktree's
      `packages/ai-parrot/src` and `packages/ai-parrot-tools/src`.
- [ ] `ruff check` and `black --check` (line length 120) are clean on the new test file; `ruff check`
      reports nothing new on `command_sanitizer.py`.

Rev 0.2:

- [ ] With `sandbox_dir`, the issue's repro is denied at MODERATE and PERMISSIVE: `work_dir` outside
      the sandbox (tool-level, per-command, plan step), `env` `HOME` (the planted `.profile` never
      runs) and `env` `PATH` (the planted `ls` never runs).
- [ ] With `sandbox_dir` and no `work_dir`, commands run in the sandbox root.
- [ ] Allowlisted env keys still reach the subprocess; a subclass can extend the allowlist.
- [ ] Without `sandbox_dir`, `work_dir` and `env` behave as before (tests prove it).
- [ ] All seven files of the Validation Contract pass with `PYTHONPATH` pointing at the worktree's
      `packages/ai-parrot/src` and `packages/ai-parrot-tools/src`.
- [ ] `ruff check` and `black --check` clean on the changed and new files.

Rev 0.3:

- [ ] Every repro of `issue:0cbd4c82688f`, `issue:5ecad43d6fe7`, `issue:7f05aaf6b531` and
      `issue:303def078376` is DENIED at MODERATE and PERMISSIVE with `sandbox_dir`.
- [ ] Glob validation is bounded (looping symlinks, `*/` × 1000) and never raises.
- [ ] Only a quoted, plain here-document body is skipped; every ambiguous body is checked.
- [ ] A quote or backslash inside a `#` comment cannot hide the next line from the check.
- [ ] An unquoted backslash-newline cannot hide a line, a here-document end or an expansion from the
  check.
- [ ] `2>/dev/null`, `2>&1`, quoted regex and awk patterns, `cut -d/` and globs that match only inside
      the sandbox stay ALLOWED. Without `sandbox_dir` nothing changes.
- [ ] All seven files of the Validation Contract pass.
- [ ] `ruff check` clean on both changed files; `black --check` clean on `command_sanitizer.py`.

Rev 0.5:

- [ ] Every repro of `issue:41a3a446883b`, `issue:cb66794dbfa5`, `issue:d0afd898c480`,
      `issue:289c322ea84c`, `issue:41eebc05bb80` and `issue:679a24dbdb4f` is DENIED (at the levels and
      with the `sandbox_dir` setting each module names), and each deny case fails on `305dfe0c67`.
- [ ] The ALLOWED controls listed in §4 "Rev 0.5 tests" stay ALLOWED.
- [ ] Under a `sandbox_dir`, `RunCommand` runs `/bin/sh -c` and the subprocess sees `HOME=/nonexistent`;
      without one it still runs `/bin/sh -lc` with the inherited `HOME`.
- [ ] All seven files of the Validation Contract pass, and so do the other `shell_tool` test files.
- [ ] `ruff check` clean on the changed files; `black --check` clean on `command_sanitizer.py`.

Rev 0.6:

- [ ] Every repro of `issue:5182993c8f59`, `issue:16bd7cc9020d`, `issue:bdef9404cd5a`,
      `issue:5a16bd2cd057` and `issue:ecec1c099eb7` is DENIED at the levels each module names, and each
      deny case fails on `308da65722`.
- [ ] `sed '/re/d' f`, `awk '/x/ {print}' f` and `grep -E '/api/' f` are ALLOWED under a `sandbox_dir`
      (`issue:7cde092900f9`), and the §4 "Rev 0.6 tests" controls stay ALLOWED.
- [ ] `SecurityPolicy.restrictive()` with no `command_rules` and no allowed commands still has
      `command_rules == {}`; explicit `command_rules` are kept as given.
- [ ] All seven files of the Validation Contract pass, and so do the other `shell_tool` test files.
- [ ] `ruff check` clean on the changed files; `black --check` clean on `command_sanitizer.py`.

Rev 0.7:

- [ ] Every repro of `issue:11d7e1d85efa` and `issue:855b5230e161` is DENIED at MODERATE, PERMISSIVE and
      RESTRICTIVE with the program allowlisted, with and without a `sandbox_dir`; each deny case fails on
      `6fdf16340d`.
- [ ] Under a `sandbox_dir`, `git <alias>`, `git help log`, `git log --help`, `git submodule update`,
      `env -i git log` and `env -u GIT_CONFIG_COUNT git log` are DENIED; without one they keep their verdict.
- [ ] Through ShellTool under a `sandbox_dir`, a planted hook, `core.fsmonitor` and
      `remote.<name>.uploadpack` never run; without a `sandbox_dir` the subprocess environment is unchanged.
- [ ] The §4 "Rev 0.7 tests" controls stay ALLOWED.
- [ ] All eight files of the Validation Contract pass, and so do the other `shell_tool` test files.
- [ ] `ruff check` clean on the changed files; `black --check` clean on `command_sanitizer.py` and the new
      test file.

Rev 0.8:

- [ ] Every repro of `issue:96ae06853ba1` is DENIED at PERMISSIVE with a `sandbox_dir`, and so are
      `node -e …`, `python3 x.py`, `python3.12 x.py`, `make` and `npx x`; the `rg`/`fd`/`man`/`ag`/`ack`
      options and the vi family are DENIED at every level with the program allowlisted; each deny case
      fails on `f5fe016825`.
- [ ] Through ShellTool at PERMISSIVE with a `sandbox_dir`, `x.sh` does not run the script `x.sh`.
- [ ] Through ShellTool under a `sandbox_dir`, git does not run when the repository's config sets
      `diff.external` or a `filter`, `diff` (`command`/`textconv`) or `merge` driver (directly or through
      `include.path`), when `core.worktree` or a `.git` file points outside the sandbox, or when the
      repository is a parent of the sandbox: the command is refused with `CommandSecurityError`, and the
      planted `diff.external` runs when the preflight is patched out (mutation check).
- [ ] Under a `sandbox_dir`, `tar -xf a.tar | git diff`, `cp -r d/. . && git status`, `tar -xf a.tar &`,
      `ls &> f` and `setsid tar -xf a.tar` are DENIED; without a `sandbox_dir` they keep their verdict.
- [ ] Two concurrent ShellTool calls on one sandbox run one after the other.
- [ ] The §4 "Rev 0.8 tests" controls stay ALLOWED and run.
- [ ] All ten files of the Validation Contract pass, and so do the other `shell_tool` test files.
- [ ] `ruff check` clean on the changed files; `black --check` clean on `command_sanitizer.py` and the new
      test files.

Rev 0.9:

- [ ] Through ShellTool under a `sandbox_dir`, a command that runs git is refused and does not run when a
      nested repository of the work tree (any depth) sets a driver or `diff.external`, holds a `.git` file
      pointing outside the sandbox or is a symbolic link to a repository outside it, when a directory of the
      work tree cannot be read, or when the work tree holds more nested repositories or entries than the
      caps; a clean nested repository stays ALLOWED; mutation check as in §4 "Rev 0.9 tests".
- [ ] Every Module 21 name is DENIED at PERMISSIVE with a `sandbox_dir` and keeps its verdict without one;
      through ShellTool, `setarch x86_64 sh -c …`, `fakeroot sh -c …` and `dbus-run-session sh -c …` write
      nothing outside the sandbox.
- [ ] Through ShellTool, `less f` with `pty` and `stdin: ["!touch …"]` does not run the command at MODERATE
      (with and without a `sandbox_dir`) or at PERMISSIVE with one; `env -u LESSSECURE …` is DENIED at every
      level that allows `env`.
- [ ] Each deny case fails on `30fc6b19e8`; all ten files of the Validation Contract pass; `ruff check` and
      `black --check` clean on the changed files.

---

## 6. Codebase Contract

Verified against `021ec3ff57bb6c761638805f1eab00b8b81ebe07` (`origin/dev`, 2026-12-02).

### Verified Imports

```python
from parrot.security.command_sanitizer import (  # packages/ai-parrot/src/parrot/security/command_sanitizer.py
    CommandSanitizer,   # :570
    CommandVerdict,
    SecurityPolicy,     # moderate() :434, permissive() :472
)
# command_sanitizer.py already imports: os (:27), shlex (:29), Path (:32), List/Tuple (:33)
```

### Existing Class Signatures

```python
# packages/ai-parrot/src/parrot/security/command_sanitizer.py
class CommandSanitizer:                                                           # :570
    def __init__(self, policy: SecurityPolicy) -> None:                           # :599 — sets self._sandbox_resolved = Path(sandbox_dir).resolve()
    def validate(self, command: str) -> ValidationResult:                         # :624 — tokens = shlex.split(raw); Layer 5 at :717-722
    def _check_path_sandbox(self, tokens: List[str]) -> Tuple[List[str], float]:  # :935
    def validate_path(self, path: str) -> ValidationResult:                       # :1007 — calls _check_path_sandbox(["__path_check__", path])

class SecurityPolicy:
    @classmethod
    def moderate(cls, ..., sandbox_dir: Optional[str] = None, ...) -> "SecurityPolicy":    # :434
    @classmethod
    def permissive(cls, ..., sandbox_dir: Optional[str] = None, ...) -> "SecurityPolicy":  # :472
```

### Does NOT Exist (Anti-Hallucination)

- No tilde or `HOME` handling anywhere in `command_sanitizer.py` today (`expanduser` occurs 0 times).
- No `packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py` yet.
- `ValidationResult` has no `expanded_path` field — the expansion is reported only in the reason
  string.

### Edit Sites (Blueprint Anchors)

Verified against: `021ec3ff57bb6c761638805f1eab00b8b81ebe07`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | `            if "/" not in token and not token.startswith(".."):` | `command_sanitizer.py:959` | 1 |
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | `                if not Path(token).is_absolute():` | `command_sanitizer.py:963` | 1 |
| `packages/ai-parrot/tests/security/test_command_sanitizer_tilde.py` | CREATE | — | — | — |

### Rev 0.2 contract

Verified against `2ab58668e8e7ccb9a14895d1a07528346d6a6231` (FEAT-939 branch tip, PR #2230,
2026-12-02).

```python
# packages/ai-parrot/src/parrot/security/command_sanitizer.py — imports os (:28), Path (:33),
#   Dict/List/Optional/Set/Tuple (:34)
class CommandSanitizer:
    def validate(self, command: str) -> ValidationResult:                         # :739 — Layer 5 at :833-837
    def _check_path_sandbox(self, tokens: List[str]) -> Tuple[List[str], float]:  # :1043 — relative join at :1093
    def validate_path(self, path: str) -> ValidationResult:                       # :1136
class CommandSecurityError(Exception):
    def __init__(self, message: str, result: ValidationResult) -> None: ...
@dataclass(frozen=True)
class ValidationResult:  # verdict, command, reasons=(), sanitized_command=None, risk_score=0.0; .is_allowed

# packages/ai-parrot-tools/src/parrot_tools/shell_tool/security.py
#   imports: from typing import Optional (:15); re-exports CommandSanitizer, CommandSecurityError,
#   CommandVerdict, SecurityPolicy, ValidationResult from parrot.security.command_sanitizer (:17)
class SecureShellMixin:                                         # :45
    _sanitizer: Optional[CommandSanitizer] = None               # :68
    def validate_command(self, command: str) -> ValidationResult:  # :78
    def assert_command_safe(self, command: str) -> None:           # :97

# packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py
class ShellTool(SecureShellMixin, AbstractTool):
    async def _execute(..., work_dir=None, ..., env=None, ...)  # :70 — `work_dir=work_dir or os.getcwd(),` at :87 and :98
    async def _run_commands(...)                                # :131 — `self.assert_command_safe(c.command)` at :146
    def _make_action_from_cmdobj(spec, default_timeout, base_work_dir, base_env, ...)  # :167 — work_dir/env merge :178-181
    async def _run_plan(...)                                    # :215 — step work_dir :232, `assert_command_safe` :254

# packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py
class ShellToolArgs:  # work_dir Field :92, env Field :94, _abs_or_none :97-102 (`Path(v).expanduser().resolve()`)
class BaseAction:     # _run_subprocess: env = os.environ + self.env (:181-182); cwd=work_dir (:192, :275)
```

Does NOT exist yet: any `cwd` parameter on `CommandSanitizer.validate` or the mixin;
`confine_work_dir`, `assert_env_safe`, `allowed_env_keys`, `allowed_env_prefixes`;
`packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py`.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | `    def validate(self, command: str) -> ValidationResult:` | `:739` | 1 |
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | `            path_reasons, path_risk = self._check_path_sandbox(tokens)` | `:834` | 1 |
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | `                        resolved = (self._sandbox_resolved / path_token).resolve()` | `:1093` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/security.py` | MODIFY | `    def assert_command_safe(self, command: str) -> None:` | `:97` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py` | MODIFY | `                work_dir=work_dir or os.getcwd(),` | `:87`, `:98` | 2 |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py` | MODIFY | `        work_dir = spec.work_dir or base_work_dir` | `:178` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/tool.py` | MODIFY | `            step_work_dir = step.work_dir or work_dir` | `:232` | 1 |
| `packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py` | MODIFY | `        return str(Path(v).expanduser().resolve())` | `:102` | 1 |
| `packages/ai-parrot-tools/tests/shell_tool/test_shell_tool_confinement.py` | CREATE | — | — | — |

### Rev 0.3 contract

Verified against `fb7ae348fe` (FEAT-939 branch tip after TASK-5879, 2026-12-02). The module already
imports `os`, `re`, `shlex`, `dataclass`, `Path` and `List/Optional/Tuple`; rev 0.3 adds `import fnmatch`
and `import glob`.

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | `            path_reasons, path_risk = self._check_path_sandbox(tokens, base=base)` | `:843` | 1 |
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | `    def _check_path_sandbox(self, tokens: List[str], base: Optional[Path] = None) -> Tuple[List[str], float]:` | `:1080` | 1 |
| `packages/ai-parrot/src/parrot/security/command_sanitizer.py` | MODIFY | `            sandbox_reasons, sandbox_risk = self._check_path_sandbox(["__path_check__", path])` | `:1202` | 1 |
| `packages/ai-parrot/tests/test_command_sanitizer_core.py` | MODIFY | append after the last line (`:150`) | — | — |

Does not exist before rev 0.3: `_ShellWord`, `_shell_words`, `_sandbox_argument_words`, any `glob`
import, and any `/dev/null` exemption in the sandbox check.

---

### Rev 0.5 contract

Verified against `305dfe0c67` (FEAT-939 tip after `/sdd-done`, 2026-12-02). Each task file carries
its own anchors. The module imports `field` (`:33`), `Dict` (`:36`) and `re` (`:31`) already; rev 0.5
adds `Callable` and `FrozenSet` to the `typing` import.

| File | Symbol | Verified at |
|---|---|---|
| `command_sanitizer.py` | `class _ShellWord` | `:710` |
| `command_sanitizer.py` | `def _shell_words(command: str, skip_comments: bool = False) -> List[_ShellWord]:` | `:774` |
| `command_sanitizer.py` | `class CommandSanitizer` / `def __init__(self, policy: SecurityPolicy) -> None:` | `:1137` / `:1166` |
| `command_sanitizer.py` | `def _check_command_rule(` | `:1471` |
| `command_sanitizer.py` | `def moderate(` | `:554` |
| `shell_tool/security.py` | `def set_security_policy(self, policy: SecurityPolicy) -> None:` | `:141` |
| `shell_tool/actions.py` | `argv = ["/bin/sh", "-lc", self.cmd]` | `:14` |
| `shell_tool/models.py` | `env = os.environ.copy()` | `:226` |
| `shell_tool/tool.py` | `async def _run_commands(` | `:142` |

Does not exist before rev 0.5: `_simple_commands`, `_UnclearCommandLine`, `_Launcher`, `_LAUNCHERS`,
`_SANDBOX_INTERPRETERS`, `env_assignment_allowed`, `SANDBOX_HOME`, `_sed_script_problem`,
`_awk_program_problem`.

### Rev 0.6 contract

Verified against `308da65722` (FEAT-939 tip, 2026-12-02). The module imports `dataclass, field` from
`dataclasses` (`:33`) and `Callable, Dict, FrozenSet, List, Optional, Set, Tuple` (`:36`).

| File | Symbol | Verified at |
|---|---|---|
| `command_sanitizer.py` | `_DEFAULT_DENIED_COMMANDS: Set[str] = {` | `:172` |
| `command_sanitizer.py` | `def _default_command_rules() -> Dict[str, CommandRule]:` | `:354` |
| `command_sanitizer.py` | `def restrictive(` / `command_rules=command_rules or {},` | `:522` / `:546` |
| `command_sanitizer.py` | `_GIT_VALUE_OPTIONS = frozenset(` | `:733` |
| `command_sanitizer.py` | `def _chdir_option_problem(name: str, args: List[str]) -> Optional[str]:` | `:924` |
| `command_sanitizer.py` | `def _sed_script_problem(script: str, brackets: str) -> Optional[str]:` | `:1169` |
| `command_sanitizer.py` | `def _sed_problem(args: List["_ShellWord"]) -> Optional[str]:` | `:1263` |
| `command_sanitizer.py` | `def _awk_program_problem(program: str, brackets: str = "") -> Optional[str]:` | `:1366` |
| `command_sanitizer.py` | `def _awk_problem(args: List["_ShellWord"]) -> Optional[str]:` | `:1460` |
| `command_sanitizer.py` | `def _sandbox_argument_words(command: str) -> List[_ShellWord]:` | `:1759` |
| `command_sanitizer.py` | `def _simple_commands(command: str) -> List[List[_ShellWord]]:` | `:1781` |
| `command_sanitizer.py` | `def _split_command_words(words: List[_ShellWord]) -> Tuple[List[_ShellWord], List[_ShellWord]]:` | `:1825` |
| `command_sanitizer.py` | `def _check_simple_command(` | `:2451` |
| `command_sanitizer.py` | `def _word_sandbox_problem(self, word: _ShellWord, base: Path, budget: _ScanBudget)` | `:2727` |

Does not exist before rev 0.6: `_pattern_words`, `_name_list_problem`, `_exec_option_problem`,
`_git_repository_problem`, a `files` parameter on the sed/awk readers.

### Rev 0.7 contract

Verified against `6fdf16340d` (FEAT-939 tip with TASK-5909, 2026-12-02). `command_sanitizer.py` imports
`re` (`:31`), `dataclass, field, replace` (`:33`) and `Callable, Dict, FrozenSet, List, Optional, Set, Tuple`
(`:36`); `models.py` imports `os` (`:5`).

| File | Symbol | Verified at |
|---|---|---|
| `command_sanitizer.py` | `_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")` | `:765` |
| `command_sanitizer.py` | `_DECLARATION_COMMANDS = frozenset({"export", "readonly", "declare", "typeset", "local"})` | `:771` |
| `command_sanitizer.py` | `class _LaunchedCommand:` | `:884` |
| `command_sanitizer.py` | `def _launched_command(name: str, launcher: _Launcher, args: List["_ShellWord"]) -> _LaunchedCommand:` | `:900` |
| `command_sanitizer.py` | `_VARIABLE_SETTERS = frozenset({"read", "mapfile", "readarray", "getopts", "let", "for", "select", "unset"})` | `:1206` |
| `command_sanitizer.py` | `_VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")` | `:1209` |
| `command_sanitizer.py` | `_EXEC_OPTIONS: Dict[str, _OptionTable] = {` | `:1266` |
| `command_sanitizer.py` | `def _exec_option_problem(name: str, args: List[str]) -> Optional[str]:` | `:1481` |
| `command_sanitizer.py` | `def _git_repository_problem(args: List[str]) -> Optional[str]:` | `:1500` |
| `command_sanitizer.py` | `def _split_command_words(words: List[_ShellWord]) -> Tuple[List[_ShellWord], List[_ShellWord]]:` | `:2784` |
| `command_sanitizer.py` | `def _check_simple_command(` / `def _check_launched(` | `:3411` / `:3524` |
| `models.py` | `SANDBOX_HOME = "/nonexistent"` / `env["HOME"] = SANDBOX_HOME` | `:171` / `:240` |

Does not exist before rev 0.7: `_wget_exec_problem`, `_EXEC_VARIABLES`, `_EXEC_VARIABLE_PREFIXES`,
`_is_exec_variable`, `_exec_variable_problem`, `_GIT_SANDBOX_SUBCOMMANDS`, `_git_sandbox_subcommand_problem`,
`sandbox_git_environment`, `_GIT_SANDBOX_OPTIONS`, `_GIT_SANDBOX_ANY_OPTIONS`, `_SANDBOX_GIT_CONFIG`,
`_SANDBOX_GIT_VARIABLES`, `_Launcher.clear_options` / `_Launcher.unset_options`, `_LaunchedCommand.cleared` /
`_LaunchedCommand.unset`.

### Rev 0.8 contract

Verified against `f5fe016825` (FEAT-939 tip after rev 0.7, 2026-12-03). `command_sanitizer.py` imports `os`
(`:30`), `re` (`:31`) and `Callable, Dict, FrozenSet, List, Optional, Set, Tuple` (`:36`); `models.py`
imports `asyncio` (`:4`), `os` (`:5`), `Path` (`:10`) and `sandbox_git_environment` (`:12`).

| File | Symbol | Verified at |
|---|---|---|
| `command_sanitizer.py` | `class CommandSecurityError(Exception):` / `def __init__(self, message: str, result: ValidationResult) -> None:` | `:142` / `:156` |
| `command_sanitizer.py` | `def permissive(` | `:644` |
| `command_sanitizer.py` | `_SANDBOX_INTERPRETERS: FrozenSet[str] = frozenset({"python", "python3", "pip", "node", "npm"})` | `:781` |
| `command_sanitizer.py` | `_MAX_LAUNCH_DEPTH = 8` / `_LAUNCHERS: Dict[str, _Launcher] = {` | `:783` / `:819` |
| `command_sanitizer.py` | `def _launched_command(name: str, launcher: _Launcher, args: List["_ShellWord"]) -> _LaunchedCommand:` | `:910` |
| `command_sanitizer.py` | `class _OptionTable:` / `def _refused_option(args: List[str], table: _OptionTable) -> Optional[str]:` | `:1036` / `:1091` |
| `command_sanitizer.py` | `_EXEC_VARIABLES = frozenset(` / `_EXEC_OPTIONS: Dict[str, _OptionTable] = {` | `:1273` / `:1423` |
| `command_sanitizer.py` | `def _exec_option_problem(name: str, args: List[str]) -> Optional[str]:` | `:1690` |
| `command_sanitizer.py` | `def sandbox_git_environment() -> Dict[str, str]:` | `:1915` |
| `command_sanitizer.py` | `def _shell_words(command: str, skip_comments: bool = False, for_commands: bool = False) -> List[_ShellWord]:` | `:2918` |
| `command_sanitizer.py` | `def _simple_commands(command: str) -> List[List[_ShellWord]]:` | `:3188` |
| `command_sanitizer.py` | `def _split_command_words(words: List[_ShellWord]) -> Tuple[List[_ShellWord], List[_ShellWord]]:` | `:3232` |
| `command_sanitizer.py` | `def _check_simple_commands(self, command: str, base: Optional[Path] = None) -> Tuple[List[str], float]:` | `:3831` |
| `command_sanitizer.py` | `def _check_simple_command(` | `:3859` |
| `models.py` | `class BaseAction:` / `async def run(self) -> ActionResult:` / `async def _run_subprocess(self, argv: Sequence[str]) -> ActionResult:` | `:175` / `:222` / `:228` |
| `models.py` | `env.update(sandbox_git_environment())` | `:244` |
| `actions.py` | `class RunCommand(BaseAction):` / `argv = ["/bin/sh", "-c" if self.sandboxed else "-lc", self.cmd]` | `:10` / `:18` |
| `tool.py` | `def _make_action_from_cmdobj(` / `elif raw.endswith(".sh") or raw.startswith(("./", "/")):` | `:193` / `:231` |
| `security.py` | `def _sandbox_root(self) -> Optional[Path]:` | `:169` |

Does not exist before rev 0.8: `_SANDBOX_PERMISSIVE_DENIED`, `_GIT_LINE_COMPANIONS`, `command_programs`,
`git_config_problem`, `_shell_words(..., operator_runs=...)`, `GIT_PREFLIGHT_TIMEOUT`,
`BaseAction._git_preflight_problem`, `BaseAction._command_env`, a ShellTool per-sandbox lock.

---

### Rev 0.9 contract

```python
# packages/ai-parrot/src/parrot/security/command_sanitizer.py @ 30fc6b19e8
#   imports os (:30); Callable/Dict/FrozenSet/List/Optional/Set/Tuple from typing (:36)
_SANDBOX_PERMISSIVE_DENIED: FrozenSet[str] = (...)                     # :801
_SANDBOX_GIT_VARIABLES: Dict[str, str] = {...}                         # :1973
def sandbox_git_environment() -> Dict[str, str]: ...                   # :1985
def git_config_problem(listing: bytes) -> Optional[str]: ...           # :2021
class CommandSanitizer:
    def _check_launched(self, ...): ...                                # :4250
    #   :4281 "if self._sandbox_resolved is not None:"; :4290 "for variable in launched.unset:"
# packages/ai-parrot-tools/src/parrot_tools/shell_tool/models.py @ 30fc6b19e8
#   imports asyncio (:4), os (:5), Path (:11); Dict/List/Optional/Sequence/Tuple from typing (:3);
#   git_config_problem, sandbox_git_environment from parrot.security.command_sanitizer (:13)
GIT_PREFLIGHT_TIMEOUT = 10                                             # :177
class _GitPreflightError(Exception): ...                               # :197
def _repository_location_problem(output: bytes, root: Path) -> Optional[str]: ...   # :201
class BaseAction:
    def _command_env(self) -> Dict[str, str]: ...                      # :274
    async def _git_preflight_problem(self) -> Optional[str]: ...       # :289
    async def _run_git_check(self, args: Sequence[str], env: Dict[str, str]) -> Tuple[int, bytes, bytes]: ...  # :321
```

Does not exist before rev 0.9: `_nested_repositories`, `GIT_PREFLIGHT_MAX_REPOSITORIES`,
`GIT_PREFLIGHT_MAX_ENTRIES`, `_SECURE_PAGER_VARIABLES`, `secure_pager_environment`.

## 7. Implementation Notes & Constraints

- Work only inside the worktree from
  `parrot sdd worktree ensure --slug security-command-sanitizer-fixes --feature-id FEAT-939`.
- Run tests with
  `PYTHONPATH=<wt>/packages/ai-parrot/src:<wt>/packages/ai-parrot-tools/src` so the shared venv
  imports the worktree's sources.
- Watch for concurrent edits to `command_sanitizer.py`: FEAT-935 (`shelltool-hardening`, rev 0.3)
  plans to touch the same file after this fix lands (its §7 asks for this fix first).
- Worktree strategy: single feature worktree, one task per issue (TASK-5878 rev 0.1, TASK-5879
  rev 0.2), run in order.
- **FEAT-935 interaction (rev 0.2).** FEAT-935 (not started; no index or branch on 2026-12-02) wraps
  ShellTool commands with rtk. Two of its assumptions change:
  - `assert_command_safe` now runs inside `_make_action_from_cmdobj` rather than at `tool.py:146` /
    `:254`. It still sees the real, unprefixed command before the action exists, so FEAT-935's
    `test_sanitizer_sees_real_command` still holds.
  - Under `sandbox_dir`, an agent-supplied `RTK_TEE_DIR` is now **denied** by the env allowlist
    instead of being overridden. FEAT-935 must inject its forced value after `assert_env_safe`, and
    its `test_agent_cannot_override_tee_dir` should expect `CommandSecurityError`.
- Rev 0.2 tests pin the process `HOME`: on a host whose real `~/.profile` is not POSIX-sh clean,
  every `/bin/sh -lc` run fails with `rc=2` (seen on the author's machine), which would mask results.

---

## Consequences

<!-- decision-audit: input_digest=sha256:9a3631c85163a1951b75f276aebdc3e3a817e9dad0fd412f8276942519e0231e evaluation_digest=sha256:fcce224d100842cc51c6df00c01168bedf572ed7655de0bb8038d5125cbd2ccc rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/53eb7450-f5da-4c12-b876-08e0f58b6634/scratchpad/bl/baseline-2ab58668e8e7/sdd/specs/security-command-sanitizer-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: not recorded
- Unmapped tags: security, shell-tool
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "security",
      "shell-tool"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/-home-jesuslara-proyectos-ai-parrot/53eb7450-f5da-4c12-b876-08e0f58b6634/scratchpad/bl/baseline-2ab58668e8e7/sdd/specs/security-command-sanitizer-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:fcce224d100842cc51c6df00c01168bedf572ed7655de0bb8038d5125cbd2ccc",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:9a3631c85163a1951b75f276aebdc3e3a817e9dad0fd412f8276942519e0231e",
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
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

None. Rev 0.3 folds in `issue:0cbd4c82688f` (flag-attached / `key=` paths, bare `..`, PERMISSIVE
`$HOME`), `issue:5ecad43d6fe7` (globs that expand to `..`), `issue:7f05aaf6b531` (redirection
targets) and `issue:303def078376` (bare-name symlinks in the working directory). Still filed, not
folded in at rev 0.3: `issue:cb66794dbfa5`, `issue:679a24dbdb4f`, `issue:d0afd898c480`,
`issue:41eebc05bb80` and `issue:289c322ea84c`. Rev 0.5 folds them in with the policy decisions the user
took on 2026-12-02 (see "Overview — rev 0.5"), plus `issue:41a3a446883b`. Still open, not folded in:
`issue:16bd7cc9020d` (exec-capable options of allowed programs, `trap`/`alias`, other launchers).
Rev 0.6 folds in `issue:16bd7cc9020d`, `issue:5182993c8f59`, `issue:bdef9404cd5a`,
`issue:ecec1c099eb7`, `issue:5a16bd2cd057` and `issue:7cde092900f9`. Still open after rev 0.6:
`issue:a06075fae131` (git routes the word checks cannot see) and `issue:11d7e1d85efa` (`wget`
askpass). Rev 0.7 folds in `issue:11d7e1d85efa`, `issue:855b5230e161` and the hardening part of
`issue:a06075fae131`; the rest of that issue is re-filed. Rev 0.8 folds in that re-filed issue, `issue:27b2917b3493`, and
`issue:96ae06853ba1`, with the decisions the user took on 2026-12-03.

---

## 9. Design Research Cross-Check

Skipped: a one-function fail-closed fix whose shape the issue already prescribes.

---

## 10. Documentation

- **Policy**: `none` — no wiki page documents the sanitizer's sandbox path rules today; the
  behaviour is captured in the `_check_path_sandbox` docstring and the regression tests.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-02 | Jesus Lara (with Claude) | Initial spec for FEAT-939 resolving `issue:6f200c0c9ee8` |
| 0.2 | 2026-12-02 | Jesus Lara (with Claude) | Adds Module 2 (TASK-5879) resolving `issue:3620bd888c1c`: ShellTool `work_dir` / `env` confinement and `CommandSanitizer.validate(cwd=...)`; PR #2230 still open |
| 0.3 | 2026-12-02 | Jesus Lara (with Claude) | Adds Module 3 (TASK-5880) resolving `issue:0cbd4c82688f`, `issue:5ecad43d6fe7`, `issue:7f05aaf6b531` and (after review) `issue:303def078376`: Layer 5 reads shell words, checks glued values, bare `..`, redirection targets, glob matches and bare-name symlinks, denies expansions it cannot predict, bounds glob expansion and skips only unambiguous (quoted, plain) here-document bodies; also `issue:9a24af5f15a8` (NUL bytes); after review, reads a command holding `#` with comments both kept and dropped |
| 0.4 | 2026-12-02 | Jesus Lara (with Claude) | Review follow-ups on TASK-5879: plan overrides checked before step one (`issue:1c09d2c4b5fc`), overridable `env_value_allowed` (`issue:4324c11dfd99`), sandbox root resolved once (`issue:155c9e1f2fc3`), `~` expanded in per-command/step `work_dir` (`issue:1b9d3ad98e71`), spec and tests brought up to date (`issue:cd2690ea3454`); lint and format pass on the changed files |
| 0.5 | 2026-12-02 | Jesus Lara (with Claude) | Adds Modules 4–9 (TASK-5897–5902) resolving `issue:41a3a446883b` (Layers 3/4 on every simple command), `issue:cb66794dbfa5` (assignments), `issue:d0afd898c480` (launchers and interpreters), `issue:289c322ea84c` (directory changes), `issue:41eebc05bb80` (`sed`/`awk`) and `issue:679a24dbdb4f` (command lists); files `issue:16bd7cc9020d` for what stays out |
| 0.6 | 2026-12-02 | Jesus Lara (with Claude) | Adds Modules 10–15 (TASK-5903–5908) resolving `issue:5a16bd2cd057` (`source`/`.`), `issue:bdef9404cd5a` (awk at every level, RESTRICTIVE default rules), `issue:ecec1c099eb7` (sed at every level), `issue:7cde092900f9` (pattern words), `issue:5182993c8f59` (name lists) and `issue:16bd7cc9020d` (options that run commands, git config, builtins); re-files `issue:a06075fae131`, files `issue:11d7e1d85efa` |
| 0.7 | 2026-12-02 | Jesus Lara (with Claude) | Adds Modules 16–18 (TASK-5910–5912) resolving `issue:11d7e1d85efa` (`wget` askpass and wgetrc commands), `issue:855b5230e161` (variables that make a program run a command, at every level) and the hardening part of `issue:a06075fae131` (git's environment and built-in subcommands under a `sandbox_dir`); re-files the rest |
| 0.8 | 2026-12-03 | Jesus Lara (with Claude) | Adds Modules 19–20 (TASK-5933–5934) resolving `issue:96ae06853ba1` (under a `sandbox_dir` PERMISSIVE denies interpreters, build runners and the issue's programs; their command options and the vi family are refused at every level; no `ExecFile` under a sandbox) and `issue:27b2917b3493` (ShellTool checks where git's repository is and what its config runs before a command that runs git, one action at a time per sandbox; git lines hold only output filters; background `&` and `setsid` refused under a sandbox) |
| 0.9 | 2026-12-03 | Jesus Lara (with Claude) | Review of rev 0.8: the git check also reads every nested repository of the work tree (TASK-5934); Module 21 (TASK-5935) adds the code runners, launchers and multiplexers PERMISSIVE missed under a `sandbox_dir` (`issue:96ae06853ba1`); Module 22 (TASK-5936) runs every command with `LESSSECURE=1` and refuses `env -u LESSSECURE` (`issue:6bfbae368128`) |
