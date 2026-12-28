# TASK-6694: Fail-closed pre-engine Bash allowlist for the coder fallback gate

**Feature**: FEAT-1064 — Harden the sdd-worker coder fallback gate (Bash writes, command matcher, mark forgery)
**Spec**: `sdd/specs/scripts-coder-fallback-gate-tech-debt.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6693
**Assigned-to**: unassigned
**Discovered-from**: `issue:2f5250bd0ac7`

---

## Context

This task implements spec §3 **M2**.

While the gate is active (`PARROT_SDD_CODER_PREFLIGHT=reachable` and no valid engine mark), the Bash branch of
`_evaluate` only refuses commands that `_is_fallback_command` recognises as word sequences. Bash can therefore still
write code (`echo >`, `sed -i`, `tee`, `cp`, `git apply`, `python -c`), the matcher misses wrapped forms (`bash -c`,
`eval`, `$P sdd task close`, `parrot --quiet sdd task close`, `python -m parrot.sdd.cli`), and Bash can write the
mark file (issue:2f5250bd0ac7 (a), (b), (c)).

This task replaces that branch with `bash_violation()`: a raw-text backstop, refusal of constructs a text parser
cannot judge, and a fail-closed allowlist of read-only programs, with writes allowed only to `/dev/null` and into
`sdd/`. TASK-6693 (spec M1) already supplies the frozen `root` (`project_root`) and the validated mark.

The window this allowlist governs is short: it ends at the first successful `coder_begin_execution`. The commands the
worker prompt runs before that (`printenv PARROT_SDD_CODER_PREFLIGHT`, `sleep 15`, the UUID one-liner, reads) stay
allowed.

**Sandbox note.** `coder_fallback_gate.py` is a native-sandbox control file: the worker session itself cannot write
it in the feature worktree. Coder seats can, because they work in pool sub-worktrees. If this task falls to the worker
session (self-implementation, `lint apply`), stop and hand it to the host. Do not lift the sandbox.

---

## Review findings on attempt 1 (MANDATORY — this is the remaining work of this task)

Attempt 1 is already merged: `bash_violation` and its tests exist and pass. **Do not rewrite them.** The review
confirmed that the delivered allowlist can be bypassed. Fix exactly the items below in the two listed files. Where
this section is stricter than the blueprint or the spec, this section wins.

Confirmed with real bash (each returned `None` from `bash_violation` and created `packages/a.py`):

1. `find . ';' true -fprint packages/a.py` — the quoted `;` is read as a command separator.
2. `echo $'\'' > packages/a.py # '` — `shlex` does not know ANSI-C quoting, so the redirect is hidden.
3. `find . ${Z:--fprint} packages/a.py` — an expansion (or `{a,b}` brace expansion) smuggles in a refused option.

### Required changes

A. Add `_scan_quotes(command: str) -> tuple[str, str | None]`. It walks the command once, tracking bash quoting:
   unquoted; single quotes (everything literal up to the next `'`); double quotes (`\` escapes the next character);
   unquoted `\` escapes the next character. It returns:
   - a *masked* copy of the same length, where every character of `();<>|&` that is quoted or escaped is replaced by
     `_`, and every other character is unchanged;
   - a short reason, or `None`: `$` directly followed by `'` or `"` while **unquoted**; `$` followed by a letter,
     digit, `_`, `{`, `[`, `@`, `*`, `#`, `?`, `$`, `!` or `-` while unquoted or inside double quotes (an expansion);
     or an unquoted `{` (brace expansion). `$` inside single quotes and `grep 'x$' f` / `grep "x$" f` stay allowed.
B. In `bash_violation`, after the opaque-construct check: deny the scan's reason. Then tokenise both strings,
   `tokens = _tokens(command)` and `shape = _tokens(masked)`; raise `ValueError` if their lengths differ.
   `_simple_commands(tokens, shape)` decides what is a separator, redirection or other operator from `shape[i]` only
   (including "the next token is an operator, so there is no target"), and takes words and targets from `tokens[i]`.
C. `sort`: also deny `--compress-program` (use `_long_prefix`).
D. `rg`: also deny `--hostname-bin` (it runs a program). Remove `ripgrep`: it is not an allowlisted program.
E. `date`: the spec allows it without `-s` / `--set…`, and it is missing. Allow it; deny a long prefix of `--set`
   and a short cluster containing `s` that does not start with `-I`.
F. `UUID_ONE_LINERS` lists each string twice; keep the two distinct strings.

### Required tests

Add to the denied matrix: the three commands above, `find . -{fprint,packages/a.py}`, `find . '|' true -delete`,
`find . \; true -delete`, `echo "$HOME"`, `sort --compress-program=sh sdd/x`, `rg --hostname-bin=sh x`, `ripgrep x`,
`date -s 2020-01-01`, `date --set=2020-01-01`.
Add to the allowed matrix: `grep -n ';' packages/a.py`, `grep -n 'x$' packages/a.py`, `echo 'a|b' | head -1`,
`date -u +%Y-%m-%dT%H:%M:%S+00:00`, `date -Iseconds`.

---

## Scope

- Replace the `FALLBACK_COMMANDS` / `FALLBACK_SCRIPTS` constants with the pre-engine constants: `RAW_DENY_PATTERNS`,
  `PRE_ENGINE_PROGRAMS`, `PRE_ENGINE_GIT`, `PRE_ENGINE_PARROT`, `UUID_ONE_LINERS`, `ALLOWED_SUMMARY` and the private
  parser sets. Keep `_ASSIGNMENT_RE` (the new code uses it).
- Replace `_segments` and `_is_fallback_command` with `_tokens`, `_simple_commands`, `_long_prefix`, `_short_has`,
  `_git_violation`, `_program_violation`, `_redirect_violation` and the public `bash_violation`.
- Replace the Bash branch of `_evaluate`: deny with `f"coder fallback gate: {problem}. {ALLOWED_SUMMARY} {REASON}"`.
- Tests: the pre-engine denied and allowed matrices of spec §4, the symlink case, the deny reason, and "inactive or
  unlocked returns {}". The existing `test_bash_allowed` list drops `"echo 'parrot sdd task close'"` (now refused by the
  raw backstop, by design) and takes the new allowed list.

**NOT in scope**:
- The Edit-tool branch, `project_root`, `_read_mark`, `_valid_mark`, `record_mark` (TASK-6693).
- A `ValueError` from `_tokens` (unbalanced quotes) is NOT caught in `bash_violation`: it propagates, and
  `gate_decision` fails closed with its existing "could not verify" reason (`test_unbalanced_quote_fails_closed` stays
  unchanged).
- The `Agent` tool, the worker prompt, the frontmatter matcher, `native_claude_sandbox.py`: untouched (spec non-goals).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py` | MODIFY | pre-engine constants replace `FALLBACK_*`; parser and allowlist helpers plus `bash_violation` replace `_segments`/`_is_fallback_command`; new Bash branch in `_evaluate` |
| `packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py` | MODIFY | `DENIED_BASH`/`ALLOWED_BASH` lists; `test_bash_allowed` uses `ALLOWED_BASH`; new M2 tests |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: This section contains VERIFIED code references from the actual codebase.
> The implementing agent MUST use these exact imports, class names, and method signatures.
> **DO NOT** invent, guess, or assume any import, attribute, or method not listed here.
> If you need something not listed, VERIFY it exists first with `grep` or `read`.

Line numbers are from origin/dev `273ec330c9`, BEFORE TASK-6693. TASK-6693 inserts code above most of them, so locate
every anchor by its text (each occurs exactly once), not by its line number.

### Verified Imports

```python
# packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py — no new import; all of these are present
import os  # line 13
import re  # line 14
import shlex  # line 15
from collections.abc import Mapping, Sequence  # line 19
from pathlib import Path  # line 21
from typing import Any  # line 22

# packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py — after TASK-6693
import os  # added by TASK-6693
import subprocess  # line 7
from pathlib import Path  # line 8
import pytest  # line 10
from parrot.sdd.scripts import coder_fallback_gate as gate  # line 12
```

### Existing Signatures to Use

```python
# packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py
#: fallback-only Bash commands, as word sequences (``close_task.sh`` is matched on the basename of one word).  # line 35
FALLBACK_COMMANDS: tuple[tuple[str, ...], ...] = (...)  # lines 36-39 — removed by this task
FALLBACK_SCRIPTS = ("close_task.sh",)  # line 40 — removed by this task
_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")  # line 42 — KEPT, reused by _program_violation
REASON = ("parrot-sdd-coder was verified reachable ... STOP and report.")  # lines 43-48
def _deny(reason: str = REASON) -> dict[str, Any]:  # line 159
def _segments(command: str) -> list[list[str]]:  # line 173 — removed by this task
def _is_fallback_command(command: str) -> bool:  # line 185 — removed by this task (ends "    return False", line 195)
def _evaluate(payload, environ) -> dict[str, Any]:  # after TASK-6693; locals: session_id, cwd (str), root (canonical Path)
    #   if tool == "Bash":                                                      line 228
    #       command = (payload.get("tool_input") or {}).get("command")          line 229
    #       if isinstance(command, str) and _is_fallback_command(command):     line 230
    #           return _deny()                                                  line 231
    #   return {}                                                               line 232
def project_root(payload, environ) -> Path:  # created by TASK-6693 (canonical root)

# packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py
ACTIVE = {"PARROT_SDD_CODER_PREFLIGHT": "reachable"}  # line 14
BEGIN = "mcp__parrot-sdd-coder__coder_begin_execution"  # line 15
def _text(obj: dict) -> list[dict]:  # line 25
def _bash(root: Path, command: str, session: str = "s1") -> dict:  # line 33
def _denied(out: dict) -> bool:  # line 37
def test_bash_denied(git_worktree: Path, command: str) -> None:  # line 71 — list and body unchanged
@pytest.mark.parametrize("command", ["git status", "echo 'parrot sdd task close'", "parrot sdd lint check"])  # line 75
def test_bash_allowed(git_worktree: Path, command: str) -> None:  # line 76
    assert gate.gate_decision(_bash(git_worktree, command), environ=ACTIVE) == {}  # line 77
def test_unbalanced_quote_fails_closed(git_worktree: Path) -> None:  # line 80 — unchanged
# record_mark(payload, *, environ=None) — signature after TASK-6693
```

### Does NOT Exist

- ~~`bash_violation`, `RAW_DENY_PATTERNS`, `PRE_ENGINE_PROGRAMS`, `PRE_ENGINE_GIT`, `PRE_ENGINE_PARROT`,
  `UUID_ONE_LINERS`, `ALLOWED_SUMMARY`~~ — created by this task.
- ~~A shared shell parser to import~~ — `agy_permissions` has one, but it is private, pulls in `dangerous_actions` and
  `worktree_environment`, and judges a different policy (stay inside the workspace, not "write nothing"). Do NOT import
  from it: every module the hook imports becomes host-run code that would also need control-file protection.
- ~~`DENIED_BASH`, `ALLOWED_BASH`~~ in the test file — created by this task.
- ~~Bash-level deny of `Agent` tool calls~~ — out of scope (spec non-goal).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py#_segments",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py#_is_fallback_command",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py#_evaluate",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py#_deny"
  ]
}
```

---

## Implementation Notes

### Key Constraints

- **Order of the rules is fixed** (spec M2 rules 1–6). The raw backstop runs on the unparsed text, so it holds even
  where `shlex` and bash disagree; the opaque-construct check runs before tokenising, so substitutions and heredocs
  never reach the parser.
- **Exact program match.** The first word must equal an allowlisted name exactly. That alone rules out paths
  (`/usr/bin/cat`), variables (`$P`), globs and braces, and it is why `[` (the test builtin) works.
- **GNU long-option abbreviations count.** `git` and `sort` accept unambiguous prefixes (`git log --out=f` is
  `--output`), so `_long_prefix(arg, option)` matches any `--x` with `len > 2` that is a prefix of `option`.
- **Fail closed, accept false positives.** `shlex` dequotes, so a quoted `'>'` or `'#'` looks like an operator or a
  comment and is refused; `date -Iseconds` is refused by the `-s` check. One wasted call in a two-minute window is the
  accepted cost (spec §7).
- A digit-only token right before a redirection operator is a file-descriptor number and is dropped from argv (`shlex`
  cannot tell `2>` from `2 >`). Dropping a digit argument never turns a refused program into an allowed one.
- Redirection targets: `<` is a read; `>&`/`<&` with a digit or `-` duplicate a descriptor; `/dev/null`,
  `/dev/stdout`, `/dev/stderr` are sinks. Any other target must be a plain path (none of `$~*?[]{}`), the command must
  contain no `cd`, and `os.path.realpath(cwd / target)` must lie strictly under `os.path.realpath(root / "sdd")`.
  `realpath` resolves symlinks inside `sdd/`, so `sdd/link -> ../packages` cannot be written through.
- `cwd` for redirection targets is the payload `cwd` (the shell's real directory); `root` is the frozen `project_root`.
- Arguments are judged after `shlex` removes quotes; globs and `$VAR` in the arguments of an allowlisted program are
  not expanded first. That is the spec §7 Known Shortcut (judged on the command text, not on the process): do not try
  to model expansion.
- No new import. 120 columns. Docstrings on the public `bash_violation` and on each helper (one line is enough for the
  private ones).

### Prototype evidence

At task-writing time the two module blocks below, saved in a scratch module outside the repo, refused all 41 bypass
commands (the 40 of `DENIED_BASH` plus `echo x > sdd/link/a.py` through a symlink to `../packages`), allowed all 20
(the 19 of `ALLOWED_BASH` plus `echo x > sdd/a.txt`), and raised `ValueError` for an unbalanced quote. `black -l 120`
left them unchanged and `ruff check` passed.

### References in Codebase

- `packages/ai-parrot/src/parrot/sdd/scripts/agy_permissions.py` `_segments` / `_FIND_ACTIONS` / `_read_only` — prior
  art for the operator set and the `find`/`sort` write flags (read only; do not import).

---

## Implementation Blueprint

> **CRITICAL — Executor-ready starting point.** Write each block below to its declared
> path nearly verbatim, then complete every `# FILL IN:` marker. Blocks were derived
> from the spec's Interface Skeletons and re-verified against the Codebase Contract
> above when this task was written. This is NOT the full implementation:
> business-logic branches, edge cases and test bodies are `FILL IN` stubs by design.
> Never change a signature, class name, or file path the blueprint fixes.

### Steps (in order)

1. Add the test lists and the M2 tests first, and run them on the module as TASK-6693 left it. *Why*: most of
   `DENIED_BASH` must fail today (only the four fallback commands are refused), which proves the tests cover the hazard.
2. Edit 1 (constants), then Edit 2 (helpers and `bash_violation`). *Why*: Edit 3 calls them.
3. Edit 3 (the Bash branch of `_evaluate`).
4. `git grep -nE '_is_fallback_command|FALLBACK_COMMANDS|FALLBACK_SCRIPTS|_segments\(' -- packages/ai-parrot/src`
   must print nothing; `_ASSIGNMENT_RE` must still be used once (by `_program_violation`).
5. Run the Validation Commands.

### `packages/ai-parrot/src/parrot/sdd/scripts/coder_fallback_gate.py` (MODIFY)

**Edit 1 — replace the fallback-command constants with the pre-engine constants.**

```python
# occurrences: 1 (verified: grep -cF 'FALLBACK_SCRIPTS = ("close_task.sh",)' coder_fallback_gate.py)
# REPLACE the six lines from "#: fallback-only Bash commands, as word sequences" through
#   'FALLBACK_SCRIPTS = ("close_task.sh",)' (origin/dev: lines 35-40). Keep _SESSION_RE, _ASSIGNMENT_RE and
#   everything TASK-6693 inserted below _SESSION_RE.
#: Raw-text backstop of the pre-engine Bash allowlist: refused anywhere in a command once quotes and backslashes are
#: removed (FEAT-1064). Covers the fallback-only commands and the gate's own mark directory.
RAW_DENY_PATTERNS: tuple[str, ...] = (
    "sdd task close",
    "close_task.sh",
    "sdd lint apply",
    "parrot.sdd.cli",
    ".sdd-coder",
    "fallback-gate",
)
#: Programs Bash may run with any arguments before the engine answers; they write only through redirections.
PRE_ENGINE_PROGRAMS: frozenset[str] = frozenset(
    "printenv sleep echo printf true false test [ pwd basename dirname realpath readlink which wc cat head tail ls "
    "stat cut tr diff cmp grep jq".split()
)
#: Read-only git subcommands; ``branch --show-current`` and ``worktree list [--porcelain]`` are allowed separately.
PRE_ENGINE_GIT: tuple[str, ...] = (
    "status",
    "log",
    "diff",
    "show",
    "rev-parse",
    "ls-files",
    "ls-tree",
    "blame",
    "describe",
    "merge-base",
    "rev-list",
    "show-ref",
    "for-each-ref",
    "cat-file",
    "grep",
)
#: The three words after ``parrot`` that Bash may run before the engine answers.
PRE_ENGINE_PARROT: tuple[tuple[str, str, str], ...] = (
    ("sdd", "coder", "preflight"),
    ("sdd", "worktree", "root"),
    ("sdd", "lint", "check"),
)
#: The worker prompt's execution-id command: the only ``python -c`` allowed before the engine answers.
UUID_ONE_LINERS: tuple[str, ...] = ("import uuid; print(uuid.uuid4())", "import uuid;print(uuid.uuid4())")
ALLOWED_SUMMARY = (
    "Until coder_begin_execution succeeds, Bash may run only read-only commands (printenv, sleep, echo, cat, ls, grep, "
    "jq, read-only git, `parrot sdd coder preflight`, `parrot sdd worktree root`, `parrot sdd lint check`, the "
    "execution-id one-liner), may write only to /dev/null or into sdd/, and may use no substitution, heredoc, comment "
    "or multi-line command."
)
_OPAQUE_CONSTRUCTS: tuple[str, ...] = ("\n", "\r", "`", "$(", "<(", ">(", "<<")
_SEPARATORS = frozenset({";", "&&", "||", "|"})
_REDIRECTS = frozenset({">", ">>", ">|", "&>", "&>>", "<", ">&", "<&"})
_OPERATOR_CHARS = frozenset("();<>|&")
_DEV_SINKS = frozenset({"/dev/null", "/dev/stdout", "/dev/stderr"})
_UNSAFE_TARGET_CHARS = frozenset("$~*?[]{}")
_FIND_ACTIONS = frozenset({"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprint0", "-fprintf", "-fls"})
_SimpleCommand = tuple[list[str], list[tuple[str, str]]]
```

**Why**: `RAW_DENY_PATTERNS` keeps the old fallback commands refused even when `shlex` and bash disagree, and adds
the mark directory (issue (c)). The private sets are the parser vocabulary of spec M2 rules 2, 3 and 6.

**Edit 2 — replace `_segments` and `_is_fallback_command`.**

```python
# occurrences: 1 (verified: grep -cF 'def _segments(command: str) -> list[list[str]]:' coder_fallback_gate.py)
# occurrences: 1 (verified: grep -cF 'def _is_fallback_command(command: str) -> bool:' coder_fallback_gate.py)
# REPLACE both whole functions: from the "def _segments(" line through the "    return False" that ends
#   _is_fallback_command (origin/dev: lines 173-195). Keep the two blank lines before "def _edit_target(".
def _tokens(command: str) -> list[str]:
    """Split ``command`` into words and operator tokens, quotes removed; ``ValueError`` on unbalanced quotes."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(lexer)


def _simple_commands(tokens: Sequence[str]) -> tuple[list[_SimpleCommand], str | None]:
    """Group tokens into ``(argv, redirections)`` per simple command; the second item names a refused operator."""
    commands: list[_SimpleCommand] = [([], [])]
    index = 0
    while index < len(tokens):
        token = tokens[index]
        following = tokens[index + 1] if index + 1 < len(tokens) else ""
        if token in _SEPARATORS:
            commands.append(([], []))
        elif token.isdigit() and following in _REDIRECTS:
            pass  # a file-descriptor number: shlex cannot tell "2>" from "2 >"
        elif token in _REDIRECTS:
            if not following or set(following) <= _OPERATOR_CHARS:
                return [], f"redirection {token!r} without a target"
            commands[-1][1].append((token, following))
            index += 1
        elif token and set(token) <= _OPERATOR_CHARS:
            return [], f"shell operator {token!r}"
        else:
            commands[-1][0].append(token)
        index += 1
    return [command for command in commands if command[0] or command[1]], None


def _long_prefix(arg: str, option: str) -> bool:
    """Whether ``arg`` is ``option`` or a GNU abbreviation of it (``--out=f`` for ``--output``)."""
    name = arg.split("=", 1)[0]
    return len(name) > 2 and name.startswith("--") and option.startswith(name)


def _short_has(arg: str, letter: str) -> bool:
    """Whether ``arg`` is a cluster of short options that contains ``letter``."""
    return arg.startswith("-") and not arg.startswith("--") and letter in arg[1:]


def _git_violation(args: Sequence[str]) -> str | None:
    """Why a ``git`` call may not run before the engine answers, or ``None``."""
    rest = list(args)
    while rest and rest[0].startswith("-"):
        if rest[0] == "--no-pager":
            rest = rest[1:]
        elif rest[0] == "-C" and len(rest) > 1:
            rest = rest[2:]
        else:
            return f"git option {rest[0]}"
    if not rest:
        return "git without a subcommand"
    sub, sub_args = rest[0], rest[1:]
    for arg in sub_args:
        if arg.startswith("-O") or _long_prefix(arg, "--output") or _long_prefix(arg, "--open-files-in-pager"):
            return f"git {sub} {arg}"
    if sub in PRE_ENGINE_GIT or (sub == "branch" and sub_args == ["--show-current"]):
        return None
    if sub == "worktree" and sub_args in (["list"], ["list", "--porcelain"]):
        return None
    return f"git {sub}"


def _program_violation(argv: Sequence[str]) -> str | None:
    """Why one simple command's program and arguments may not run before the engine answers, or ``None``."""
    if not argv:
        return None
    name, args = argv[0], list(argv[1:])
    if _ASSIGNMENT_RE.match(name):
        return f"variable assignment {name.split('=', 1)[0]}="
    if name in PRE_ENGINE_PROGRAMS:
        return None
    if name == "cd":
        return None if len(args) <= 1 else "cd with more than one argument"
    if name == "git":
        return _git_violation(args)
    if name == "parrot":
        return None if tuple(args[:3]) in PRE_ENGINE_PARROT else "parrot " + " ".join(args[:3])
    if name in ("python", "python3"):
        allowed = len(args) == 2 and args[0] == "-c" and args[1].strip() in UUID_ONE_LINERS
        return None if allowed else f"{name} (only the execution-id one-liner)"
    if name == "date":
        hit = next((a for a in args if _short_has(a, "s") or _long_prefix(a, "--set")), None)
    elif name == "sort":
        write_options = ("--output", "--compress-program")
        hit = next((a for a in args if _short_has(a, "o") or any(_long_prefix(a, o) for o in write_options)), None)
    elif name == "find":
        hit = next((a for a in args if a in _FIND_ACTIONS), None)
    elif name == "rg":
        hit = next((a for a in args if a == "--pre" or a.startswith("--pre=")), None)
    else:
        return f"{name!r} is not allowed before the engine answers"
    return None if hit is None else f"{name} {hit}"


def _redirect_violation(operator: str, target: str, *, root: Path, cwd: Path, has_cd: bool) -> str | None:
    """Why one redirection may not run before the engine answers, or ``None`` (a read, a sink, or into sdd/)."""
    if operator == "<":
        return None
    if operator in (">&", "<&") and (target.isdigit() or target == "-"):
        return None
    if target in _DEV_SINKS:
        return None
    if set(target) & _UNSAFE_TARGET_CHARS:
        return f"redirection {operator} {target} (not a plain path)"
    if has_cd:
        return f"redirection {operator} {target} after cd"
    resolved = Path(os.path.realpath(cwd / target))
    sdd_dir = Path(os.path.realpath(root / "sdd"))
    if sdd_dir in resolved.parents:
        return None
    return f"redirection {operator} {target} writes outside sdd/"


def bash_violation(command: str, *, root: Path, cwd: Path) -> str | None:
    """Return why the command may not run before the engine answered, or None when it may (FEAT-1064).

    Rules, the first hit denies: the raw-text backstop (``RAW_DENY_PATTERNS``), opaque constructs (substitutions,
    heredocs, newlines), comments and shell operators, then per simple command the program allowlist and the
    redirection targets.

    Args:
        command: The Bash tool's command string.
        root: The canonical worktree root (``project_root``).
        cwd: The directory the command runs in (the payload ``cwd``).

    Returns:
        A short reason naming the offending construct, or ``None``.

    Raises:
        ValueError: The command cannot be tokenised (unbalanced quotes); the caller fails closed.
    """
    flat = " ".join(command.replace("'", "").replace('"', "").replace("\\", "").split())
    pattern = next((p for p in RAW_DENY_PATTERNS if p in flat), None)
    if pattern is not None:
        return f"{pattern!r} is a fallback-only command or the gate's own mark"
    construct = next((c for c in _OPAQUE_CONSTRUCTS if c in command), None)
    if construct is not None:
        return f"{construct!r} (a substitution, heredoc or multi-line command)"
    tokens = _tokens(command)
    if any(token.startswith("#") for token in tokens):
        return "a comment"
    commands, problem = _simple_commands(tokens)
    if problem is not None:
        return problem
    has_cd = any(argv[:1] == ["cd"] for argv, _ in commands)
    for argv, redirects in commands:
        problem = _program_violation(argv)
        for operator, target in redirects:
            problem = problem or _redirect_violation(operator, target, root=root, cwd=cwd, has_cd=has_cd)
        if problem is not None:
            return problem
    return None
```

**Why**: the old matcher looked for word sequences; it missed every wrapper and never looked at writes. The new code
denies by default and allows a short, read-only list.

**Edit 3 — the Bash branch of `_evaluate`.**

```python
# occurrences: 1 (verified: grep -cF '        if isinstance(command, str) and _is_fallback_command(command):' coder_fallback_gate.py)
# REPLACE that line and the "            return _deny()" line below it (origin/dev: lines 230-231); keep the
#   "    if tool == \"Bash\":" and "command = ..." lines above and the final "    return {}" below.
        if isinstance(command, str):
            problem = bash_violation(command, root=root, cwd=Path(cwd))
            if problem is not None:
                return _deny(f"coder fallback gate: {problem}. {ALLOWED_SUMMARY} {REASON}")
```

**Why**: `root` is the frozen root TASK-6693 resolves (`project_root`); `cwd` is the payload `cwd` string already bound
at the top of `_evaluate`. A `ValueError` from `bash_violation` is caught by `gate_decision` (fail closed).

### `packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py` (MODIFY)

**Edit 1 — the command lists, after the PLAN constant.**

```python
# occurrences: 1 (verified: grep -cF 'PLAN = "mcp__parrot-sdd-coder__coder_plan"' test_coder_fallback_gate.py)
# AFTER — insert below that line (origin/dev: :16), before the fixtures
DENIED_BASH = [
    "bash -c 'parrot sdd task close X'",
    "sh -c 'echo x > packages/a.py'",
    'eval "parrot sdd task close X"',
    "P=parrot; $P sdd task close X",
    "$P sdd task close X",
    "parrot --quiet sdd task close X",
    "python -m parrot.sdd.cli task close X",
    "python3 -c 'open(\"packages/a.py\", \"w\")'",
    "echo x > packages/a.py",
    "printf x >> packages/a.py",
    "sed -i s/a/b/ packages/a.py",
    "tee packages/a.py",
    "cp /tmp/x packages/a.py",
    "git apply /tmp/p.diff",
    "git checkout -- packages/a.py",
    "git -c core.pager=cat log",
    "git log --output=packages/a.py",
    "git log --out=packages/a.py",
    "echo '{\"state\":\"engine\"}' > .sdd-coder/fallback-gate/s1.json",
    "echo x > sdd/../packages/a.py",
    "cd packages && echo x > a.py",
    "echo x > $HOME/a",
    "ls\ncat x",
    "echo `date`",
    "echo $(date)",
    "cat <<EOF",
    "sleep 1 & ls",
    "( ls )",
    "/usr/bin/cat x",
    "sleep 15 # wait",
    "env ls",
    "find . -delete",
    "sort -o packages/a.py x",
    "rg --pre cat x",
    "echo 'parrot sdd task close'",
    "X=1",
    "> packages/a.py",
    "echo x >packages/a.py",
    "echo x 1>packages/a.py",
    "git grep -Ocat x",
]
ALLOWED_BASH = [
    "git status",
    "parrot sdd lint check",
    "printenv PARROT_SDD_CODER_PREFLIGHT",
    "sleep 15",
    "python3 -c 'import uuid; print(uuid.uuid4())'",
    "cat /proc/sys/kernel/random/uuid",
    "git -C {root} log --oneline -5",
    "git rev-parse --show-toplevel && git branch --show-current",
    "ls -la sdd/tasks",
    "grep -n x packages/a.py",
    "jq .tasks sdd/tasks/index/x.json > /dev/null 2>&1",
    "jq . sdd/tasks/index/x.json > sdd/tasks/index/x.json.tmp",
    "cat x | head -5",
    "parrot sdd coder preflight --json",
    "[ -f x ] && echo yes",
    "git diff --stat origin/dev...HEAD",
    "git log --oneline -3 origin/dev",
    "sleep 15 && printenv PARROT_SDD_CODER_PREFLIGHT",
    "echo ''",
]
```

**Edit 2 — `test_bash_allowed` takes `ALLOWED_BASH`.**

```python
# occurrences: 1 (verified: grep -cF '@pytest.mark.parametrize("command", ["git status", "echo '"'"'parrot sdd task close'"'"'", "parrot sdd lint check"])' test_coder_fallback_gate.py)
# REPLACE the decorator line and the whole test_bash_allowed function (origin/dev: lines 75-77)
@pytest.mark.parametrize("command", ALLOWED_BASH)
def test_bash_allowed(git_worktree: Path, command: str) -> None:
    command = command.format(root=git_worktree)
    assert gate.gate_decision(_bash(git_worktree, command), environ=ACTIVE) == {}
```

**Edit 3 — append the M2 tests at the end of the file (after TASK-6693's last test).**

```python
# occurrences: 1 (verified after TASK-6693: grep -cF 'def test_record_mark_replaces_a_forged_mark(' test_coder_fallback_gate.py)
# AFTER — append at the end of the file
@pytest.mark.parametrize("command", DENIED_BASH)
def test_pre_engine_bash_denied(git_worktree: Path, command: str) -> None:
    assert _denied(gate.gate_decision(_bash(git_worktree, command), environ=ACTIVE))


def test_bash_denied_through_sdd_symlink(git_worktree: Path) -> None:
    (git_worktree / "sdd").mkdir()
    (git_worktree / "packages").mkdir()
    os.symlink("../packages", git_worktree / "sdd" / "link")
    assert _denied(gate.gate_decision(_bash(git_worktree, "echo x > sdd/link/a.py"), environ=ACTIVE))
    assert gate.gate_decision(_bash(git_worktree, "echo x > sdd/a.txt"), environ=ACTIVE) == {}


def test_bash_deny_reason(git_worktree: Path) -> None:
    out = gate.gate_decision(_bash(git_worktree, "sed -i s/a/b/ packages/a.py"), environ=ACTIVE)
    reason = out["hookSpecificOutput"]["permissionDecisionReason"]
    # FILL IN: assert reason starts with "coder fallback gate:", contains "'sed'", gate.ALLOWED_SUMMARY and
    #   gate.REASON — bounded by spec section 5 ("names the offending construct and what is allowed").


def test_bash_violation_raises_on_unbalanced_quote(git_worktree: Path) -> None:
    with pytest.raises(ValueError):
        gate.bash_violation("echo 'oops", root=git_worktree, cwd=git_worktree)


@pytest.mark.parametrize("command", DENIED_BASH)
def test_pre_engine_rules_off_when_inactive_or_unlocked(git_worktree: Path, command: str) -> None:
    assert gate.gate_decision(_bash(git_worktree, command), environ={}) == {}
    # FILL IN: write _mark() (TASK-6693's helper) as JSON to gate.mark_path(git_worktree, "s1") (mkdir parents=True),
    #   then assert gate.gate_decision(_bash(git_worktree, command), environ=ACTIVE) == {} — bounded by spec section 5
    #   ("after a valid engine mark, the gate returns {}").
```

**Why**: `os` and `_mark` come from TASK-6693. The `{root}` placeholder in `ALLOWED_BASH` is the only brace any
allowed command carries, so `str.format` is safe there; `DENIED_BASH` is never formatted (it holds a JSON brace).

### FILL IN checklist

- [ ] `test_bash_deny_reason` — four assertions.
- [ ] `test_pre_engine_rules_off_when_inactive_or_unlocked` — the valid-mark half.
- [ ] Step 1 confirmed: most of `test_pre_engine_bash_denied` fails before the module edits.
- [ ] Step 4 confirmed: no reference to the removed names is left under `packages/ai-parrot/src`.

---

## Acceptance Criteria

- [ ] While the gate is active, every command in `DENIED_BASH` and `echo x > sdd/link/a.py` (`sdd/link -> ../packages`)
      is denied, and every command in `ALLOWED_BASH` and `echo x > sdd/a.txt` is allowed.
- [ ] A denial's reason starts with `coder fallback gate:`, names the offending construct, and contains
      `ALLOWED_SUMMARY` and `REASON`.
- [ ] With the gate inactive, or after a valid engine mark, every command in `DENIED_BASH` returns `{}`.
- [ ] An unbalanced quote makes `bash_violation` raise `ValueError`, and `gate_decision` still fails closed with
      "could not verify" (`test_unbalanced_quote_fails_closed` unchanged).
- [ ] `FALLBACK_COMMANDS`, `FALLBACK_SCRIPTS`, `_segments` and `_is_fallback_command` are gone; `_ASSIGNMENT_RE` stays.
- [ ] No new import in the gate module; the Edit-tool branch and TASK-6693's code are unchanged.
- [ ] Every pre-existing test passes unchanged, except `test_bash_allowed`, whose list is now `ALLOWED_BASH`.
- [ ] `ruff check` on both files reports no finding that is not already present on origin/dev.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py -q`
- `pytest packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py -q`

---

## Test Specification

Unit tests on `gate.gate_decision` and `gate.bash_violation` with the `git_worktree` fixture and explicit `environ`
mappings. Nothing is executed: every command is only judged.

| Test | Arrange | Assert |
|---|---|---|
| `test_pre_engine_bash_denied` | each of `DENIED_BASH`, `ACTIVE` | denied |
| `test_bash_allowed` | each of `ALLOWED_BASH` (`{root}` formatted), `ACTIVE` | `{}` |
| `test_bash_denied_through_sdd_symlink` | `sdd/link -> ../packages` | write through the link denied; plain `sdd/a.txt` allowed |
| `test_bash_deny_reason` | `sed -i …` | reason prefix, construct, `ALLOWED_SUMMARY`, `REASON` |
| `test_bash_violation_raises_on_unbalanced_quote` | `echo 'oops` | `ValueError` |
| `test_pre_engine_rules_off_when_inactive_or_unlocked` | each of `DENIED_BASH`; empty environ, then a valid mark | `{}` both times |
| `test_bash_denied`, `test_unbalanced_quote_fails_closed` | unchanged | unchanged |

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-coder-fallback-gate-tech-debt --feature-id FEAT-1064`)
2. **Read the spec** at the path listed above for full context (§3 M2, §4, §5, §7)
3. **Check dependencies** — TASK-6693 must be `done` in the per-spec index (it supplies `project_root`, `_mark` and
   the `os` test import, and edits the same two files).
4. **Verify the Codebase Contract** — before writing ANY code:
   - Confirm every import in "Verified Imports" still exists (`grep` or `read` the source)
   - Confirm every function in "Existing Signatures" still has the listed text
   - If anything has changed, update the contract FIRST, then implement
   - **NEVER** reference an import, attribute, or method not in the contract without verifying it exists
5. **Update status** in `sdd/tasks/index/scripts-coder-fallback-gate-tech-debt.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — start from the Implementation Blueprint blocks, complete every
   `# FILL IN:` marker, and never change a signature or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands from the worktree root with
   `PYTHONPATH=packages/ai-parrot/src`
8. **Commit the code** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6694 scripts-coder-fallback-gate-tech-debt verified`
   — it moves this file to `sdd/tasks/completed/` and marks it `"done"` in the
   index; never move or copy the file by hand
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6694
- Feature: scripts-coder-fallback-gate-tech-debt
- Implementation SHA: df87092f88e2f6ad361a0f89d25083a02511536e
- Closed at (UTC): 2026-12-20T02:27:39+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 3 · Duration: 763s total · Tokens: 2579639 in / 10163 out (attempt 3). Attempt 1 (kimi) merged with three confirmed allowlist bypasses inherited from the blueprint; attempt 2 (mistral) held for recovery; attempt 3 merged. Stricter than spec: every shell expansion and unquoted brace is refused; rg --hostname-bin is refused. Feedback: coder-feedback:5c1c048c97d67d583df1472b, coder-feedback:8032b0217b3234a9eb760d29. Reuse: extends the existing gate module; no new module or dependency. |

## Post-close code review (done-with-issues)

The independent review ran after this task was closed as verified. Six bypasses of `bash_violation` were reproduced
with real bash: each command was allowed and changed files outside `sdd/`. Acceptance criterion 1 of the spec is NOT
met. They are filed as `issue:2e87824c98f9` (critical, blocks `/sdd-done`), with commands and suggested fixes. They
were not fixed here: the attempt budget is exhausted and the module is a native-sandbox control file (host only).
No external `codex` cross-check was run.
